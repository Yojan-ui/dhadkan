"""Should the live app also alarm on a change of TONE? Chosen on 15 real machines, never on the compressor.

    python -m edge.tone_eval --zips <folder with the DCASE 2022 dev_*.zip files>    -> docs/runs/tone_<UTC>.json

Why: docs/COMPRESSOR.md. Data: DCASE 2022 Task 2 development set, https://zenodo.org/records/6355122, CC BY 4.0
(MIMII DG, Hitachi): real bearings, fans, gearboxes, sliders and valves, 3 sections each. File names say under which
condition a clip was recorded (speed, load, microphone position, background). "source" conditions are in the training
part, "target" conditions are new ones the machine was never learned in. That is the compressor's problem: a healthy
machine on a day unlike the days it was learned on.

Protocol, committed before any score was computed:
  * One section = one machine: 15 machines. SELECTION = sections 00 and 01 (10 machines), HELD-OUT = section 02 (5).
  * Learning: up to 240 healthy "source" training clips, spread evenly over their conditions (first by file order). A
    condition is a session. With fewer than 3 conditions each is cut into 3 parts in file order, as days would be.
  * A machine-day is 24 readings, 400 random days per machine and kind, as in edge/quiet_eval.py. Four kinds: healthy
    usual, healthy new condition, faulty usual, faulty new condition.
  * TODAY = the shipped rule (edge/confirm.CHOSEN on loudness). A candidate = today's alarm OR a tone alarm: tone risk
    at or above a threshold on k of the last n readings, the newest included.
  * A candidate is allowed only if, averaged over the selection machines, healthy usual days with an alarm are at most
    1%, and healthy new-condition days at most today's rate or 1%, whichever is higher. Among the allowed ones the
    pick catches the most faulty days (mean of usual and new condition); ties: fewer healthy new-condition alarms,
    then the higher threshold. Nothing allowed = no tone alarm.
  * SHIP only if on the HELD-OUT machines the pick catches at least 10 points more faulty days than today and healthy
    days with an alarm go up by at most 1 point, usual and new. Then the older check on 31 machines
    (edge/quiet_eval.py) must not get worse. Then the compressor is played once.
Result (22 Dec 2026): nothing was allowed, so the app has no tone alarm and the last two steps were not run
(docs/COMPRESSOR.md).
Limits: test clips are independent 10 s recordings shuffled into days, and the faults are deliberate ones.
"""

import argparse
import itertools
import json
import re
import time
import wave
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from . import features, summary
from .config import MODELS, ROOT, RUNS
from .confirm import CHOSEN, OperatingStates, Policy
from .detectors import AE_COL, WIDTH
from .quiet_eval import DAYS, days, run_days
from .tone import LEVELS, ToneCheck

TYPES = ("bearing", "fan", "gearbox", "slider", "valve")
SELECTION, HELD_OUT = ("00", "01"), ("02",)
CACHE = ROOT / "data" / "cache" / "dcase2022"
LEARN = 240
NAME = re.compile(
    r".*/(train|test)/section_(\d+)_(source|target)_(?:train|test)_(normal|anomaly)_(\d+)_(.*)\.wav$"
)
TONES = {"spectral": ("spectral",), "mfcc": ("mfcc",), "spectral+mfcc": ("spectral", "mfcc")}
THRESHOLDS = (1.0, 1.25, 1.5, 2.0, 3.0)
PERSIST = ((2, 3), (3, 5), (4, 6))
KINDS = ("healthy_usual", "healthy_new", "faulty_usual", "faulty_new")


