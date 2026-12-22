"""Alarm only when sure (edge/confirm.py): persistence, cross-check, re-record when unsure, learned operating states."""

from datetime import datetime

import numpy as np

from edge.baseline import BaselineStore
from edge.confirm import CHOSEN, TODAY, OperatingStates, Policy
from edge.quiet_eval import policies, run_days
from server import health
from tests.test_baseline import OK, fault_row, normal_rows

NOW = datetime(2026, 12, 8, 10, 0)
P = Policy(threshold=1.5, agree=2, k=2, n=3)


def test_one_odd_reading_asks_for_a_fresh_recording_never_an_alarm():
    assert P.decide([0.2, 0.4, 3.0], [0, 1, 5])["decision"] == "rerecord"
    assert P.decide([0.2, 0.4, 0.3], [0, 0, 0])["decision"] == "ok"


def test_a_loud_reading_one_detector_alone_backs_is_not_confirmed():
    out = P.decide([2.5, 2.6, 2.7], [1, 1, 1])
    assert out["decision"] == "rerecord" and "detector" in out["reason"]


def test_two_of_three_confirmed_readings_alarm():
    assert P.decide([0.3, 2.0, 2.4], [0, 3, 4])["decision"] == "alarm"
    # ... but not when the newest reading is back to normal
    assert P.decide([2.0, 2.4, 0.3], [3, 4, 0])["decision"] == "ok"


def test_vectorised_days_match_the_policy_one_reading_at_a_time():
    rng = np.random.default_rng(3)
    risk = rng.gamma(1.0, 0.8, 300)
    agree = rng.integers(0, 6, 300)
    plan = np.stack([rng.choice(300, 24, replace=False) for _ in range(50)])
    for p in (
        P,
        TODAY,
        CHOSEN,
        Policy(1.0, 0, 3, 5),
        Policy(agree=2, drift=1.5, h=3.0),
        Policy(drift=1.0, h=5.0, states=True),
    ):
        loop = []
        for day in plan:
            dec = [
                p.decide(risk[day[: i + 1]].tolist(), agree[day[: i + 1]].tolist())["decision"]
                for i in range(24)
            ]
            loop.append("alarm" in dec)
        assert run_days(p, risk, agree, plan)["alarm_day"] == np.mean(loop)


def test_vectorised_days_match_the_streak_rule_and_the_eval_scores_what_ships():
    rng = np.random.default_rng(4)
    risk = rng.gamma(4.0, 0.6, 300)  # often above 1.5x, one detector only: just the streak rule can alarm
    agree = np.ones(300, dtype=int)
    plan = np.stack([rng.choice(300, 24, replace=False) for _ in range(60)])
    loop = []
    for d in plan:
        dec = [
            CHOSEN.decide(risk[d[: i + 1]].tolist(), agree[d[: i + 1]].tolist())["decision"]
            for i in range(24)
        ]
        loop.append("alarm" in dec)
    assert 0 < np.mean(loop) < 1
    assert run_days(CHOSEN, risk, agree, plan)["alarm_day"] == np.mean(loop)
    assert f"rms/{CHOSEN.name()}" in {f"{f}/{p.name()}" for f, p in policies()}


def test_a_streak_alarm_has_a_real_severity_and_says_only_one_view_changed():
    hist = [{"risk": 3.0, "running": 1, "excluded": None, "after_gap": 0, "agree": 1} for _ in range(5)]
    h = health.assess("m", hist, now=NOW, baseline_rows=40)
    assert h.urgency == "inspect" and h.severity == "marked"
    assert h.confidence == "medium" and any("only one" in r for r in h.confidence_reasons)


def test_health_uses_the_cross_check_when_readings_carry_it():
    def rows(risks, agrees):
        return [{"risk": r, "running": 1, "excluded": None, "after_gap": 0, "agree": a}
                for r, a in zip(risks, agrees, strict=True)]  # fmt: skip

    a = {"policy": P}
    h = health.assess("m", rows([0.5, 2.5, 2.2, 2.8], [0, 1, 1, 1]), now=NOW, a=a)
    assert h.urgency == "measure_again" and h.severity == "none"
    assert any("Cross-check" in e for e in h.evidence)
    h2 = health.assess("m", rows([0.5, 2.5, 2.2, 2.8], [0, 3, 4, 3]), now=NOW, a=a)
    assert h2.urgency == "inspect" and h2.severity == "marked"
    assert health.assess("m", rows([0.3, 0.2, 0.4], [0, 0, 0]), now=NOW, a=a).urgency == "none"


