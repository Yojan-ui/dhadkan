"""edge/compressor.py on made-up rows: a machine like its learned normal stays quiet, a clearly changed one alarms."""

import numpy as np

from edge import compressor
from edge.detectors import AE_COL, WIDTH
from edge.summary import S

OK = {
    "ok": True,
    "reasons": [],
    "clipped_share": 0.0,
    "dropout_share": 0.0,
    "seconds": 10.0,
    "burst_share": 0.0,
}


def _rows(n: int, seed: int, louder: float = 0.0, tone: float = 0.0) -> tuple[np.ndarray, list[dict]]:
    rng = np.random.default_rng(seed)
    x = rng.normal(0.0, 0.05, (n, WIDTH))
    x[:, S.log_rms] += -1.0 + louder
    x[:, S.mel_mean] += louder
    x[:, S.mfcc_mean] += tone
    x[:, AE_COL] = rng.normal(1.0, 0.05, n) + tone
    return x, [dict(OK) for _ in range(n)]


def _learned(tmp_path):
    db = tmp_path / "learned.db"
    info = compressor.learn(db, [_rows(60, 1), _rows(60, 2)])
    assert info["readings"] == 120
    return db, info["ts"]


def test_healthy_recording_stays_quiet(tmp_path):
    db, ts = _learned(tmp_path)
    r = compressor.play(db, *_rows(30, 3), ts=ts)
    assert r["readings"] == r["scored"] == 30 and r["alarms_raised"] == 0


def test_louder_and_different_recording_alarms(tmp_path):
    """The check on the check: if this fails, a poor score on the real compressor means nothing."""
    db, ts = _learned(tmp_path)
    r = compressor.play(db, *_rows(30, 4, louder=0.6, tone=1.0), ts=ts)
    assert r["alarms_raised"] == 1 and r["first_alarm"] <= 3 and r["days_flagged"] == r["days"]


def test_short_tail_belongs_to_the_day_before(tmp_path):
    db, ts = _learned(tmp_path)
    assert [compressor.play(db, *_rows(n, 5), ts=ts)["days"] for n in (5, 24, 30, 48)] == [1, 1, 1, 2]


def test_by_detector_separates_tone_from_loudness():
    data = {f"normal_id_0{i}": _rows(40, 10 + i) for i in range(3)} | {
        "anomaly_id_00": _rows(40, 20, tone=1.0)
    }
    d = compressor.by_detector(data)
    assert d["mfcc"]["auc"] > 0.95 and abs(d["rms"]["auc"] - 0.5) < 0.2
    assert len(d["rms"]["healthy_over_alarm"]) == 3
