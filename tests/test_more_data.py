"""The larger real datasets (6 Dec 2026): ground-truth parsing, unseen machine IDs, the training cap, and the
run-to-failure early-warning evaluation. No downloads: the files are made here."""

from pathlib import Path

import numpy as np
import soundfile as sf

from data import real
from edge import bearings
from edge import data as edata


def test_parse_truth_blocks():
    text = "fan\nid_01_00000000.wav,normal_id_01_00000012.wav,0\nid_01_00000001.wav,anomaly_id_01_00000003.wav,1\n"
    text += "pump\nid_03_00000000.wav,anomaly_id_03_00000000.wav,1\n"
    t = real.parse_truth(text)
    assert t == {"fan": {"id_01_00000000.wav": 0, "id_01_00000001.wav": 1}, "pump": {"id_03_00000000.wav": 1}}


def test_unseen_ids_are_the_odd_dcase_ids():
    assert edata.is_unseen("fan/id_01") and edata.is_unseen("valve/id_05")
    assert not edata.is_unseen("fan/id_00") and not edata.is_unseen("pump/id_06")
    assert not edata.is_unseen("gearbox/section_01")


def _wav(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    sf.write(p, np.zeros(1600, dtype=np.int16), 16_000, subtype="PCM_16")


def test_train_cap_and_unseen_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(edata, "RAW", tmp_path)
    for folder, i in (("dcase2020", "00"), ("dcase2020_eval", "01")):
        for k in range(30):
            _wav(tmp_path / folder / "fan" / "train" / f"normal_id_{i}_{k:08d}.wav")
        _wav(tmp_path / folder / "fan" / "test" / f"anomaly_id_{i}_00000000.wav")
        _wav(tmp_path / folder / "fan" / "test" / f"normal_id_{i}_00000001.wav")

    monkeypatch.delenv("DHADKAN_TRAIN_PER_ID", raising=False)
    full = edata.clips_for("fan")
    assert sum(c.split == "train" for c in full) == 20 and sum(c.split == "val" for c in full) == 10
    assert {c.unit for c in full} == {"fan/id_00"}

    monkeypatch.setenv("DHADKAN_TRAIN_PER_ID", "15")
    capped = edata.clips_for("fan")
    assert sum(c.split == "train" for c in capped) == 5
    # the cap keeps the FIRST clips (sorted), as the 100-per-ID download did
    assert max(c.path.name for c in capped if c.split != "test") == "normal_id_00_00000014.wav"

    new = edata.unseen("fan")
    assert {c.unit for c in new} == {"fan/id_01"} and all(edata.is_unseen(c.unit) for c in new)
    assert [c.label for c in new if c.split == "test"] == [1, 0]
    assert edata.unseen("gearbox") == []


def test_femto_csv_both_delimiters(tmp_path):
    rows = [[9, 39, 39, 65664 + k, 0.1 * k, -0.2] for k in range(5)]
    comma = tmp_path / "acc_00001.csv"
    comma.write_text("\n".join(",".join(map(str, r)) for r in rows), encoding="utf-8")
    semi = tmp_path / "acc_00002.csv"
    semi.write_text("\n".join(";".join(map(str, r)) for r in rows), encoding="utf-8")
    for f in (comma, semi):
        secs, x = real._femto_csv(f)
        assert abs(secs - (9 * 3600 + 39 * 60 + 39 + 0.065664)) < 1e-6
        assert np.allclose(x, [0, 0.1, 0.2, 0.3, 0.4])


def test_extract_volumes_writes_into_work_and_refuses_escapes(tmp_path):
    import zipfile

    import pytest

    ok = tmp_path / "ok.zip"
    with zipfile.ZipFile(ok, "w") as z:
        z.writestr(
            "35Hz12kN/Bearing1_1/1.csv", "Horizontal_vibration_signals,Vertical_vibration_signals\n0.1,0.2\n"
        )
    work = tmp_path / "work"
    assert real._extract_volumes([ok], work) == 1
    assert (work / "35Hz12kN" / "Bearing1_1" / "1.csv").exists()
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../escape.csv", "x")
    with pytest.raises(RuntimeError):
        real._extract_volumes([bad], tmp_path / "work2")
    assert not (tmp_path / "escape.csv").exists()


def _wearing_bearing(n: int = 400, fs: float = 25_600, pts: int = 2560, seed: int = 0) -> np.ndarray:
    """Healthy noise, then a growing tone from 70% of the life (a stand-in for wear, for the test only)."""
    rng = np.random.default_rng(seed)
    t = np.arange(pts) / fs
    x = rng.normal(0, 1, (n, pts))
    for i in range(int(0.7 * n), n):
        x[i] += (i - 0.7 * n) / (0.3 * n) * 8 * np.sin(2 * np.pi * 3_000 * t)
    return x.astype(np.float32)


def test_health_and_alarm_on_a_wearing_bearing():
    x = _wearing_bearing()
    r = bearings.health(x, 25_600)
    assert np.percentile(r[:40], 95) <= 1.0 + 1e-5  # v2: 1.0, or less when the healthy start is very quiet
    assert abs(np.percentile(bearings.health(x, 25_600, "v1")[:40], 95) - 1.0) < 1e-5
    t_h = np.arange(len(r)) * 10 / 3600
    j = bearings.judge(t_h, r, 2.0, 6)
    assert j["warned"] and j["first_alarm_h"] >= 0.69 * j["life_h"]
    assert 0 < j["lead_share"] <= 0.31 and j["early_alarm_share"] <= 0.05


def test_noise_only_bearing_rarely_warns_with_a_held_rule():
    r = bearings.health(np.random.default_rng(1).normal(0, 1, (400, 2560)).astype(np.float32), 25_600)
    assert bearings.first_alarm(r, 3.0, 12) is None


def test_v2_score_ignores_a_small_change_after_a_too_quiet_start():
    """v1 divides by the healthy start's spread; a band that sat still for 12 snapshots makes a +5% energy
    change look like damage. v2's spread floor does not; real wear (x4 energy) still scores high in both."""
    rng = np.random.default_rng(3)
    e = np.full((120, 32), 2.0) + rng.normal(0, 0.002, (120, 32))  # log10 band energies, almost constant
    e[60:90] += np.log10(1.05)  # harmless: +5% energy
    e[90:] += np.log10(4.0)  # wear: x4 energy
    v1, v2 = bearings.score_bands(e, "v1"), bearings.score_bands(e, "v2")
    assert np.median(v1[60:90]) > 50  # v1: a false alarm at any level the rule grid offers
    assert np.median(v2[60:90]) < 3
    assert np.median(v2[90:]) > 20 and np.median(v1[90:]) > 20


def test_same_shaft_blames_the_loudest_bearing_only():
    n = 300
    quiet = np.ones(n)
    loud = np.ones(n)
    loud[200:] = np.linspace(2, 60, n - 200)  # the failing bearing
    neighbour = quiet.copy()
    neighbour[200:] = 0.3 * loud[200:]  # shaken by it through the shaft
    assert bearings.first_alarm(neighbour, 8.0, 3) is not None  # alone, it would alarm
    assert bearings.first_alarm(neighbour, 8.0, 3, mates=[loud]) is None
    assert bearings.first_alarm(loud, 8.0, 3, mates=[neighbour]) == bearings.first_alarm(loud, 8.0, 3)
    twin = loud * 0.8  # two bearings failing together both keep their alarm
    assert bearings.first_alarm(twin, 8.0, 3, mates=[loud]) is not None


def test_rms_onset():
    v = np.ones(200)
    v[150:] = 2.0
    assert 150 <= bearings.rms_onset(v) <= 160
    assert bearings.rms_onset(np.ones(200)) == 200


def test_evaluate_chooses_on_calibration_and_reports_held_out(tmp_path, monkeypatch):
    monkeypatch.setattr(bearings, "RAW", tmp_path)
    d = tmp_path / "femto"
    d.mkdir()
    meta = {"bearings": {}}
    for k, s in enumerate(("learning", "learning", "test", "test")):
        name = f"Bearing1_{k + 1}"
        np.save(d / f"{name}.npy", _wearing_bearing(seed=k).astype(np.float16))
        np.save(d / f"{name}_t.npy", np.arange(400) * 10.0)
        meta["bearings"][name] = {"set": s}
    (d / "meta.json").write_text(__import__("json").dumps(meta), encoding="utf-8")
    rec = bearings.evaluate()
    assert rec["summary"]["calibration"]["after"]["bearings"] == 2
    assert rec["summary"]["held_out"]["after"]["bearings"] == 2
    assert rec["summary"]["held_out"]["after"]["warned"] == 2
    assert {"before", "pr51", "after"} <= set(rec["summary"]["held_out"])
    assert rec["chosen_rule"]["recipe"] == "v2" and rec["pr51_rule"]["recipe"] == "v1"
    assert (
        rec["grid_on_calibration"][rec["chosen_rule"]["key"]]["mean_early_alarm_share"] <= bearings.EARLY_MAX
    )


def test_femto_times_midnight_and_out_of_order_stamps():
    day = 86_400
    # 23:59:50 -> 00:00:10 is a real midnight crossing
    assert list(real._femto_times([day - 10, day - 0, 10, 20])) == [0, 10, 20, 30]
    # two stamps from the morning inside an afternoon run (FEMTO Bearing1_1): not a new day
    afternoon = 15.5 * 3600
    secs = [afternoon, afternoon + 10, 9.6 * 3600, 9.6 * 3600, afternoon + 40, afternoon + 50]
    assert list(real._femto_times(secs)) == [0, 10, 20, 30, 40, 50]


def test_xjtu_drops_a_torn_file_and_keeps_minutes(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(real, "RAW", tmp_path)
    monkeypatch.setattr(real, "LOG", tmp_path / "log.txt")
    d = tmp_path / "xjtu" / "work" / "40Hz10kN" / "Bearing3_4"
    d.mkdir(parents=True)
    head = "Horizontal_vibration_signals,Vertical_vibration_signals\n"
    for k in range(1, 6):
        body = head + "".join(f"{k}.0,0\n" for _ in range(8))
        if k == 3:  # torn at a volume boundary: cut short, then NUL-padded to full size
            body = body[: len(head) + 9] + "\x00" * 30
        (d / f"{k}.csv").write_text(body, encoding="utf-8")
    real.xjtu()
    x = np.load(tmp_path / "xjtu" / "Bearing3_4.npy")
    t = np.load(tmp_path / "xjtu" / "Bearing3_4_t.npy")
    assert x.shape == (4, 8) and list(x[:, 0]) == [1, 2, 4, 5]
    assert list(t) == [0, 60, 180, 240]
    meta = json.loads((tmp_path / "xjtu" / "meta.json").read_text(encoding="utf-8"))
    assert meta["bearings"]["Bearing3_4"]["dropped_torn_files"] == ["3.csv"]


def test_latest_eval_takes_the_newest_record_of_each_type(tmp_path):
    import json

    from edge.config import latest_eval

    def rec(name, run_id, types):
        body = {"run_id": run_id, "code_sha256": "x" * 12, "types": {t: {"tag": run_id} for t in types}}
        (tmp_path / name).write_text(json.dumps(body), encoding="utf-8")

    rec("eval_20261116T080746Z.json", "old", ["pump", "fan", "valve", "slider", "gearbox"])
    rec("eval_20261207T093901Z.json", "a", ["pump", "gearbox"])
    rec("eval_20261207T101916Z.json", "b", ["valve"])
    ev, used = latest_eval(tmp_path)
    assert ev["run_id"] == "b" and list(ev["types"]) == ["pump", "fan", "valve", "slider", "gearbox"]
    assert {t: r["tag"] for t, r in ev["types"].items()} == {
        "pump": "a", "fan": "old", "valve": "b", "slider": "old", "gearbox": "a"}  # fmt: skip
    assert [p.name for p in used] == ["eval_20261207T101916Z.json", "eval_20261207T093901Z.json",
                                      "eval_20261116T080746Z.json"]  # fmt: skip
    assert latest_eval(tmp_path / "none") == (None, [])