def pick_clips(names: list[str], section: str) -> tuple[list[str], list[int], dict[str, list[str]]]:
    """One machine: (learning clips, their session numbers, test clips per kind)."""
    train: dict[str, list[str]] = {}
    test: dict[str, list[str]] = {k: [] for k in KINDS}
    for n in sorted(names):
        m = NAME.match(n)
        if not m or m[2] != section:
            continue
        if m[1] == "train" and m[3] == "source":
            train.setdefault(m[6], []).append(n)
        elif m[1] == "test":
            test[
                f"{'healthy' if m[4] == 'normal' else 'faulty'}_{'usual' if m[3] == 'source' else 'new'}"
            ].append(n)
    learn, session = [], []
    for c in sorted(train):
        take = train[c][: LEARN // len(train)]
        parts = [take] if len(train) >= 3 else [list(p) for p in np.array_split(take, 3)]
        for p in parts:
            session += [max(session, default=-1) + 1] * len(p)
            learn += p
    return learn, session, test


def read_clip(z: zipfile.ZipFile, name: str) -> np.ndarray:
    with z.open(name) as f, wave.open(f) as w:
        if w.getframerate() != features.SR or w.getsampwidth() != 2:
            raise ValueError(f"{name}: expected 16-bit at {features.SR} Hz")
        a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, w.getnchannels())[:, 0]
    return a.astype(np.float32) / 32768


def machine_rows(args: tuple[Path, str, str]) -> str:
    """Reading summaries of one machine's clips, as the live app makes them -> data/cache/dcase2022/<machine>.npz"""
    path, mtype, section = args
    out = CACHE / f"{mtype}_{section}.npz"
    if out.exists():
        return out.stem
    model = None
    if (MODELS / mtype).is_dir():
        from .runtime import EdgeModel

        model = EdgeModel(mtype)
        unit = next(iter(model.meta["units"]))  # only the raw score is used
    gate = summary.gate_for(mtype)
    with zipfile.ZipFile(path) as z:
        learn, session, test = pick_clips(z.namelist(), section)

        def rows(names: list[str]) -> np.ndarray:
            x = np.full((len(names), WIDTH), np.nan)
            for i, n in enumerate(names):
                a = read_clip(z, n)
                x[i, : summary.DIM] = summary.summarise(a, gate=gate)
                if model is not None:
                    x[i, AE_COL] = float(model.score_audio(a, unit)["score"])
            return x

        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez(out, learn=rows(learn), session=np.array(session), **{k: rows(v) for k, v in test.items()})
    return out.stem


def score_machine(npz: Path) -> dict[str, Any]:
    """Today's risk and agreement, and every tone variant's risk, on each kind of test reading."""
    d = np.load(npz)
    x, s = d["learn"], d["session"]
    states = OperatingStates(["rms"]).fit(x)
    out: dict[str, Any] = {"sessions": len(np.unique(s)), "learned": len(x), "states": states.k}
    tone = {
        f"{t}/{lv}": ToneCheck.fit(x, s, names, lv)
        for (t, names), lv in itertools.product(TONES.items(), LEVELS)
    }
    for k in KINDS:
        sc = states.score(d[k])
        out[k] = {"risk": sc["risk"], "agree": sc["agree"],
                  **{t: m.risk(d[k]) if m is not None else np.zeros(len(d[k])) for t, m in tone.items()}}  # fmt: skip
    return out


def today_days(sc: dict[str, np.ndarray], plan: np.ndarray) -> np.ndarray:
    """Per machine-day: does the shipped rule alarm on any reading?"""
    return np.array([run_days(CHOSEN, sc["risk"], sc["agree"], p[None])["alarm_day"] > 0 for p in plan])


def tone_days(risk: np.ndarray, plan: np.ndarray, p: Policy) -> np.ndarray:
    """Per machine-day: is the tone risk at or above the threshold on k of the last n readings, the newest included?"""
    s = (risk[plan] >= p.threshold).astype(int)
    c = np.cumsum(np.pad(s, ((0, 0), (1, 0))), axis=1)
    win = c[:, 1:] - c[:, np.maximum(np.arange(1, s.shape[1] + 1) - p.n, 0)]
    return ((win >= p.k) & (s == 1)).any(1)


def candidates() -> dict[str, tuple[str, Policy] | None]:
    out: dict[str, tuple[str, Policy] | None] = {"today": None}
    for t, lv, th, (k, n) in itertools.product(TONES, LEVELS, THRESHOLDS, PERSIST):
        out[f"{t}/{lv}/T{th:g}/{k}of{n}"] = (f"{t}/{lv}", Policy(threshold=th, agree=0, k=k, n=n))
    return out


