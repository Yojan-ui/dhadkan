"""Dhadkan on a real machine in a working factory: 9 hours of one air compressor, healthy and unhealthy.

    python -m edge.compressor --root <folder with the wav files>      -> docs/runs/compressor_<UTC>.json
    python -m edge.compressor --root <folder> --download              fetches the 26 files first (1.1 GB)

Data: Shaikh, Jawarkar, Ahmed, "Sound database of Industrial Machine for Audio Anomaly Detection" (2024),
https://zenodo.org/records/12685116, CC BY 4.0. One air compressor recorded where it works. The authors mixed in
no other sound and damaged nothing on purpose. 5 healthy recordings (normal_id_00-04) and 21 unhealthy files.

Protocol, written before any score was looked at. Nothing is tuned here: detectors, cut-offs and the alarm rule are
the ones the live app ships.
  * A reading is 10 s, back to back, summarised as the live app does (burst filter on, listening model of the
    "compressor" preset in data/presets.yaml: pump).
  * Leave one healthy recording out: the app learns the machine's normal from the other 4, then hears the one it has
    never heard. Every alarm there is a FALSE alarm. Repeated for all 5.
  * Each unhealthy file is then played to each of the 5 learned normals, from a fresh start every time.
  * Learning and scoring go through edge/baseline.BaselineStore and edge/confirm.CHOSEN, the live app's own path
    (operating states, idle gate, 2 detectors, 2 of the last 3 readings).
  * A "machine-day" is 24 readings in a row, as in docs/FALSE_ALARMS.md, so healthy and unhealthy sound are judged
    on the same footing. A file shorter than that is one short day.
  * `by_detector` in the record was added AFTER the main result was seen, to explain it: each detector the project
    already has, on its own, over the same 5 splits. It is a look at why, not a score of the live app.
Limits: one machine. Readings are back to back, not an hour apart. Healthy and unhealthy sound come from different
files, so a different phone position or recording level can look like a fault, or hide one.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from . import features, scoring, summary
from .baseline import BaselineStore
from .config import ROOT, RUNS
from .confirm import CHOSEN
from .detectors import AE_COL, DETECTORS, WIDTH, MachineModel, chosen
from .runtime import EdgeModel

RECORD = "https://zenodo.org/api/records/12685116"
CACHE = ROOT / "data" / "cache" / "compressor"
MTYPE = "pump"  # data/presets.yaml: kind compressor -> model pump
READ_S = 10
DAY = 24


def download(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(RECORD, timeout=60) as r:
        files = json.load(r)["files"]
    for f in sorted(files, key=lambda x: x["size"]):
        path, want = root / f["key"], f["checksum"].removeprefix("md5:")
        if path.exists() and hashlib.md5(path.read_bytes()).hexdigest() == want:
            continue
        with urllib.request.urlopen(f["links"]["self"], timeout=120) as r, path.open("wb") as out:
            shutil.copyfileobj(r, out)
        if hashlib.md5(path.read_bytes()).hexdigest() != want:
            raise OSError(f"{f['key']}: checksum differs, run again")
        print("got", f["key"], flush=True)


def _rows(path: Path) -> tuple[str, np.ndarray, list[dict[str, Any]]]:
    """One wav -> (name, a summary row per 10 s reading, its quality), cached."""
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / f"{path.stem}_{path.stat().st_size}.json"
    if cache.exists():
        d = json.loads(cache.read_text(encoding="utf-8"))
        return path.stem, np.array(d["rows"], dtype=np.float64).reshape(-1, WIDTH), d["quality"]
    model = EdgeModel(MTYPE)
    unit = next(iter(model.meta["units"]))  # only the raw score is used, never this unit's own alarm level
    audio, n = features.load(path), READ_S * features.SR
    gate = summary.gate_for(MTYPE)
    rows, quality = [], []
    for i in range(0, len(audio) - n + 1, n):
        a = audio[i : i + n]
        row = np.full(WIDTH, np.nan)
        row[: summary.DIM] = summary.summarise(a, gate=gate)
        row[AE_COL] = float(model.score_audio(a, unit)["score"])
        rows.append(row)
        quality.append(summary.quality(a, gate=gate))
    x = np.array(rows).reshape(-1, WIDTH)
    cache.write_text(json.dumps({"rows": x.tolist(), "quality": quality}), encoding="utf-8")
    return path.stem, x, quality


def learn(db: Path, parts: list[tuple[np.ndarray, list[dict[str, Any]]]]) -> dict[str, Any]:
    """The live app's learning period on these recordings. Returns what it learned."""
    s = BaselineStore(db)
    s.register("compressor", MTYPE, learning_days=30, now=0.0)
    ts = 0.0
    for x, q in parts:
        for row, ql in zip(x, q, strict=True):
            ts += READ_S
            s.observe("compressor", row, ql, ts=ts)
    s.finish_learning("compressor", now=ts)
    out = {
        "readings": s.versions("compressor")[0]["n_rows"],
        "states": s.operating_states("compressor"),
        "ts": ts,
    }
    s.db.close()
    return out