def _light(n: int, seed: int) -> np.ndarray:
    """Light load: 5 dB quieter, the whole spectrum lower with it (healthy)."""
    x = normal_rows(n, seed=seed, shift=-0.25)
    x[:, 1:65] -= 0.5
    return x


def _two_states(n_full: int = 48, n_light: int = 16) -> np.ndarray:
    """Mostly full load, sometimes light load: both healthy. A steady machine: loudness varies little within a
    state."""
    x = np.vstack([normal_rows(n_full, seed=1), _light(n_light, seed=2)])
    rng = np.random.default_rng(5)
    x[:, 0] = np.where(np.arange(len(x)) < n_full, -2.0, -2.25) + rng.normal(0, 0.01, len(x))
    return x


def test_operating_states_are_learned_and_a_light_load_reading_is_not_different():
    x = _two_states()
    st = OperatingStates(["rms"]).fit(x)
    assert st.k == 2 and sorted(st.sizes) == [16, 48]
    light = _light(5, seed=9)
    light[:, 0] = -2.25
    assert np.all(st.score(light)["risk"] < 1.0)
    # a single normal learned on the same readings puts the (rarer) light load much closer to its alarm level
    from edge.detectors import MachineModel

    assert MachineModel(["rms"]).fit(x).risk(light).min() > st.score(light)["risk"].max() + 0.5
    # a real change still stands out against every state
    assert st.score(np.vstack([fault_row(3.0, s) for s in range(3)]))["risk"].min() >= 1.0
    assert sorted(d["share"] for d in st.describe()) == [0.25, 0.75]


def test_baseline_store_records_agreement_and_states(tmp_path):
    st = BaselineStore(tmp_path / "b.db", detectors=["rms"], assumptions={"learned_states": 1})
    st.register("m1", "pump", learning_days=1, now=0.0)
    x = _two_states()[np.random.default_rng(0).permutation(64)]  # loads alternate through the day
    for i, r in enumerate(x):
        st.observe("m1", r, OK, ts=i * 1400.0, source="simulated", reading_id=f"l{i}")
    assert st.machine("m1")["state"] == "monitoring"
    assert len(st.operating_states("m1")) == 2
    out = st.observe("m1", fault_row(3.0, 7), OK, ts=200_000.0, source="simulated", reading_id="f1")
    assert out["risk"] >= 1.0 and out["agree"] >= 2
    assert st.history("m1")[-1]["agree"] == out["agree"]


def test_an_alarm_that_rests_on_loudness_is_told_apart_from_one_that_does_not():
    quiet = ([0.2, 0.3], [0, 0])

    def mostly(risks, agrees):
        return CHOSEN.mostly_loudness([*quiet[0], *risks], [*quiet[1], *agrees])

    assert mostly([2.0, 2.4], [2, 2]) and mostly([2.0, 2.4, 3.0], [1, 3, 2])  # little more than louder
    assert not mostly([2.0, 2.4], [3, 3]) and not mostly([2.0, 2.4], [2, 4])  # the sound itself changed
    assert not mostly([2.0, 2.4], [None, 2])  # not every reading was cross-checked: the alarm goes out
    assert not mostly([0.5], [1])  # nothing is loud now


def test_loudness_only_change_alarms_after_a_streak_of_fresh_readings():
    # one detector only (agree=1): never confirmed by the cross-check, so the first readings ask to re-record
    risks, agrees = [0.2, 0.3, 2.0, 2.4], [0, 0, 1, 1]
    assert CHOSEN.decide(risks, agrees)["decision"] == "rerecord"
    risks, agrees = [*risks, 2.2, 3.0, 2.6], [*agrees, 1, 1, 1]  # 5 in a row at >= 1.5x
    d = CHOSEN.decide(risks, agrees)
    assert d["decision"] == "alarm" and d["single_view"]
    assert "load or speed" in d["reason"]
    # one reading below 1.5x in the streak resets it
    assert CHOSEN.decide([2.0, 2.4, 1.2, 3.0, 2.6], [1] * 5)["decision"] == "rerecord"
