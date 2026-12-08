"""Early warning on every real run-to-failure bearing we have: NASA IMS (4 failures), FEMTO-ST PRONOSTIA (17)
and XJTU-SY (15), when downloaded (`python -m data.real femto xjtu`).

    python -m edge.bearings        -> docs/runs/bearings_<UTC>.json

Health score per bearing: the first 10% of its own snapshots define normal, log band energies are compared
with them, mean z^2 over 32 bands, divided by the 95th percentile of that healthy start (1.0 = the healthy
start's own 95th percentile). No bearing's data is used to score another; what IS learnt across bearings is the
ALARM RULE: the level the smoothed score must reach, and for how many snapshots in a row.

Two recipes, both reported (8 Dec 2026, "cut bearing false alarms"):
  * v1 (until now): z against the healthy start's mean and standard deviation. On short runs that start is
    12-16 snapshots (XJTU-SY), so the spread of a band can come out tiny and any later wobble scores huge.
  * v2 (now): median and MAD of the healthy start (robust to the run-in transient inside it), and a floor of
    SD_FLOOR log10 units (about +-12% band energy) under each band's spread, so a band that happened to sit
    still for a few snapshots cannot make a small, harmless change look like damage. For the same reason the
    final scale (95th percentile of the healthy start) is never taken below 1.0 in floor units.
  * SAME SHAFT (v2): when several bearings on one shaft carry sensors (NASA IMS), one failing bearing shakes
    the others. A bearing's alarm then counts only while its smoothed score is at least SHAFT_RATIO of the
    loudest on that shaft, so the alert names the bearing that is failing. Any bearing alarming still means
    the machine is alarming: this changes which bearing is blamed, never whether the owner is told.

Protocol (the rule is chosen on some bearings and reported on the others):
  * CALIBRATION bearings: NASA IMS (4) + FEMTO Learning_set (6). Every candidate rule is scored on them.
    Chosen: the rule that warns on the most bearings before the end of the run while the mean early-alarm
    share stays at or under EARLY_MAX; ties go to the longer median lead time (as a share of the life).
  * HELD-OUT bearings: FEMTO test bearings (11, full runs) + XJTU-SY (15). Scored once with the chosen rule.
  * Three systems on the same bearings: "before" = v1 with the dashboard's old rule (level 1.0, held for 6),
    "pr51" = v1 with the rule chosen by this protocol (what PR #51 shipped), "after" = v2 + same shaft with
    the rule chosen by this protocol. SD_FLOOR and SHAFT_RATIO were fixed by hand, not by a search; the
    variants tried while choosing them are listed in docs/BEARING_FALSE_ALARMS.md, held-out numbers included.

Measures, per bearing: life (hours), first alarm, lead time = end of run - first alarm (hours, and share of
the life), and two false-alarm measures, as no run-to-failure set labels when wear began:
  * EARLY-ALARM SHARE: share of snapshots between the end of the healthy start and half the life on which
    the alarm is on. Unchanged from before, for comparison. It counts real early wear as false: on three
    XJTU-SY bearings the vibration is already 2-6x its healthy level before half the life.
  * QUIET-ALARM SHARE: the same, but the window also ends where the bearing's broadband RMS (rolling median
    of ONSET_SMOOTH snapshots) first reaches ONSET_RMS x its healthy level. Before that nothing in the plain
    vibration level says the bearing has changed, so an alarm there is the nearest thing to a false alarm
    these sets can show. (It can also be a genuinely early warning; it is not a labelled false-alarm rate.)
The three IMS test-2 bearings that did not fail give a true false-alarm check. The end of a FEMTO run is the
organisers' 20 g criterion, not a seized bearing; XJTU-SY runs stop when amplitude passes 10x the healthy
level (its paper's criterion).
"""

import itertools
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from .config import RAW, RUNS

