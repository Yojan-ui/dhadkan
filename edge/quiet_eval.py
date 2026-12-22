"""How often does Dhadkan alarm on a HEALTHY machine, and what does it cost in missed faults?

    python -m edge.quiet_eval            -> docs/runs/quiet_<UTC>.json   (needs the data/cache rows edge/compare.py fills)

Protocol (same units and caches as edge/compare.py, no tuning on the units we report):
  * Each machine's models learn from ITS OWN normal training clips only (edge/detectors.py, edge/confirm.py).
  * A machine-DAY is 24 readings (one an hour). Healthy days: 24 of the machine's normal TEST clips drawn
    without replacement, in random order, DAYS times. Faulty days: 24 of its anomalous test clips the same way.
  * A day "false-alarms" if the policy says `alarm` on any reading of a healthy day; a faulty day is "caught"
    if it says `alarm` on any reading. We also count re-record requests (`rerecord`) per healthy reading: they
    cost the owner a minute with the phone, not a mechanic's visit.
  * Policies are chosen on SELECTION units only (DCASE 2020 IDs 00 / 02 + gearbox sections 00 / 01): the one
    that catches the most faulty days among those with NO healthy-day false alarm there, both in normal running
    and after the gearbox's speed / load change (MIMII DUE target domain of sections 00 / 01: a healthy machine
    in an operating condition it was not learned in, the false alarm owners would see most).
    It is then reported once on HELD-OUT dev units (IDs 04 / 06 + gearbox 02) and on UNSEEN machines (DCASE
    2020 evaluation IDs 01 / 03 / 05, which no model, autoencoder included, was trained on).
  * Limits, stated in docs/FALSE_ALARMS.md: test clips are independent 10 s recordings, not a time series, so
    healthy days here are shuffles (a real shed's bad hour can repeat; the run-to-failure bearings in
    edge/bearings.py are the time-ordered check). DCASE anomalies are deliberate faults, mostly obvious; slow
    wear starts quieter. The autoencoder's per-machine calibration on dev units uses 10 val clips only.
"""

import argparse
import itertools
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import numpy as np

from . import compare, data, scoring
from .config import MACHINE_TYPES, RUNS
from .confirm import CHOSEN, CROSS_CHECK, CUSUM_CAP, NAIVE, TODAY, OperatingStates, Policy
from .detectors import MachineModel
from .train import _code_hash, _git_rev

DAY = 24
DAYS = 400
TARGET_DAY_FAR = 0.0  # selection target: no healthy machine-day with an alarm on the selection machines
FUSIONS = {"rms": ["rms"], "rms+ae": ["rms", "ae"], "all": list(CROSS_CHECK)}
THRESHOLDS = (1.0, 1.5, 2.0, 3.0)
AGREE = (0, 2, 3)  # 1 adds nothing: the alarm detector at >= threshold already backs itself
CUSUM_DRIFT = (1.0, 1.25, 1.5, 2.0)
CUSUM_H = (1.0, 2.0, 3.0, 5.0, 8.0)
PERSIST = ((1, 1), (2, 2), (2, 3), (3, 3), (3, 5), (4, 6))


def unit_scores(x: np.ndarray, clips: list[data.Clip], unit: str, cond: str) -> dict[str, Any]:
    """Per unit and model variant: risk and cross-check agreement of every test clip, labels."""
    fit = [i for i, c in enumerate(clips) if c.unit == unit and c.split in ("train", "val")]
    val = [i for i, c in enumerate(clips) if c.unit == unit and c.split == "val"]
    test = [i for i, c in enumerate(clips) if c.unit == unit and c.split == "test" and c.condition == cond]
    y = np.array([clips[i].label for i in test])
    out: dict[str, Any] = {"y": y, "n_fit": len(fit)}
    cross = MachineModel(list(CROSS_CHECK)).fit(x[fit], ae_rows=x[val])
    agree = np.sum(np.vstack([v >= 1.0 for v in cross.parts(x[test]).values()]), axis=0)
    base = OperatingStates(["rms"]).fit(x[fit], ae_rows=x[val])
    for fname, names in FUSIONS.items():
        m = cross if names == list(CROSS_CHECK) else MachineModel(names).fit(x[fit], ae_rows=x[val])
        out[fname] = {"risk": m.risk(x[test]), "agree": agree}
        st = base.with_names(names, x[fit])
        sc = st.score(x[test])
        out[fname + "/states"] = {"risk": sc["risk"], "agree": sc["agree"], "k": st.k}
    return out


def _unit_job(args: tuple[np.ndarray, list[data.Clip], str, str]) -> dict[str, Any]:
    return unit_scores(*args)


def days(rng: np.random.Generator, idx: np.ndarray, n_days: int) -> np.ndarray:
    if len(idx) == 0:
        return np.empty((0, DAY), dtype=int)
    size = min(DAY, len(idx))
    return np.stack([rng.choice(idx, size=size, replace=False) for _ in range(n_days)])


