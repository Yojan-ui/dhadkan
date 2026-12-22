"""Which machine made the sound (edge/attribute.py): the rule on hand-made shed readings."""

from datetime import datetime

import numpy as np
import pytest

from edge import attribute as A
from server import health

BANDS = 64
IDS = ["loom1", "loom2", "loom3", "loom4"]


def normal() -> dict[str, np.ndarray]:
    """Every sensor: -3 (log10 power) in every band, natural spread 1% of the band's power."""
    return {m: np.vstack([np.full(BANDS, -3.0), np.full(BANDS, 0.01e-3)]) for m in IDS}


def now_with(extra: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """extra: {machine: added power per band, in units of the band's normal power}."""
    return {m: np.log10(1e-3 * (1 + extra.get(m, np.zeros(BANDS)))) for m in IDS}


def bump(db: float, bands: slice = slice(10, 20)) -> np.ndarray:
    x = np.zeros(BANDS)
    x[bands] = 10 ** (db / 10) - 1
    return x


def test_own_sound_keeps_the_alarm():
    res = A.attribute(now_with({"loom2": bump(6)}), normal(), ["loom2"])
    assert res["loom2"]["verdict"] == "own"
    assert A.blamed(res) == {"loom2"}


def test_neighbours_sound_moves_the_alarm():
    src = bump(12)  # loom3's fault, strong at its own sensor
    heard = src * 10 ** (-15 / 10)  # the same sound at loom2's sensor, 15 dB weaker
    res = A.attribute(now_with({"loom3": src, "loom2": heard}), normal(), ["loom2"])
    assert res["loom2"]["verdict"] == "from"
    assert res["loom2"]["from"] == "loom3"
    assert A.blamed(res) == {"loom3"}  # loom3's own sensor says the sound starts there
    assert "loom3" in res["loom2"]["why"]


def test_shed_wide_change_names_no_machine():
    ev = bump(5, slice(0, 30))
    res = A.attribute(now_with(dict.fromkeys(IDS, ev)), normal(), IDS)
    assert {r["verdict"] for r in res.values()} == {"shed"}
    assert A.blamed(res) == set()


def test_source_between_two_sensors_is_unsure():
    ev = bump(6)
    res = A.attribute(now_with({"loom1": ev, "loom2": ev}), normal(), ["loom1", "loom2"])
    assert res["loom1"]["verdict"] == "unsure"
    assert A.blamed(res) == set()
    # flagged alone, nobody else can be blamed by mistake: it keeps its alarm
    alone = A.attribute(now_with({"loom1": ev, "loom2": ev}), normal(), ["loom1"])
    assert alone["loom1"]["verdict"] == "unsure" and A.blamed(alone) == {"loom1"}


def test_everyday_wobble_at_a_neighbour_is_not_a_copy():
    n = normal()
    n["loom3"][
        1
    ] = 1e-2  # loom3 wobbles by 10x its power in every band while learning (a very uneven machine)
    res = A.attribute(now_with({"loom2": bump(6), "loom3": bump(12)}), n, ["loom2"])
    assert res["loom2"]["verdict"] == "own"


def test_one_sensor_alone_keeps_todays_behaviour():
    res = A.attribute(
        {"loom1": now_with({"loom1": bump(6)})["loom1"]}, {"loom1": normal()["loom1"]}, ["loom1"]
    )
    assert res["loom1"]["verdict"] == "own"


def test_isolation_from_a_machine_switching_on():
    # loom3 switches on: +10 dB at its own sensor; loom2's sensor rises by the power of that sound 15 dB down
    added = 10 ** (10 / 10) - 1
    step2 = 10 * np.log10(1 + added * 10 ** (-15 / 10))
    iso = A.isolation({"loom3": 10.0, "loom2": float(step2), "loom1": 0.0}, "loom3")
    assert iso["loom2"] == pytest.approx(15.0, abs=0.1)
    assert iso["loom1"] > 40
    with pytest.raises(ValueError):
        A.isolation({"loom3": 1.0, "loom2": 0.5}, "loom3")


def test_simulated_shed_gains():
    g = A.gains(A.positions(7, "grid", np.random.default_rng(0)), 15.0)
    assert np.allclose(np.diag(g), 1.0)
    assert 10 * np.log10(g[0, 1]) == pytest.approx(-15.0)
    assert 10 * np.log10(g.min()) >= -(15.0 + A.REVERB_EXTRA_DB) - 1e-9


def test_health_measures_again_when_the_sound_is_a_neighbours():
    hist = [{"id": i, "ts": float(i), "risk": 2.0, "running": 1, "excluded": None, "agree": None, "after_gap": 0}
            for i in range(5)]  # fmt: skip
    src = {"verdict": "from", "from": "loom3", "why": "it is loom3's sound reaching this one"}
    h = health.assess("loom2", hist, now=datetime(2026, 12, 21), source=src, baseline_rows=40).as_dict()
    assert h["confidence"] == "low"
    assert h["urgency"] in ("measure_again", "none")
    assert any("loom3" in r for r in h["confidence_reasons"]) or any("loom3" in e for e in h["evidence"])
    own = health.assess("loom2", hist, now=datetime(2026, 12, 21), baseline_rows=40,
                        source={"verdict": "own", "from": "loom2", "why": "x"}).as_dict()  # fmt: skip
    assert own["urgency"] != "measure_again" or own["confidence"] != "low"
