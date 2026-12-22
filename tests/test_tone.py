"""edge/tone.py and the choice rule of edge/tone_eval.py, on made-up rows."""

import numpy as np

from edge import tone_eval
from edge.confirm import Policy
from edge.detectors import WIDTH
from edge.quiet_eval import run_days
from edge.summary import S
from edge.tone import ToneCheck


def _rows(n: int, seed: int, tone: float = 0.0, louder: float = 0.0) -> np.ndarray:
    """tone: a tilt of the spectrum; louder: every band up by the same amount."""
    x = np.random.default_rng(seed).normal(0.0, 0.05, (n, WIDTH))
    bands = S.mel_mean.stop - S.mel_mean.start
    x[:, S.mel_mean] += louder + tone * np.linspace(-1, 1, bands)
    x[:, S.mfcc_mean] += tone
    x[:, S.log_rms] += louder
    return x


def _days(tones: list[float]) -> tuple[np.ndarray, np.ndarray]:
    return np.concatenate([_rows(30, i, t) for i, t in enumerate(tones)]), np.repeat(
        np.arange(len(tones)), 30
    )


def test_a_new_healthy_day_like_the_others_stays_below_the_level():
    x, s = _days([0.0, 0.1, 0.2, 0.3])
    c = ToneCheck.fit(x, s)
    assert c is not None and c.sessions == 4
    assert np.mean(c.risk(_rows(30, 9, 0.15)) >= 1.0) < 0.1
    assert np.mean(c.risk(_rows(30, 9, 2.0)) >= 1.5) == 1.0


def test_days_that_differ_raise_the_level():
    """The same new sound is a fault on a steady machine and normal on one whose days differ."""
    steady, moving = ToneCheck.fit(*_days([0.0] * 4)), ToneCheck.fit(*_days([0.0, 0.3, 0.6, 0.9]))
    new = _rows(30, 9, 0.5)
    assert np.median(steady.risk(new)) > 1.5 > 1.0 > np.median(moving.risk(new))


def test_loudness_alone_is_not_tone():
    c = ToneCheck.fit(*_days([0.0, 0.1, 0.2, 0.3]), names=("spectral",))
    assert np.mean(c.risk(_rows(30, 9, 0.15, louder=1.0)) >= 1.0) < 0.1


def test_too_few_sessions_gives_no_tone_check():
    assert ToneCheck.fit(*_days([0.0, 0.1])) is None


def test_tone_days_equals_the_policy():
    rng = np.random.default_rng(1)
    risk, p = rng.uniform(0, 2, 50), Policy(threshold=1.25, agree=0, k=3, n=5)
    plan = np.stack([rng.permutation(50)[:24] for _ in range(60)])
    want = [run_days(p, risk, np.zeros(50, dtype=int), d[None])["alarm_day"] > 0 for d in plan]
    assert tone_eval.tone_days(risk, plan, p).tolist() == want


def test_choice_follows_the_protocol():
    def row(hu, hn, fu, fn):
        return dict(zip(tone_eval.KINDS, (hu, hn, fu, fn), strict=True))

    a, b, c = "mfcc/worst/T1/2of3", "mfcc/worst/T1.5/2of3", "mfcc/worst/T2/2of3"
    t = {
        "today": row(0, 0.02, 0.5, 0.5),
        a: row(0.02, 0, 1, 1),
        b: row(0.01, 0.02, 0.8, 0.8),
        c: row(0, 0, 0.7, 0.7),
    }
    assert tone_eval.choose(t) == b  # a alarms on too many healthy days
    assert tone_eval.choose({"today": t["today"], a: t[a]}) == "today"


def test_clips_are_split_by_condition():
    def clip(part, dom, lab, i, cond):
        return f"fan/{part}/section_00_{dom}_{part}_{lab}_{i:04d}_{cond}.wav"

    names = [clip("train", "source", "normal", i, f"v_{i % 2}") for i in range(20)]
    names += [clip("train", "target", "normal", 30, "v_9"), clip("test", "target", "anomaly", 0, "v_9")]
    learn, session, test = tone_eval.pick_clips(names, "00")
    assert len(learn) == 20 and sorted(set(session)) == list(range(6))  # 2 conditions, 3 parts each
    assert not any("target" in n for n in learn) and len(test["faulty_new"]) == 1