BASELINE_FRAC = 0.10
EARLY_MAX = 0.05
LEVELS = (1.0, 1.5, 2.0, 3.0, 5.0, 8.0, 12.0, 20.0)
HOLDS = (3, 12)
SMOOTH = (3, 15, 60)  # rolling median over this many snapshots (causal), before the level test
BEFORE = (1.0, 6, 3)  # the dashboard's rule until now: 3-snapshot mean >= 1.0 for 6 snapshots
MIN_WARNED = 0.8
N_BANDS = 32
SD_FLOOR = 0.05  # log10 units: a band's healthy spread is never taken as smaller than ~+-12% energy (v2)
SHAFT_RATIO = 0.5  # a bearing keeps its alarm while its score is >= this share of the loudest on its shaft
ONSET_RMS = 1.5  # quiet window ends where broadband RMS first reaches this many times its healthy level
ONSET_SMOOTH = 15
RECIPES = ("v1", "v2")


def band_energies(x: np.ndarray, fs: float) -> np.ndarray:
    lo = max(50.0, 4 * fs / x.shape[1])
    edges = np.geomspace(lo, 0.45 * fs, N_BANDS + 1)
    f = np.fft.rfftfreq(x.shape[1], 1 / fs)
    win = np.hanning(x.shape[1]).astype(np.float32)
    out = []
    for i in range(0, len(x), 256):  # chunks: XJTU-SY bearings have up to ~2.5k snapshots of 32k points
        spec = np.abs(np.fft.rfft(x[i : i + 256].astype(np.float32) * win, axis=1)) ** 2
        bands = [
            np.log10(spec[:, (f >= a) & (f < b)].mean(axis=1) + 1e-12) for a, b in itertools.pairwise(edges)
        ]
        out.append(np.stack(bands, axis=1))
    return np.concatenate(out)


def n_baseline(n: int) -> int:
    return max(10, int(n * BASELINE_FRAC))


def score_bands(e: np.ndarray, recipe: str = "v2") -> np.ndarray:
    """Health score from log band energies (snapshots x bands); 1.0 = 95th percentile of the healthy start."""
    n0 = n_baseline(len(e))
    base = e[:n0]
    if recipe == "v1":
        mu, sd = base.mean(axis=0), base.std(axis=0) + 1e-6
    elif recipe == "v2":
        mu = np.median(base, axis=0)
        mad = 1.4826 * np.median(np.abs(base - mu), axis=0)
        sd = np.sqrt(mad**2 + SD_FLOOR**2)
    else:
        raise ValueError(recipe)
    raw = (((e - mu) / sd) ** 2).mean(axis=1)
    scale = np.percentile(raw[:n0], 95)
    # v2: the scale is never finer than the floor either (1.0 = every band one floor-spread off, on average)
    return raw / (max(scale, 1.0) if recipe == "v2" else scale)


def health(x: np.ndarray, fs: float, recipe: str = "v2") -> np.ndarray:
    return score_bands(band_energies(x, fs), recipe)


def rms(x: np.ndarray) -> np.ndarray:
    out = [np.sqrt((x[i : i + 256].astype(np.float32) ** 2).mean(axis=1)) for i in range(0, len(x), 256)]
    return np.concatenate(out)


def rolling3(r: np.ndarray) -> np.ndarray:
    return np.convolve(r, np.ones(3) / 3, mode="full")[: len(r)]


def smooth(r: np.ndarray, k: int) -> np.ndarray:
    """k = 3: the dashboard's 3-snapshot mean. Larger k: causal rolling median (past k snapshots only)."""
    if k <= 3:
        return rolling3(r)
    from numpy.lib.stride_tricks import sliding_window_view

    padded = np.concatenate([np.full(k - 1, r[0]), r])
    return np.median(sliding_window_view(padded, k), axis=1)


def alarm_on(r: np.ndarray, level: float, k: int = 3, mates: list[np.ndarray] | None = None) -> np.ndarray:
    """Per snapshot: is this bearing's alarm on? With shaft-mates (same snapshots), only while it is at least
    SHAFT_RATIO of the loudest bearing on the shaft."""
    s = smooth(r, k)
    on = s >= level
    if mates:
        loudest = np.max([s, *(smooth(m, k) for m in mates)], axis=0)
        on &= s >= SHAFT_RATIO * loudest
    return on


