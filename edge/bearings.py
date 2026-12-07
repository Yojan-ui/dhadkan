"""Early warning on every real run-to-failure bearing we have: NASA IMS (4 failures), FEMTO-ST PRONOSTIA (17)
and XJTU-SY (15), when downloaded (`python -m data.real femto xjtu`).

    python -m edge.bearings        -> docs/runs/bearings_<UTC>.json

Health score per bearing, the same recipe as edge/ims.py: the first 10% of its own snapshots define normal,
log band energies are z-scored against them, mean z^2, divided by the 95th percentile of that healthy start
(1.0 = alarm level). No bearing's data is used to score another; what IS learnt across bearings is the
ALARM RULE: the level the 3-snapshot mean must reach, and for how many snapshots in a row.

Protocol (the rule is chosen on some bearings and reported on the others):
  * CALIBRATION bearings: NASA IMS (4) + FEMTO Learning_set (6). Every candidate rule is scored on them.
    Chosen: the rule that warns on the most bearings before the end of the run while the mean early-alarm
    share stays at or under EARLY_MAX; ties go to the longer median lead time (as a share of the life).
  * HELD-OUT bearings: FEMTO test bearings (11, full runs) + XJTU-SY (15). Scored once with the chosen rule.
  * "Before" is the rule the dashboard used until now (level 1.0, held for 6 snapshots), on the same bearings.

Measures, per bearing: life (hours), first alarm, lead time = end of run - first alarm (hours, and share of
the life), and the EARLY-ALARM SHARE: the share of snapshots between the end of the healthy start and half
the life on which the alarm is on. No run-to-failure set labels when wear began, so that share is a proxy
for false alarms (early wear can be real), not a false-alarm rate. The three IMS test-2 bearings that did
not fail give a true false-alarm check. The end of a FEMTO run is the organisers' 20 g criterion, not a
seized bearing; XJTU-SY runs stop when amplitude passes 10x the healthy level (its paper's criterion).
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


def health(x: np.ndarray, fs: float) -> np.ndarray:
    e = band_energies(x, fs)
    n0 = max(10, int(len(e) * BASELINE_FRAC))
    mu, sd = e[:n0].mean(axis=0), e[:n0].std(axis=0) + 1e-6
    raw = (((e - mu) / sd) ** 2).mean(axis=1)
    return raw / np.percentile(raw[:n0], 95)


def rolling3(r: np.ndarray) -> np.ndarray:
    return np.convolve(r, np.ones(3) / 3, mode="full")[: len(r)]


def smooth(r: np.ndarray, k: int) -> np.ndarray:
    """k = 3: the dashboard's 3-snapshot mean. Larger k: causal rolling median (past k snapshots only)."""
    if k <= 3:
        return rolling3(r)
    from numpy.lib.stride_tricks import sliding_window_view

    padded = np.concatenate([np.full(k - 1, r[0]), r])
    return np.median(sliding_window_view(padded, k), axis=1)


def first_alarm(r: np.ndarray, level: float, hold: int, k: int = 3) -> int | None:
    above = smooth(r, k) >= level
    start = max(10, int(len(r) * BASELINE_FRAC))
    run = 0
    for i in range(start, len(r)):
        run = run + 1 if above[i] else 0
        if run >= hold:
            return i - hold + 1
    return None


def judge(t_h: np.ndarray, r: np.ndarray, level: float, hold: int, k: int = 3) -> dict[str, Any]:
    life = float(t_h[-1] - t_h[0])
    i = first_alarm(r, level, hold, k)
    n0 = max(10, int(len(r) * BASELINE_FRAC))
    half = int(np.searchsorted(t_h, t_h[0] + life / 2))
    early = smooth(r, k)[n0:half] >= level
    out: dict[str, Any] = {
        "life_h": round(life, 3),
        "early_alarm_share": round(float(early.mean()), 4) if len(early) else None,
        "warned": i is not None,
    }
    if i is not None:
        lead = float(t_h[-1] - t_h[i])
        out.update(first_alarm_h=round(float(t_h[i] - t_h[0]), 3), lead_h=round(lead, 3),
                   lead_share=round(lead / life, 4) if life else None)  # fmt: skip
    return out


# ------------------------------------------------------------------------------------------- the bearings


def _series() -> list[dict[str, Any]]:
    """Every run-to-failure bearing on disk: name, set, group, fs, time in hours, snapshots."""
    out = []
    ims_dir = RAW / "ims"
    if (ims_dir / "meta.json").exists():
        from . import ims

        for (test, b), kind in ims.FAILED.items():
            t, x = ims.load(test, b)
            out.append({"name": f"ims/{test}/{b}", "set": "NASA IMS", "group": "calibration", "fs": ims.FS,
                        "t_h": t * 24, "x": x, "fault": kind})  # fmt: skip
    for folder, label, fs in (("femto", "FEMTO-ST PRONOSTIA", 25_600.0), ("xjtu", "XJTU-SY", 25_600.0)):
        d = RAW / folder
        if not (d / "meta.json").exists():
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        for name, info in sorted(meta["bearings"].items()):
            group = "calibration" if info.get("set") == "learning" else "held_out"
            out.append({"name": f"{folder}/{name}", "set": label, "group": group, "fs": fs,
                        "t_h": np.load(d / f"{name}_t.npy") / 3600, "x": np.load(d / f"{name}.npy")})  # fmt: skip
    return out


