"""The DCASE 2020 scorer (edge/dcase_official.py) and the ID-classifier's score maths (edge/idclf.py),
on made-up numbers. No audio, no PyTorch."""

import numpy as np

from edge import dcase_official as dco
from edge import idclf


def _two_machines():
    """Each machine alone separates normal from anomalous perfectly; one is much louder than the other."""
    y = np.array([0, 0, 1, 1] * 2)
    s = np.array([1.0, 2.0, 3.0, 4.0, 11.0, 12.0, 13.0, 14.0])
    units = ["fan/id_01"] * 4 + ["fan/id_03"] * 4
    return units, y, s


def test_per_id_mean_differs_from_pooled_auc():
    units, y, s = _two_machines()
    per = dco.score_units(units, y, s)
    assert per["fan/id_01"]["auc"] == 1.0 and per["fan/id_03"]["auc"] == 1.0
    summ = dco.summarise(per)
    assert summ["eval"]["fan"]["auc"] == 1.0 and summ["eval"]["fan"]["n_ids"] == 2
    from edge import scoring

    assert scoring.auc(y, s) < 1.0  # pooled: the quiet machine's anomalies rank under the loud one's normals


def test_groups_and_mean_over_four_types_only_when_complete():
    assert dco.group_of("pump/id_04") == "dev" and dco.group_of("pump/id_05") == "eval"
    units = {f"{t}/id_01": {"auc": 0.9, "pauc": 0.8} for t in dco.TYPES}
    summ = dco.summarise(units)
    assert summ["eval"]["mean_4_types"] == {"auc": 0.9, "pauc": 0.8}
    del units["valve/id_01"]
    assert "mean_4_types" not in dco.summarise(units)["eval"]


def test_versus_counts_types_at_or_above_baseline():
    summ = {"eval": {t: {"auc": 0.0, "pauc": 0.0} for t in dco.TYPES}}
    summ["eval"]["valve"] = {"auc": 0.6, "pauc": 0.52}
    v = dco.versus(summ)
    assert v["baseline"]["types_at_or_above_auc"] == 1
    assert v["baseline"]["valve"]["auc"] == round(60 - 57.37, 2)


def test_alarm_level_comes_from_held_out_normals():
    y = np.array([0] * 10 + [1] * 10)
    s = np.r_[np.linspace(0, 1, 10), np.linspace(0.5, 2, 10)]
    r = dco.per_unit(y, s, normal_ref=np.linspace(0, 1, 100))
    assert 0 <= r["false_alarm_rate"] <= 0.1 and r["recall"] >= 0.6


def test_published_numbers_are_the_checked_ones():
    assert dco.PUBLISHED["baseline"]["eval"]["fan"] == (82.80, 65.80)
    assert dco.PUBLISHED["giri"]["eval"]["valve"] == (96.13, 90.89)


def test_score_variants_rise_when_true_id_probability_falls():
    n_warps, n_ids = 3, 4
    lp = np.full((2, 5, n_ids * n_warps), np.log(1 / (n_ids * n_warps)))
    lp[0, :, :] = np.log(0.01 / (n_ids * n_warps - 1))
    lp[0, :, 1 * n_warps] = np.log(0.99)  # clip 0: confident in its own ID (1)
    sc = idclf.score_variants(lp, np.array([1, 1]), n_warps)
    for v in sc.values():
        assert v[0] < v[1]


def test_warp_identity_and_zstd():
    x = np.random.default_rng(0).normal(size=(4, 64, idclf.N_MELS)).astype(np.float32)
    assert np.allclose(idclf.apply_warp(x, np.zeros(4, int), idclf.WARPS), x)
    i0, _i1, w = idclf.warp_index(1.0)
    assert (i0 == np.arange(idclf.N_MELS)).all() and np.allclose(w, 0)
    s = np.array([1.0, 2.0, 3.0, 10.0, 20.0, 30.0])
    units = np.array(["a"] * 3 + ["b"] * 3)
    z = idclf.zstd(s, units, np.ones(6, bool))
    assert np.allclose(z[:3], z[3:])