def play(db: Path, x: np.ndarray, quality: list[dict[str, Any]], ts: float) -> dict[str, Any]:
    """Play one file to a copy of a learned machine; the app's decision after every reading."""
    s = BaselineStore(db)
    risks: list[float | None] = []
    agrees: list[int | None] = []
    decisions, excluded = [], []
    for row, ql in zip(x, quality, strict=True):
        ts += READ_S
        o = s.observe("compressor", row, ql, ts=ts)
        excluded.append(o["excluded"] if o["risk"] is None else None)
        if o["risk"] is not None:
            risks.append(o["risk"])
            agrees.append(o.get("agree"))
            decisions.append(CHOSEN.decide(risks, agrees)["decision"])
        else:  # not scored: the app raises nothing on this reading
            decisions.append("unscored")
    s.db.close()
    alarm = np.array([d == "alarm" for d in decisions])
    days = [alarm[i : i + DAY] for i in range(0, len(alarm), DAY)]
    if len(days) > 1 and len(days[-1]) < DAY:  # a short tail belongs to the day before it
        tail = days.pop()
        days[-1] = np.concatenate([days[-1], tail])
    onsets = int(np.sum(alarm & ~np.r_[False, alarm[:-1]]))
    return {"readings": len(alarm), "scored": len(risks), "unscored": {k: excluded.count(k) for k in set(excluded) if k},
            "alarm_readings": int(alarm.sum()), "alarms_raised": onsets,
            "first_alarm": int(np.argmax(alarm)) + 1 if alarm.any() else None,
            "days": len(days), "days_flagged": int(sum(d.any() for d in days)),
            "median_risk": float(np.median(risks)) if risks else None,
            "risk": [round(float(r), 3) for r in risks if r is not None]}  # fmt: skip


def _fold(args: tuple[str, dict[str, tuple[np.ndarray, list[dict[str, Any]]]]]) -> dict[str, Any]:
    held, data = args
    normals = sorted(k for k in data if k.startswith("normal"))
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "learned.db"
        info = learn(base, [data[k] for k in normals if k != held])
        out: dict[str, Any] = {"learned": info, "healthy": {}, "unhealthy": {}}
        for name in [held, *sorted(k for k in data if k.startswith("anomaly"))]:
            db = Path(tmp) / f"{name}.db"
            shutil.copyfile(base, db)
            r = play(db, *data[name], ts=info["ts"])
            out["healthy" if name == held else "unhealthy"][name] = r
    good = out["healthy"][held]["risk"]
    for r in out["unhealthy"].values():
        bad = r["risk"]
        r["auc"] = scoring.auc([0] * len(good) + [1] * len(bad), good + bad) if good and bad else None
    return out