def run_days(p: Policy, risk: np.ndarray, agree: np.ndarray, plan: np.ndarray) -> dict[str, float]:
    """Vectorised Policy.decide over every reading of every day (tested equal in tests/test_confirm.py)."""
    if len(plan) == 0:
        return {"alarm_day": float("nan"), "rerecord_per_reading": float("nan"), "first_alarm": float("nan")}
    r, a = risk[plan], agree[plan]
    if p.drift > 0:
        contrib = np.minimum(r, CUSUM_CAP) - p.drift
        contrib = np.where(a >= p.agree, contrib, np.minimum(contrib, 0.0))
        ev = np.zeros(len(r))
        alarm = np.zeros(r.shape, dtype=bool)
        for j in range(r.shape[1]):
            ev = np.maximum(0.0, ev + contrib[:, j])
            alarm[:, j] = (ev >= p.h) & (contrib[:, j] > 0)
    else:
        s = ((r >= p.threshold) & (a >= p.agree)).astype(int)
        c = np.cumsum(np.pad(s, ((0, 0), (1, 0))), axis=1)
        lo = np.maximum(np.arange(1, s.shape[1] + 1) - p.n, 0)
        win = c[:, 1:] - c[:, lo]
        alarm = (win >= p.k) & (s == 1)
        if (
            p.streak
        ):  # the last `streak` readings all at or above the threshold, whatever the cross-check says
            over = np.cumsum(np.pad((r >= p.threshold).astype(int), ((0, 0), (1, 0))), axis=1)
            j = np.arange(p.streak, r.shape[1] + 1)
            alarm[:, p.streak - 1 :] |= over[:, j] - over[:, j - p.streak] == p.streak
    rerec = (r >= 1.0) & ~alarm
    any_alarm = alarm.any(1)
    first = np.where(any_alarm, alarm.argmax(1) + 1, np.nan)
    return {
        "alarm_day": float(any_alarm.mean()),
        "rerecord_per_reading": float(rerec.mean()),
        "first_alarm": float(np.nanmedian(first)) if any_alarm.any() else float("nan"),
    }


def policies() -> list[tuple[str, Policy]]:
    out = [("today", TODAY), ("naive", NAIVE)]
    for f, t, a, (k, n), st in itertools.product(FUSIONS, THRESHOLDS, AGREE, PERSIST, (False, True)):
        out.append((f, Policy(threshold=t, agree=a, k=k, n=n, states=st)))
    for f, d, h, a, st in itertools.product(FUSIONS, CUSUM_DRIFT, CUSUM_H, AGREE, (False, True)):
        out.append((f, Policy(agree=a, states=st, drift=d, h=h)))
    out.append(("rms", CHOSEN))  # what ships: the grid's T1.5/A2/2of3/states plus the streak rule
    return out


def evaluate(scores: dict[str, dict[str, Any]], seed: int = 0) -> dict[str, dict[str, dict[str, float]]]:
    rng = np.random.default_rng(seed)
    res: dict[str, dict[str, dict[str, float]]] = {}
    plans = {}
    for u, s in scores.items():
        y = s["y"]
        plans[u] = (days(rng, np.flatnonzero(y == 0), DAYS), days(rng, np.flatnonzero(y == 1), DAYS))
    for fname, p in policies():
        key = f"{fname}/{p.name()}"
        variant = "rms" if fname in ("today", "naive") else fname + ("/states" if p.states else "")
        res[key] = {}
        for u, s in scores.items():
            v = s[variant]
            h = run_days(p, v["risk"], v["agree"], plans[u][0])
            f = run_days(p, v["risk"], v["agree"], plans[u][1])
            res[key][u] = {"healthy_alarm_day": h["alarm_day"], "rerecord_per_healthy_reading": h["rerecord_per_reading"],
                           "faulty_day_caught": f["alarm_day"], "readings_to_alarm": f["first_alarm"],
                           "reading_recall": float(np.mean(v["risk"][s["y"] == 1] >= p.threshold)) if (s["y"] == 1).any() else float("nan"),
                           "reading_far": float(np.mean(v["risk"][s["y"] == 0] >= p.threshold))}  # fmt: skip
    return res