def first_alarm(
    r: np.ndarray, level: float, hold: int, k: int = 3, mates: list[np.ndarray] | None = None
) -> int | None:
    above = alarm_on(r, level, k, mates)
    run = 0
    for i in range(n_baseline(len(r)), len(r)):
        run = run + 1 if above[i] else 0
        if run >= hold:
            return i - hold + 1
    return None


def rms_onset(v: np.ndarray) -> int:
    """First snapshot (after the healthy start) where the rolling-median RMS reaches ONSET_RMS x healthy."""
    n0 = n_baseline(len(v))
    m = smooth(v / np.median(v[:n0]), ONSET_SMOOTH)
    idx = np.nonzero(m[n0:] >= ONSET_RMS)[0]
    return n0 + int(idx[0]) if len(idx) else len(v)


def judge(
    t_h: np.ndarray,
    r: np.ndarray,
    level: float,
    hold: int,
    k: int = 3,
    mates: list[np.ndarray] | None = None,
    onset: int | None = None,
) -> dict[str, Any]:
    life = float(t_h[-1] - t_h[0])
    i = first_alarm(r, level, hold, k, mates)
    n0 = n_baseline(len(r))
    half = int(np.searchsorted(t_h, t_h[0] + life / 2))
    on = alarm_on(r, level, k, mates)
    early = on[n0:half]
    out: dict[str, Any] = {
        "life_h": round(life, 3),
        "early_alarm_share": round(float(early.mean()), 4) if len(early) else None,
        "warned": i is not None,
    }
    if onset is not None:
        quiet = on[n0 : min(half, onset)]
        out["quiet_snapshots"] = len(quiet)
        out["quiet_alarm_share"] = round(float(quiet.mean()), 4) if len(quiet) else None
    if i is not None:
        lead = float(t_h[-1] - t_h[i])
        out.update(first_alarm_h=round(float(t_h[i] - t_h[0]), 3), lead_h=round(lead, 3),
                   lead_share=round(lead / life, 4) if life else None)  # fmt: skip
    return out


# ------------------------------------------------------------------------------------------- the bearings


def _series() -> list[dict[str, Any]]:
    """Every run-to-failure bearing on disk (and IMS bearings that did not fail): name, set, group, fs, time
    in hours, band energies, RMS, and `shaft` (bearings with sensors on the same shaft share it)."""
    out = []
    ims_dir = RAW / "ims"
    if (ims_dir / "meta.json").exists():
        from . import ims

        for (test, b), kind in [*ims.FAILED.items(), *((h, None) for h in ims.HEALTHY)]:
            t, x = ims.load(test, b)
            out.append({"name": f"ims/{test}/{b}", "set": "NASA IMS", "fs": ims.FS, "t_h": t * 24,
                        "group": "calibration" if kind else "never_failed", "fault": kind,
                        "shaft": f"ims/{test}", "e": band_energies(x, ims.FS), "rms": rms(x)})  # fmt: skip
    for folder, label, fs in (("femto", "FEMTO-ST PRONOSTIA", 25_600.0), ("xjtu", "XJTU-SY", 25_600.0)):
        d = RAW / folder
        if not (d / "meta.json").exists():
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        for name, info in sorted(meta["bearings"].items()):
            group = "calibration" if info.get("set") == "learning" else "held_out"
            x = np.load(d / f"{name}.npy")
            out.append({"name": f"{folder}/{name}", "set": label, "group": group, "fs": fs,
                        "t_h": np.load(d / f"{name}_t.npy") / 3600, "shaft": f"{folder}/{name}",
                        "e": band_energies(x, fs), "rms": rms(x)})  # fmt: skip
    return out


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"bearings": 0}
    warned = [r for r in rows if r["warned"]]
    early = [r["early_alarm_share"] for r in rows if r["early_alarm_share"] is not None]
    quiet = [r["quiet_alarm_share"] for r in rows if r.get("quiet_alarm_share") is not None]
    out = {
        "bearings": len(rows),
        "warned": len(warned),
        "warned_share": round(len(warned) / len(rows), 3),
        "median_lead_h": round(float(np.median([r["lead_h"] for r in warned])), 3) if warned else None,
        "median_lead_share": (
            round(float(np.median([r["lead_share"] for r in warned])), 3) if warned else None
        ),
        "mean_early_alarm_share": round(float(np.mean(early)), 4) if early else None,
    }
    if quiet:
        out["mean_quiet_alarm_share"] = round(float(np.mean(quiet)), 4)
        out["bearings_with_quiet_alarms"] = sum(q > 0 for q in quiet)
    return out


