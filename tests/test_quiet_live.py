"""edge/quiet_live.py on made-up rows: the smallest loudness change that may count."""

import numpy as np

from edge import quiet_live
from edge.confirm import OperatingStates
from edge.detectors import WIDTH
from edge.summary import S


def _rows(n: int, seed: int, db: float = 0.0) -> np.ndarray:
    x = np.random.default_rng(seed).normal(0.0, 0.002, (n, WIDTH))
    x[:, S.log_rms] += -2.0 + db / 20
    x[:, S.mel_mean] += db / 10
    x[:, S.mel_p95] += db / 5  # clicks change too, so a second view backs the alarm
    return x


def test_loudness_change_is_in_db():
    st = OperatingStates(["rms"]).fit(_rows(60, 0))
    x = _rows(20, 1, db=2.0)
    assert np.allclose(quiet_live.loudness_change(st, x, st.score(x)["state"]), 2.0, atol=0.2)


def test_tiny_change_on_a_steady_machine_alarms_until_a_minimum_is_set():
    x = np.concatenate([_rows(30, 1), _rows(30, 2, db=0.7)])
    r = quiet_live.score_machine(_rows(60, 0), x, np.repeat([0, 1], 30))
    assert 0.6 < r["faulty_median_db"] < 0.8
    assert r["min_db"]["0"]["faulty_day_caught"] == 1.0 and r["min_db"]["1"]["faulty_day_caught"] == 0.0
