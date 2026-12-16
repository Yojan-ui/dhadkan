"""Which clip is used for what. Splits are deterministic (sorted file names).

pump, fan, valve, slider: DCASE 2020 Task 2 development set, official splits. The train split is
  normal only; its last 10 clips per machine ID are held out (val) for that machine's alarm level.
  The test split (normal + anomalous) is the one the DCASE baseline is scored on.
gearbox: MIMII DUE (DCASE 2021 Task 2 development set), source and target (changed speed/load) test.
unseen: the DCASE 2020 EVALUATION machine IDs (01, 03, 05; data/raw/dcase2020_eval, `python -m data.real
  dcase2020-eval`). Never used to train the autoencoders; edge/compare.py reports them as a third group.

DHADKAN_TRAIN_PER_ID=N caps the normal training clips per DCASE machine ID at the first N (sorted), so a
run can be repeated on the 100-per-ID subset the 16 Nov models were trained on ("before") and on the full
set ("after") from the same download.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from .config import RAW


@dataclass(frozen=True)
class Clip:
    path: Path
    mtype: str  # pump | fan | valve | slider | gearbox
    unit: str  # pump/id_00, gearbox/section_01, ...
    split: str  # train | val | test
    label: int  # 0 normal, 1 anomalous
    condition: str  # test (DCASE 2020) | source | target (gearbox)


def _split_normals(files: list[Path], n_val: int, n_test: int) -> list[tuple[Path, str]]:
    files = sorted(files)
    n_train = len(files) - n_val - n_test
    return (
        [(f, "train") for f in files[:n_train]]
        + [(f, "val") for f in files[n_train : n_train + n_val]]
        + [(f, "test") for f in files[n_train + n_val :]]
    )


def train_cap() -> int | None:
    v = os.environ.get("DHADKAN_TRAIN_PER_ID", "").strip()
    return int(v) if v else None


def dcase2020(mtype: str, n_val: int = 10, folder: str = "dcase2020") -> list[Clip]:
    root = RAW / folder / mtype
    clips = []
    # IDs from train and test: the deployed image ships only test clips (data/demo_clips) for replay.
    ids = sorted({f.name.split("_")[2] for sub in ("train", "test") for f in (root / sub).glob("*_id_*.wav")})
    for i in ids:
        unit = f"{mtype}/id_{i}"
        train = sorted((root / "train").glob(f"normal_id_{i}_*.wav"))[: train_cap()]
        clips += [Clip(f, mtype, unit, "train", 0, "test") for f in train[:-n_val]]
        clips += [Clip(f, mtype, unit, "val", 0, "test") for f in train[-n_val:]]
        for f in sorted((root / "test").glob(f"*_id_{i}_*.wav")):
            clips.append(Clip(f, mtype, unit, "test", int(f.name.startswith("anomaly")), "test"))
    return clips


def gearbox() -> list[Clip]:
    clips = []
    root = RAW / "mimii_due" / "gearbox"
    for sec in ("00", "01", "02"):
        unit = f"gearbox/section_{sec}"
        train = list((root / "train").glob(f"section_{sec}_*.wav"))
        for f, s in _split_normals(train, n_val=10, n_test=0):
            clips.append(Clip(f, "gearbox", unit, s, 0, "source"))
        for domain in ("source", "target"):
            for f in sorted((root / f"{domain}_test").glob(f"section_{sec}_*.wav")):
                clips.append(Clip(f, "gearbox", unit, "test", int("_anomaly_" in f.name), domain))
    return clips


# The condition each type is headlined on (the other conditions are stress tests).
HEADLINE = {"pump": "test", "fan": "test", "valve": "test", "slider": "test", "gearbox": "source"}
HEADLINE_CONDITIONS = ("test", "source")


def clips_for(mtype: str) -> list[Clip]:
    return gearbox() if mtype == "gearbox" else dcase2020(mtype)


UNSEEN_FOLDER = "dcase2020_eval"


def unseen(mtype: str) -> list[Clip]:
    """Evaluation machine IDs of a DCASE type ([] when not downloaded, or for the gearbox)."""
    return [] if mtype == "gearbox" else dcase2020(mtype, folder=UNSEEN_FOLDER)


def is_unseen(unit: str) -> bool:
    """DCASE 2020 development IDs are even (00-06); its evaluation IDs are odd (01, 03, 05)."""
    tail = unit.split("_")[-1]
    return unit.split("/")[1].startswith("id_") and tail.isdigit() and int(tail) % 2 == 1