def _machine_job(npz: Path) -> tuple[str, dict[str, Any], dict[str, dict[str, float]]]:
    sc = score_machine(npz)
    rng = np.random.default_rng(0)
    plans = {k: days(rng, np.arange(len(sc[k]["risk"])), DAYS) for k in KINDS}
    base = {k: today_days(sc[k], plans[k]) for k in KINDS}
    res = {}
    for name, tone in candidates().items():
        res[name] = {
            k: float(
                (base[k] | tone_days(sc[k][tone[0]], plans[k], tone[1])).mean() if tone else base[k].mean()
            )
            for k in KINDS
        }
    return npz.stem, {k: sc[k] for k in ("sessions", "learned", "states")}, res


def table(
    res: dict[str, dict[str, dict[str, float]]], sections: tuple[str, ...]
) -> dict[str, dict[str, float]]:
    ms = [m for m in res if m.rsplit("_", 1)[1] in sections]
    return {c: {k: float(np.mean([res[m][c][k] for m in ms])) for k in KINDS} for c in candidates()}


def choose(t: dict[str, dict[str, float]]) -> str:
    """The protocol's pick from the selection table ("today" when no candidate is allowed)."""
    new_max = max(t["today"]["healthy_new"], 0.01)
    ok = [c for c in t if c != "today" and t[c]["healthy_usual"] <= 0.01 and t[c]["healthy_new"] <= new_max]
    if not ok:
        return "today"
    th = {c: p[1].threshold for c, p in candidates().items() if p}
    return max(ok, key=lambda c: (t[c]["faulty_usual"] + t[c]["faulty_new"], -t[c]["healthy_new"], th[c]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zips", type=Path, default=ROOT / "data" / "raw_dcase2022")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--rows-only", action="store_true", help="only read the clips (no score is computed)")
    args = ap.parse_args()
    t0 = time.time()
    jobs = [(args.zips / f"dev_{t}.zip", t, s) for t in TYPES for s in (*SELECTION, *HELD_OUT)]
    jobs = [j for j in jobs if j[0].exists() or (CACHE / f"{j[1]}_{j[2]}.npz").exists()]
    with ProcessPoolExecutor(args.workers) as ex:
        for done in ex.map(machine_rows, jobs):
            print("rows", done, flush=True)
        if args.rows_only:
            return
        if len(jobs) != len(TYPES) * 3:
            raise SystemExit(
                f"only {len(jobs)} of {len(TYPES) * 3} machines: download the missing zips first"
            )
        out = list(ex.map(_machine_job, [CACHE / f"{t}_{s}.npz" for _, t, s in jobs]))
    info, res = {m: i for m, i, _ in out}, {m: r for m, _, r in out}
    sel, held = table(res, SELECTION), table(res, HELD_OUT)
    pick = choose(sel)
    caught = {n: (held[n]["faulty_usual"] + held[n]["faulty_new"]) / 2 for n in ("today", pick)}
    ship = (pick != "today" and caught[pick] - caught["today"] >= 0.10
            and all(held[pick][k] - held["today"][k] <= 0.01 for k in ("healthy_usual", "healthy_new")))  # fmt: skip
    rec = {"run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "what": "tone check, chosen on DCASE 2022 machines",
           "source": "https://zenodo.org/records/6355122 (CC BY 4.0)", "days_per_kind": DAYS, "learn": LEARN,
           "machines": info, "today_policy": CHOSEN.as_dict(), "pick": pick, "passes_held_out": ship,
           "selection": sel, "held_out": held, "per_machine": {m: {n: r[n] for n in {"today", pick}} for m, r in res.items()},
           "seconds": round(time.time() - t0, 1)}  # fmt: skip
    path = RUNS / f"tone_{rec['run_id']}.json"
    path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    for n in ("today", pick):
        for g, t in (("selection", sel), ("held-out", held)):
            print(f"{n:32s} {g:10s}", {k: round(100 * v, 1) for k, v in t[n].items()})
    print("passes on held-out machines:", ship, "\nwrote", path)


if __name__ == "__main__":
    main()
