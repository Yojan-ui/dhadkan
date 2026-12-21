"""Shed noise: the burst gate, the shed-wide check, the start check and the shed-noise test tool."""

from datetime import datetime

import numpy as np

from edge import adapt, features, noise_mix, summary
from server import health

SR = features.SR


def steady(seconds: float = 5.0, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    return (0.02 * rng.standard_normal(len(t)) + 0.03 * np.sin(2 * np.pi * 180 * t)).astype(np.float32)


def test_a_loud_second_long_burst_is_found_and_left_out():
    a = steady()
    assert not summary.burst_mask(features.log_mel(a)).any()  # steady machine: nothing gated
    b = a.copy()
    rng = np.random.default_rng(1)
    b[SR : 2 * SR] += 0.3 * rng.standard_normal(SR).astype(np.float32)  # a neighbour's machine starting
    share = summary.burst_mask(features.log_mel(b)).mean()
    assert 0.15 < share < 0.35
    clean, raw, gated = summary.summarise(a), summary.summarise(b), summary.summarise(b, gate=True)
    i = summary.S.log_rms
    assert abs(20 * (gated[i][0] - clean[i][0])) < 1.0  # gated loudness stays the machine's
    assert 20 * (raw[i][0] - clean[i][0]) > 6.0  # ungated, the burst would look like a much louder machine


def test_the_machines_own_short_knocks_are_not_gated():
    a = steady()
    for k in range(0, len(a) - 80, SR // 7):  # a bearing knock: 5 ms, 7 times a second
        a[k : k + 80] += 0.4
    assert summary.burst_mask(features.log_mel(a)).mean() < 0.02


def test_a_horn_is_found_by_its_bands():
    a = steady()
    t = np.arange(SR) / SR
    a[2 * SR : 3 * SR] += 0.05 * np.sin(2 * np.pi * 900 * t) + 0.03 * np.sin(2 * np.pi * 1800 * t)
    m = summary.burst_mask(features.log_mel(a))
    assert m.any() and m.mean() < 0.35


def test_a_reading_that_is_mostly_burst_is_unusable_only_when_gated():
    a = steady()
    a[2 * SR :] += 0.15 * np.random.default_rng(2).standard_normal(len(a) - 2 * SR).astype(
        np.float32
    )  # 3 s of 5
    assert "noise_burst" in summary.quality(a, gate=True)["reasons"]
    assert summary.quality(a)["ok"]
    assert summary.quality(a)["burst_share"] > 0.5


def test_intermittent_machines_are_never_gated():
    assert not summary.gate_for("valve") and not summary.gate_for("slider")
    assert summary.gate_for("pump") and summary.gate_for("fan") and summary.gate_for(None)


def test_shed_wide_change_needs_most_other_machines_louder_too():
    assert adapt.shed_wide(4.0, [3.5, 5.0, 4.2])
    assert not adapt.shed_wide(4.0, [0.2, 5.0, -0.5])  # only one neighbour louder: maybe this machine
    assert not adapt.shed_wide(1.0, [4.0, 4.0, 4.0])  # this machine did not change
    assert not adapt.shed_wide(4.0, [4.0])  # too few other machines to say


def test_shed_wide_lowers_confidence_and_asks_for_another_reading():
    rows = [{"risk": r, "running": 1, "excluded": None, "after_gap": 0} for r in (0.5, 2.2, 2.4, 2.5)]
    h = health.assess("m", rows, now=datetime(2026, 12, 21, 10, 0), shed_wide=True)
    assert h.confidence == "low" and h.urgency == "measure_again"
    assert any("shed" in r for r in h.confidence_reasons)


def test_start_check_flags_a_machine_unlike_every_peer():
    rng = np.random.default_rng(3)
    base = rng.normal(-6, 1, 64)
    peers = {f"p{i}": base + rng.normal(0, 0.03, 64) for i in range(3)}
    near = adapt.start_check(base + rng.normal(0, 0.03, 64), peers)
    worn = base.copy()
    worn[40:56] += 0.6  # a worn machine: a band of extra sound (+6 dB) from the start
    far = adapt.start_check(worn, peers)
    assert near is not None and not near["far"]
    assert far is not None and far["far"]
    assert adapt.start_check(base, {"p0": base}) is None  # one peer is not enough


def test_noise_tool_finds_the_demo_clips_and_mixes_at_a_fixed_level():
    us = noise_mix.units()
    assert {"fan/id_00", "pump/id_02", "gearbox/section_01"} <= set(us)
    assert all(v["normal"] and v["anomaly"] for v in us.values())
    rng = np.random.default_rng(0)
    z = noise_mix.shed_noise(SR, rng)
    assert abs(float(np.mean(z.astype(np.float64) ** 2)) - 1.0) < 1e-3
    quiet, loud = 0.01 * steady(1.0), 0.1 * steady(1.0)
    ref = 1e-4
    # the shed's level is fixed: a quieter machine reading does not get quieter noise
    assert np.allclose(noise_mix.mix(quiet, z, 0.0, ref) - quiet, noise_mix.mix(loud, z, 0.0, ref) - loud)
    for kind in noise_mix.BURST_KINDS:
        b = noise_mix.burst(kind, 5 * SR, rng)
        assert b.shape == (5 * SR,) and np.count_nonzero(b) < 2.1 * SR


def test_noise_chart_is_written_and_says_the_noise_is_synthetic(tmp_path):
    def m(fa: float) -> dict[str, float]:
        return {"false_alarm": fa, "caught": 0.3, "auc": 0.7}

    s = {"steady": {f"{v:+g}": m(0.0) for v in noise_mix.STEADY_SNR},
         "bursts": {g: {f"{v:+g}": m(0.1) for v in noise_mix.BURST_DB} for g in ("gate_off", "gate_on")}}  # fmt: skip
    out = noise_mix.chart(s, "SYNTHETIC (test)", tmp_path / "c.svg")
    text = out.read_text(encoding="utf-8")
    assert text.startswith("<svg") and "SYNTHETIC" in text and "burst filter ON" in text
