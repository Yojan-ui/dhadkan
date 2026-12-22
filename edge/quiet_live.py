"""The false-alarm result on the 12 unseen machines, heard the way the live app hears them today.

    python -m edge.quiet_live --zips <folder>    -> docs/runs/quiet_live_<UTC>.json

edge/quiet_eval.py measured the shipped rule on 7-8 Dec 2026, before the burst filter (edge/summary.py) went into the
live app on 21 Dec. This repeats its unseen-machine part with that filter off and on, everything else the same, and
adds a look at how small the loudness changes behind the caught faults are: the same rule when changes below a
minimum number of dB are ignored.

<folder> holds eval_data_train_*.zip (https://zenodo.org/records/3727685), eval_data_test_*.zip
(https://zenodo.org/records/3841772) for fan, pump, slider and valve, and eval_data_list.csv
(https://zenodo.org/records/3951620). CC BY-NC-SA 4.0. The autoencoder is calibrated on all of a machine's healthy
training clips, as in the live app (edge/quiet_eval.py used 10 of them).
"""

import argparse
import json
import re
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from data.real import parse_truth

from . import summary
from .config import ROOT, RUNS
from .confirm import CHOSEN, OperatingStates
from .detectors import AE_COL, WIDTH
from .quiet_eval import DAYS, days
from .summary import S
from .tone_eval import read_clip, today_days

TYPES = ("fan", "pump", "slider", "valve")
IDS = ("01", "03", "05")
MIN_DB = (0.0, 1.0, 2.0, 3.0)
CACHE = ROOT / "data" / "cache" / "quiet_live"
_MODELS: dict[str, Any] = {}


def _rows(args: tuple[str, Path, list[str]]) -> np.ndarray:
    """(clips, 2, WIDTH): each clip's summary with the burst filter off and as the live app sets it."""
    from .runtime import EdgeModel

    mtype, path, names = args
    m = _MODELS.setdefault(mtype, EdgeModel(mtype))
    unit = next(iter(m.meta["units"]))  # only the raw score is used
    x = np.empty((len(names), 2, WIDTH))
    with zipfile.ZipFile(path) as z:
        for i, n in enumerate(names):
            a = read_clip(z, n)
            for j, gate in enumerate((False, summary.gate_for(mtype))):
                x[i, j, : summary.DIM] = summary.summarise(a, gate=gate)
            x[i, :, AE_COL] = float(m.score_audio(a, unit)["score"])
    return x


def load(
    ex: ProcessPoolExecutor, zips: Path, mtype: str, part: str, truth: dict[str, int]
) -> dict[str, np.ndarray]:
    out = CACHE / f"{mtype}_{part}.npz"
    if not out.exists():
        path = zips / f"eval_data_{part}_{mtype}.zip"
        with zipfile.ZipFile(path) as z:
            names = sorted(n for n in z.namelist() if n.endswith(".wav"))
        x = np.concatenate(
            list(ex.map(_rows, [(mtype, path, names[i : i + 60]) for i in range(0, len(names), 60)]))
        )
        ids = [re.search(r"id_(\d\d)_", n)[1] for n in names]
        y = [truth[Path(n).name] if part == "test" else 0 for n in names]
        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez(out, x=x, id=np.array(ids), y=np.array(y))
    return dict(np.load(out))


def loudness_change(st: OperatingStates, x: np.ndarray, state: np.ndarray) -> np.ndarray:
    """dB between each reading and the usual loudness of the operating state it was judged against."""
    centre = np.array([20 * float(m.loud[0][0]) for m in st.models])
    return np.abs(20 * x[:, S.log_rms][:, 0] - centre[state])


def score_machine(learn: np.ndarray, x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    st = OperatingStates(["rms"]).fit(learn)
    sc = st.score(x)
    db = loudness_change(st, x, sc["state"])
    out: dict[str, Any] = {"learned": len(learn), "faulty_median_db": round(float(np.median(db[y == 1])), 2),
                           "healthy_median_db": round(float(np.median(db[y == 0])), 2), "min_db": {}}  # fmt: skip
    for f in MIN_DB:
        rng = np.random.default_rng(0)
        risk = np.where(db >= f, sc["risk"], np.minimum(sc["risk"], 0.99))
        day = [today_days({"risk": risk, "agree": sc["agree"]}, days(rng, np.flatnonzero(y == k), DAYS)).mean()
               for k in (0, 1)]  # fmt: skip
        out["min_db"][f"{f:g}"] = {"healthy_day_alarm": float(day[0]), "faulty_day_caught": float(day[1])}
    return out


def _job(args: tuple[str, str, int]) -> tuple[str, int, dict[str, Any]]:
    t, i, j = args
    tr, te = (dict(np.load(CACHE / f"{t}_{p}.npz")) for p in ("train", "test"))
    a, b = tr["id"] == i, te["id"] == i
    return f"{t}/id_{i}", j, score_machine(tr["x"][a, j], te["x"][b, j], te["y"][b])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zips", type=Path, default=ROOT / "data" / "raw_dcase2020_eval")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    t0 = time.time()
    truth = parse_truth((args.zips / "eval_data_list.csv").read_text(encoding="utf-8"))
    with ProcessPoolExecutor(args.workers) as ex:
        for t in TYPES:
            for part in ("train", "test"):
                load(ex, args.zips, t, part, truth[t])
                print("rows", t, part, flush=True)
        res = list(ex.map(_job, [(t, i, j) for t in TYPES for i in IDS for j in (0, 1)]))
    rec: dict[str, Any] = {"run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "policy": CHOSEN.as_dict(),
                           "what": "shipped rule on 12 unseen DCASE 2020 machines, burst filter off / as live"}  # fmt: skip
    for j, name in enumerate(("filter_off", "as_live")):
        per = {m: r for m, k, r in res if k == j}
        mean = {f"{f:g}": {k: float(np.mean([r["min_db"][f"{f:g}"][k] for r in per.values()]))
                for k in ("healthy_day_alarm", "faulty_day_caught")} for f in MIN_DB}  # fmt: skip
        rec[name] = {"mean_by_min_db": mean, "per_machine": per}
        for f, v in mean.items():
            print(name, f"min {f} dB", {k: round(100 * x, 2) for k, x in v.items()})
    rec["seconds"] = round(time.time() - t0, 1)
    path = RUNS / f"quiet_live_{rec['run_id']}.json"
    path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    print("wrote", path)


if __name__ == "__main__":
    main()