def choose_rule(grid: dict[str, dict[str, Any]]) -> tuple[str, bool]:
    def key(name: str) -> tuple:
        g = grid[name]
        early = g["mean_early_alarm_share"] or 0
        ok = early <= EARLY_MAX and g["warned_share"] >= MIN_WARNED
        # a rule that meets both limits wins on warnings and lead; otherwise the fewest early alarms among
        # rules that still warn on at least MIN_WARNED of the bearings
        return (
            ok,
            g["warned_share"] >= MIN_WARNED,
            g["warned_share"] if ok else -early,
            g["median_lead_share"] or 0,
        )

    chosen = max(grid, key=key)
    return chosen, key(chosen)[0]


def parse_rule(key: str) -> tuple[float, int, int]:
    lv, rest = key.split("x")
    return float(lv), int(rest.split("m")[0]), int(rest.split("m")[1])


def evaluate() -> dict[str, Any]:
    series = _series()
    if not any(s["group"] != "never_failed" for s in series):
        raise SystemExit("no run-to-failure bearings on disk: python -m data.real ims femto xjtu")
    for s in series:
        s["r"] = {rec: score_bands(s["e"], rec) for rec in RECIPES}
        s["onset"] = rms_onset(s["rms"])
        del s["e"]

    def mates(s: dict[str, Any], rec: str, shaft: bool) -> list[np.ndarray] | None:
        if not shaft:
            return None
        return [o["r"][rec] for o in series if o["shaft"] == s["shaft"] and o is not s] or None

    cal = [s for s in series if s["group"] == "calibration"]
    held = [s for s in series if s["group"] == "held_out"]
    systems = {"pr51": ("v1", False), "after": ("v2", True)}  # recipe, same-shaft attribution
    grids: dict[str, dict[str, Any]] = {}
    rules: dict[str, tuple[float, int, int]] = {"before": BEFORE}
    met: dict[str, bool] = {}
    for name, (rec, shaft) in systems.items():
        grid = {}
        for level, hold, k in itertools.product(LEVELS, HOLDS, SMOOTH):
            grid[f"{level}x{hold}m{k}"] = summarise(
                [judge(s["t_h"], s["r"][rec], level, hold, k, mates(s, rec, shaft)) for s in cal]
            )
        chosen, met[name] = choose_rule(grid)
        grids[name], rules[name] = grid, parse_rule(chosen)
    systems = {"before": ("v1", False), **systems}

    per: dict[str, Any] = {}
    for s in series:
        row: dict[str, Any] = {"set": s["set"], "group": s["group"], "fault": s.get("fault"),
                               "snapshots": len(s["r"]["v2"]),
                               "rms_onset_share": round(s["onset"] / len(s["r"]["v2"]), 3)}  # fmt: skip
        for name, (rec, shaft) in systems.items():
            row[name] = judge(s["t_h"], s["r"][rec], *rules[name], mates(s, rec, shaft), s["onset"])
        per[s["name"]] = row

    failed = [s for s in series if s["group"] != "never_failed"]
    groups = {
        "ims_only": [s["name"] for s in failed if s["set"] == "NASA IMS"],
        "calibration": [s["name"] for s in cal],
        "held_out": [s["name"] for s in held],
        "all": [s["name"] for s in failed],
    }
    by_set = {
        lab: [s["name"] for s in failed if s["set"] == lab] for lab in sorted({s["set"] for s in failed})
    }
    healthy = {}
    for s in series:
        if s["group"] != "never_failed":
            continue
        n0 = n_baseline(len(s["r"]["v2"]))
        h: dict[str, Any] = {}
        for name, (rec, shaft) in systems.items():
            level, hold, k = rules[name]
            m = mates(s, rec, shaft)
            h[f"{name}_alarm_share"] = round(float(alarm_on(s["r"][rec], level, k, m)[n0:].mean()), 4)
            h[f"{name}_warned"] = first_alarm(s["r"][rec], level, hold, k, m) is not None
        h["note"] = "did not fail (shares a shaft with 2nd_test/b1, which did): every alarm here is false"
        healthy[s["name"]] = h

    def rule_rec(name: str) -> dict[str, Any]:
        level, hold, k = rules[name]
        return {"level": level, "hold_snapshots": hold, "smooth_snapshots": k,
                "recipe": systems[name][0], "same_shaft": systems[name][1]}  # fmt: skip

    return {
        "chosen_rule": {
            **rule_rec("after"),
            "key": f"{rules['after'][0]}x{rules['after'][1]}m{rules['after'][2]}",
            "met_limits": met["after"],
            "limits": {"early_alarm_share_max": EARLY_MAX, "warned_share_min": MIN_WARNED},
        },
        "pr51_rule": {**rule_rec("pr51"), "met_limits": met["pr51"]},
        "before_rule": rule_rec("before"),
        "constants": {
            "sd_floor_log10": SD_FLOOR,
            "shaft_ratio": SHAFT_RATIO,
            "onset_rms": ONSET_RMS,
            "onset_smooth": ONSET_SMOOTH,
            "baseline_frac": BASELINE_FRAC,
        },
        "grid_on_calibration": grids["after"],
        "grid_on_calibration_pr51": grids["pr51"],
        "summary": {
            g: {name: summarise([per[n][name] for n in names]) for name in systems}
            for g, names in {**groups, **by_set}.items()
        },
        "healthy_ims": healthy,
        "per_bearing": per,
    }