def by_detector(data: dict[str, tuple[np.ndarray, list[dict[str, Any]]]]) -> dict[str, Any]:
    """Each detector alone, leave one healthy recording out. auc: a random unhealthy reading scores above a random
    reading of the unheard healthy recording (mean over files and splits). healthy_over_alarm: share of the unheard
    healthy recording at or above the alarm level learned from the other 4, one value per split."""
    normals = sorted(k for k in data if k.startswith("normal"))
    bad = sorted(k for k in data if k.startswith("anomaly"))
    out = {}
    for name in DETECTORS:
        aucs, over = [], []
        for held in normals:
            m = MachineModel([name]).fit(np.concatenate([data[k][0] for k in normals if k != held]))
            good = [float(r) for r in m.risk(data[held][0])]
            over.append(round(float(np.mean(np.array(good) >= 1.0)), 3))
            for k in bad:
                r = [float(v) for v in m.risk(data[k][0])]
                aucs.append(scoring.auc([0] * len(good) + [1] * len(r), good + r))
        out[name] = {"auc": round(float(np.mean(aucs)), 3), "healthy_over_alarm": over}
    return out


def evaluate(root: Path, workers: int = 4) -> dict[str, Any]:
    files = sorted(root.glob("normal_*.wav")) + sorted(root.glob("anomaly_*.wav"))
    if not files:
        raise SystemExit(f"no normal_*.wav / anomaly_*.wav in {root}; add --download")
    with ProcessPoolExecutor(workers) as ex:
        data = {name: (x, q) for name, x, q in ex.map(_rows, files) if len(x)}
        normals = [k for k in data if k.startswith("normal")]
        folds = dict(zip(normals, ex.map(_fold, [(n, data) for n in normals]), strict=True))
    healthy = [f["healthy"][n] for n, f in folds.items()]
    names = [k for k in data if k.startswith("anomaly")]
    per_file = {}
    for k in names:
        rs = [f["unhealthy"][k] for f in folds.values()]
        aucs = [r["auc"] for r in rs if r["auc"] is not None]
        per_file[k] = {"minutes": round(rs[0]["readings"] * READ_S / 60, 1), "caught_in_folds": sum(r["alarms_raised"] > 0 for r in rs),
                       "days_flagged_share": float(np.mean([r["days_flagged"] / r["days"] for r in rs])),
                       "first_alarm_readings": [r["first_alarm"] for r in rs],
                       "auc": float(np.mean(aucs)) if aucs else None}  # fmt: skip
    n_h, n_u = sum(h["readings"] for h in healthy), [f["unhealthy"][k] for f in folds.values() for k in names]
    return {
        "hours": {"healthy": round(n_h * READ_S / 3600, 2), "unhealthy": round(sum(len(data[k][0]) for k in names) * READ_S / 3600, 2)},
        "healthy_days": sum(h["days"] for h in healthy), "healthy_days_flagged": sum(h["days_flagged"] for h in healthy),
        "healthy_alarm_readings_share": sum(h["alarm_readings"] for h in healthy) / n_h,
        "unhealthy_files": len(names), "caught_in_every_fold": sum(v["caught_in_folds"] == len(folds) for v in per_file.values()),
        "caught_in_most_folds": sum(v["caught_in_folds"] > len(folds) / 2 for v in per_file.values()),
        "unhealthy_days_flagged_share": sum(r["days_flagged"] for r in n_u) / sum(r["days"] for r in n_u),
        "mean_auc": float(np.mean([v["auc"] for v in per_file.values() if v["auc"] is not None])),
        "by_detector": by_detector(data), "per_file": per_file, "folds": folds,
    }  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=ROOT / "data" / "raw_compressor")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    if args.download:
        download(args.root)
    t0 = time.time()
    res = evaluate(args.root, args.workers)
    rec = {"run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "what": "live app on a real compressor",
           "source": "https://zenodo.org/records/12685116 (CC BY 4.0)", "model": MTYPE, "reading_s": READ_S,
           "day_readings": DAY, "detector": chosen(), "policy": CHOSEN.as_dict(), **res,
           "seconds": round(time.time() - t0, 1)}  # fmt: skip
    path = RUNS / f"compressor_{rec['run_id']}.json"
    path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in rec.items() if k != "folds"}, indent=1))
    print("wrote", path)


if __name__ == "__main__":
    main()
