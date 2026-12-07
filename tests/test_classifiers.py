"""The supervised classifiers (edge/classify.py, edge/faultmodels.py) on made-up data: the protocol keeps
machines apart, the ensemble is calibrated, and the measures are what they say. No real data needed."""

import numpy as np
import pytest

from edge import classify, faultmodels, faulttype


def _tab(seed: int = 0) -> dict:
    """16 development + 12 unseen machines; faulty clips shift a few features (on each machine's own scale)."""
    rng = np.random.default_rng(seed)
    X, y, unit, mtype, unseen, risk = [], [], [], [], [], []
    for t in classify.DCASE:
        for i in range(7):
            n = 60
            lab = rng.random(n) < 0.5
            x = rng.normal(0, 1, (n, 20))
            x[lab, :3] += 2.0
            X.append(x)
            y += lab.astype(int).tolist()
            unit += [f"{t}/id_{i:02d}"] * n
            mtype += [t] * n
            unseen += [i % 2 == 1] * n
            risk.append(x[:, 0] * 0.8 + rng.normal(0, 1, n))
    return {"X": np.vstack(X), "y": np.array(y), "unit": np.array(unit), "mtype": np.array(mtype),
            "unseen": np.array(unseen), "risk": np.concatenate(risk)}  # fmt: skip


def test_folds_never_mix_machines_and_ensemble_beats_chance():
    tab = _tab()
    members = classify.members_oof(tab, None, None)
    assert set(members) == {"gbm", "detector"}
    dev = ~tab["unseen"]
    assert len(members["gbm"]["oof"]) == dev.sum() and len(members["gbm"]["test"]) == tab["unseen"].sum()
    ens = classify.stack(members, tab["y"][dev])
    res = classify.report(tab, members, ens)
    o = res["ensemble"]["overall"]
    assert o["auc"] > 0.85 and 0 <= o["ece"] < 0.15
    c = o["confusion"]
    assert sum(c.values()) == tab["unseen"].sum()
    assert len(res["ensemble"]["per_machine_auc"]) == 12  # unseen machines only
    assert all(u.split("_")[-1] in ("01", "03", "05") for u in res["ensemble"]["per_machine_auc"])


def test_group_folds_hold_whole_machines():
    from sklearn.model_selection import GroupKFold

    tab = _tab()
    dev = ~tab["unseen"]
    for tr, te in GroupKFold(classify.N_FOLDS).split(np.zeros(dev.sum()), tab["y"][dev], tab["unit"][dev]):
        assert not set(tab["unit"][dev][tr]) & set(tab["unit"][dev][te])


def test_measure_and_ece():
    y = np.array([0, 0, 1, 1])
    m = classify.measure(
        y, np.array([0.1, 0.6, 0.4, 0.9]), np.array([0, 1, 0, 1]), np.array([0.1, 0.6, 0.4, 0.9])
    )
    assert m["confusion"] == {
        "normal_as_normal": 1,
        "normal_as_faulty": 1,
        "faulty_as_normal": 1,
        "faulty_as_faulty": 1,
    }
    assert m["precision"] == 0.5 and m["recall"] == 0.5 and m["false_alarm_rate"] == 0.5
    assert classify.ece(np.array([0, 1]), np.array([0.0, 1.0])) == 0.0
    assert classify.ece(np.array([0, 0]), np.array([1.0, 1.0])) == pytest.approx(1.0)


def test_zrows_uses_the_machines_own_normal():
    normal = np.array([[10.0, 0], [12, 0], [11, 0], [9, 0], [13, 0]])
    z = classify.zrows(np.array([[11.0, 0]]), normal)
    assert z[0, 0] == pytest.approx(0.0)


def _bearing_signal(kind: str, rpm: float, seed: int, seconds: float = 4.0) -> np.ndarray:
    """Noise + impacts at the fault's defect frequency, ringing a 3 kHz resonance (made up, for the test)."""
    rng = np.random.default_rng(seed)
    fs = faulttype.FS
    n = int(seconds * fs)
    x = rng.normal(0, 0.3, n)
    if kind != "normal":
        order = {"outer_race": faulttype.CWRU_6205.bpfo, "inner_race": faulttype.CWRU_6205.bpfi,
                 "ball": faulttype.CWRU_6205.ball}[kind]  # fmt: skip
        period = int(fs / (order * rpm / 60))
        ring = np.exp(-np.arange(120) / 20) * np.sin(2 * np.pi * 3000 * np.arange(120) / fs)
        for s in range(rng.integers(0, period), n - 120, period):
            x[s : s + 120] += 2.5 * ring
    return x


def test_fault_models_on_synthetic_bearings(monkeypatch):
    rows = []
    k = 0
    for load, rpm in enumerate((1797, 1772, 1750, 1730)):
        for kind in faulttype.CLASSES:
            sizes = [None] if kind == "normal" else [0.007, 0.014, 0.021]
            for size in sizes:
                rows.append(
                    {
                        "label": kind,
                        "load": load,
                        "size": size,
                        "file": f"f{k}",
                        "x": _bearing_signal(kind, rpm, k),
                        "rpm": rpm,
                    }
                )
                k += 1
    monkeypatch.setattr(faulttype, "load_cwru", lambda: rows)
    T = faultmodels.cwru_table()
    assert (
        T["order"].shape[1] == 11
        and T["shape"].shape[1] == 7
        and T["spectrum"].shape[1] == faultmodels.N_SPEC
    )
    assert T["env"].shape[1] == faultmodels.ORDER_BINS
    lolo = {f"l{h}": (np.flatnonzero(T["load"] != h), np.flatnonzero(T["load"] == h)) for h in range(4)}
    res = faultmodels.run_folds(T, lolo, cnn=False)
    for m in ("rf_order", "gbm_transfer", "gbm_all", "ensemble"):
        r = res["pooled"][m]
        assert r["accuracy"] > 0.8, (m, r["accuracy"])
        assert np.array(r["confusion"]).sum() == r["n"] == len(T["y"])


def test_runtime_judge(tmp_path, monkeypatch):
    import joblib

    tab = _tab()
    members = classify.members_oof(tab, None, None)
    rt = classify.stack(members, tab["y"][~tab["unseen"]], only=classify.RUNTIME_MEMBERS)
    monkeypatch.setattr(classify, "OUT", tmp_path)
    classify._runtime.cache_clear()
    joblib.dump({"gbm": members["gbm"]["model"], "stacker": rt["model"], "names": rt["names"],
                 "types": classify.DCASE, "record": "docs/runs/classify_x.json"}, tmp_path / "runtime.joblib")  # fmt: skip
    normal = np.random.default_rng(3).normal(0, 1, (40, 20))
    bad = np.zeros(20)
    bad[:3] = 3.0
    hot = classify.judge("pump", bad, normal, risk=2.5)
    calm = classify.judge("pump", np.zeros(20), normal, risk=0.2)
    assert hot["says"] == "faulty" and calm["says"] == "healthy" and hot["p_faulty"] > calm["p_faulty"]
    assert classify.judge("gearbox", bad, normal, risk=2.5) is None  # not a type it was trained on
    assert classify.judge("pump", bad, normal[:5], risk=2.5) is None  # normal not learned yet
    classify._runtime.cache_clear()


def test_server_does_not_import_tensorflow_through_the_classifier():
    import subprocess
    import sys

    code = "import sys, edge.classify; print('tensorflow' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