def main() -> None:
    from .train import _code_hash, _git_rev

    t0 = time.time()
    rec = {"run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "git_rev": _git_rev(),
           "code_sha256": _code_hash(), "protocol": __doc__.split("Protocol")[1].split("Measures")[0].strip(),
           "early_max": EARLY_MAX, **evaluate()}  # fmt: skip
    rec["seconds"] = round(time.time() - t0, 1)
    RUNS.mkdir(exist_ok=True)
    out: Path = RUNS / f"bearings_{rec['run_id']}.json"
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    print(out)
    for name in ("before_rule", "pr51_rule", "chosen_rule"):
        r = rec[name]
        print(f"{name:12s} recipe {r['recipe']} same shaft {r['same_shaft']}: smoothed {r['smooth_snapshots']} "
              f">= {r['level']} for {r['hold_snapshots']} snapshots")  # fmt: skip
    for g, v in rec["summary"].items():
        b, p, a = v["before"], v["pr51"], v["after"]
        print(f"{g:20s} n={a['bearings']:3d}  warned {b.get('warned')}/{p.get('warned')}/{a.get('warned')}  "
              f"lead share {b.get('median_lead_share')}/{p.get('median_lead_share')}/{a.get('median_lead_share')}  "
              f"early {b.get('mean_early_alarm_share')}/{p.get('mean_early_alarm_share')}/{a.get('mean_early_alarm_share')}  "
              f"quiet {b.get('mean_quiet_alarm_share')}/{p.get('mean_quiet_alarm_share')}/{a.get('mean_quiet_alarm_share')}")  # fmt: skip
    for n, h in rec["healthy_ims"].items():
        print(f"{n} (did not fail): alarm share {h['before_alarm_share']} / {h['pr51_alarm_share']} / "
              f"{h['after_alarm_share']}")  # fmt: skip


if __name__ == "__main__":
    main()