def agg(res_p: dict[str, dict[str, float]], units: list[str]) -> dict[str, float]:
    keys = next(iter(res_p.values())).keys()
    out = {k: round(float(np.nanmean([res_p[u][k] for u in units])), 4) for k in keys}
    out["machines_with_any_false_alarm_day"] = int(sum(res_p[u]["healthy_alarm_day"] > 0 for u in units))
    out["worst_machine_healthy_alarm_day"] = round(
        float(max(res_p[u]["healthy_alarm_day"] for u in units)), 4
    )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--types", nargs="+", default=list(MACHINE_TYPES))
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = ap.parse_args()
    t0 = time.time()
    scores: dict[str, dict[str, Any]] = {}
    stress: dict[str, dict[str, Any]] = {}
    auc: dict[str, dict[str, float]] = {}
    for mtype in args.types:
        clips = data.clips_for(mtype) + data.unseen(mtype)
        x = compare.rows_for(mtype, clips, args.workers)
        units = sorted({c.unit for c in clips})
        jobs = [(x, clips, u, data.HEADLINE[mtype]) for u in units]
        if mtype == "gearbox":
            jobs += [(x, clips, u, "target") for u in units]
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            got = list(ex.map(_unit_job, jobs))
        for (_, _, u, cond), sc in zip(jobs, got, strict=True):
            (stress if cond == "target" else scores)[u] = sc
        for unit in units:
            y = scores[unit]["y"]
            auc[unit] = {
                v: round(scoring.auc(y, scores[unit][v]["risk"]), 4)
                for v in scores[unit]
                if isinstance(scores[unit][v], dict)
            }
            print(f"{unit}: fit {scores[unit]['n_fit']}, states k={scores[unit]['rms/states']['k']}, "
                  f"AUC rms {auc[unit]['rms']:.3f} states {auc[unit]['rms/states']:.3f}", flush=True)  # fmt: skip
    sel = [u for u in scores if u.split("/")[1] in compare.SELECTION_IDS]
    unseen = [u for u in scores if data.is_unseen(u)]
    held = [u for u in scores if u not in sel and u not in unseen]
    res = evaluate(scores)
    res_stress = evaluate(stress, seed=1)
    table = {p: {"selection": agg(r, sel), "held_out": agg(r, held), "unseen": agg(r, unseen) if unseen else None,
                 "gearbox_target_domain": agg(res_stress[p], list(stress)) if stress else None}
             for p, r in res.items()}  # fmt: skip
    sel_t = [u for u in stress if u.split("/")[1] in compare.SELECTION_IDS]
    for p in table:
        table[p]["selection_target_domain"] = agg(res_stress[p], sel_t) if sel_t else None
    ok = [
        p
        for p in table
        if table[p]["selection"]["healthy_alarm_day"] <= TARGET_DAY_FAR
        and (not sel_t or table[p]["selection_target_domain"]["healthy_alarm_day"] <= TARGET_DAY_FAR)
    ]
    chosen = max(ok, key=lambda p: (table[p]["selection"]["faulty_day_caught"],
                                    -table[p]["selection"]["healthy_alarm_day"],
                                    -table[p]["selection"]["rerecord_per_healthy_reading"]))  # fmt: skip
    zero = [p for p in table if table[p]["selection"]["healthy_alarm_day"] == 0.0]
    chosen_zero = max(zero, key=lambda p: (table[p]["selection"]["faulty_day_caught"],
                                           -table[p]["selection"]["rerecord_per_healthy_reading"])) if zero else None  # fmt: skip
    today = next(p for p in table if p.startswith("today/"))
    naive = next(p for p in table if p.startswith("naive/"))
    shipped = (
        f"rms/{CHOSEN.name()}"  # what edge/confirm.CHOSEN ships (rms = the detector edge/compare.py chose)
    )
    record = {
        "run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
        "git_rev": _git_rev(),
        "code_sha256": _code_hash(),
        "protocol": {
            "day_readings": DAY,
            "days_per_unit": DAYS,
            "target_healthy_alarm_day": TARGET_DAY_FAR,
            "selection_units": sel,
            "held_out_units": held,
            "unseen_units": unseen,
            "choose_by": "most faulty days caught on selection units, among policies with no healthy-day alarm on them "
            "(normal running and gearbox speed/load change)",
            "today": "server/health.py before this change: owner hears at 'inspect' = 2 of the last 3 readings >= 1 "
            "and their median >= 2 on the chosen detector (rms); the rising-trend path is not modelled",
            "naive": "every reading at or above its alarm level (the per-clip false-alarm rate)",
        },
        "states_k": {u: scores[u]["rms/states"]["k"] for u in scores},
        "auc": auc,
        "today": today,
        "chosen": chosen,
        "chosen_zero_selection": chosen_zero,
        "table": table,
        "naive": naive,
        "shipped": shipped,
        "shipped_note": "edge/confirm.CHOSEN: preferred over the protocol pick after seeing the held-out machines "
        "(see edge/confirm.py); its held-out numbers are therefore not a clean test, unseen ones are",
        "per_unit": {p: res[p] for p in {today, naive, chosen, chosen_zero, shipped} if p},
        "per_unit_target_domain": {
            p: res_stress[p] for p in {today, naive, chosen, chosen_zero, shipped} if p
        },
        "seconds": round(time.time() - t0, 1),
    }
    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"quiet_{record['run_id']}.json"
    out.write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    print(f"\nwrote {out}")
    for name, p in (("naive", naive), ("today", today), ("protocol pick", chosen), ("shipped", shipped)):
        if p is None:
            continue
        print(f"\n{name}: {p}")
        for grp in ("selection", "selection_target_domain", "held_out", "unseen", "gearbox_target_domain"):
            g = table[p][grp]
            if g:
                print(f"  {grp:22s} healthy-day alarms {g['healthy_alarm_day']:.4f} (worst {g['worst_machine_healthy_alarm_day']:.3f}, "
                      f"{g['machines_with_any_false_alarm_day']} machines)  faulty days caught {g['faulty_day_caught']:.3f}  "
                      f"re-record/healthy reading {g['rerecord_per_healthy_reading']:.3f}  readings to alarm {g['readings_to_alarm']}")  # fmt: skip


if __name__ == "__main__":
    main()