def healthy_ims() -> dict[str, Any]:
    from . import ims

    res = {}
    if not (RAW / "ims" / "meta.json").exists():
        return res
    for test, b in ims.HEALTHY:
        t, x = ims.load(test, b)
        res[f"ims/{test}/{b}"] = (t * 24, health(x, ims.FS))
    return res


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"bearings": 0}
    warned = [r for r in rows if r["warned"]]
    early = [r["early_alarm_share"] for r in rows if r["early_alarm_share"] is not None]
    return {
        "bearings": len(rows),
        "warned": len(warned),
        "warned_share": round(len(warned) / len(rows), 3),
        "median_lead_h": round(float(np.median([r["lead_h"] for r in warned])), 3) if warned else None,
        "median_lead_share": (
            round(float(np.median([r["lead_share"] for r in warned])), 3) if warned else None
        ),
        "mean_early_alarm_share": round(float(np.mean(early)), 4) if early else None,
    }


def evaluate() -> dict[str, Any]:
    series = _series()
    if not series:
        raise SystemExit("no run-to-failure bearings on disk: python -m data.real ims femto xjtu")
    for s in series:
        s["r"] = health(s["x"], s["fs"])
        del s["x"]
    cal = [s for s in series if s["group"] == "calibration"]
    held = [s for s in series if s["group"] == "held_out"]

    grid = {}
    for level, hold, k in itertools.product(LEVELS, HOLDS, SMOOTH):
        grid[f"{level}x{hold}m{k}"] = summarise([judge(s["t_h"], s["r"], level, hold, k) for s in cal])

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
    lv, rest = chosen.split("x")
    level, hold, k = float(lv), int(rest.split("m")[0]), int(rest.split("m")[1])
    met = key(chosen)[0]

    per: dict[str, Any] = {}
    for s in series:
        per[s["name"]] = {"set": s["set"], "group": s["group"], "fault": s.get("fault"),
                          "snapshots": len(s["r"]),
                          "before": judge(s["t_h"], s["r"], *BEFORE),
                          "after": judge(s["t_h"], s["r"], level, hold, k)}  # fmt: skip

    def agg(names: list[str], which: str) -> dict[str, Any]:
        return summarise([per[n][which] for n in names])

    groups = {
        "ims_only": [s["name"] for s in series if s["set"] == "NASA IMS"],
        "calibration": [s["name"] for s in cal],
        "held_out": [s["name"] for s in held],
        "all": [s["name"] for s in series],
    }
    by_set = {
        lab: [s["name"] for s in series if s["set"] == lab] for lab in sorted({s["set"] for s in series})
    }
    healthy = {}
    for name, (_t_h, r) in healthy_ims().items():
        n0 = max(10, int(len(r) * BASELINE_FRAC))
        healthy[name] = {
            "before_alarm_share": round(float((rolling3(r)[n0:] >= BEFORE[0]).mean()), 4),
            "after_alarm_share": round(float((smooth(r, k)[n0:] >= level).mean()), 4),
            "before_warned": first_alarm(r, *BEFORE) is not None,
            "after_warned": first_alarm(r, level, hold, k) is not None,
            "note": "did not fail (shares a shaft with 2nd_test/b1, which did): every alarm here is false",
        }
    return {
        "chosen_rule": {
            "level": level,
            "hold_snapshots": hold,
            "smooth_snapshots": k,
            "key": chosen,
            "met_limits": met,
            "limits": {"early_alarm_share_max": EARLY_MAX, "warned_share_min": MIN_WARNED},
        },
        "before_rule": {"level": BEFORE[0], "hold_snapshots": BEFORE[1], "smooth_snapshots": BEFORE[2]},
        "grid_on_calibration": grid,
        "summary": {
            g: {"before": agg(n, "before"), "after": agg(n, "after")} for g, n in {**groups, **by_set}.items()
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
    r = rec["chosen_rule"]
    print(
        f"rule chosen on calibration bearings: 3-snapshot mean >= {r['level']} for {r['hold_snapshots']} snapshots"
    )
    for g, v in rec["summary"].items():
        b, a = v["before"], v["after"]
        print(f"{g:22s} n={a['bearings']:3d}  warned {b.get('warned')}->{a.get('warned')}  "
              f"lead share {b.get('median_lead_share')}->{a.get('median_lead_share')}  "
              f"early {b.get('mean_early_alarm_share')}->{a.get('mean_early_alarm_share')}")  # fmt: skip
    for n, h in rec["healthy_ims"].items():
        print(f"{n} (healthy): alarm share {h['before_alarm_share']} -> {h['after_alarm_share']}")


if __name__ == "__main__":
    main()
