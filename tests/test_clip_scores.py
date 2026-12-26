"""The scores worked out while the image is built (server/clip_scores.py): the same numbers a computer gets when it
scores the clip as it plays, and never a reason not to start. And one ranking per change (Live.ranking)."""

import json
import sqlite3

import numpy as np
import pytest
import soundfile as sf

from server import app as app_mod
from server import clip_scores, registry, sim

MACHINES = ("A-P1", "A-F1", "B-G1")


@pytest.fixture()
def clips(tmp_path, monkeypatch):
    """Three machines with two healthy clips and one faulty one each: 10 s of noise, the only sound tests have."""
    rng, pools = np.random.default_rng(5), {}
    for mid in MACHINES:
        files = []
        for k in range(3):
            f = tmp_path / f"{mid}-{k}.wav"
            sf.write(f, rng.normal(0, 0.02 * (k + 1), 160_000).astype("float32"), 16_000)
            files.append(f)
        pools[mid] = {0: files[:2], 1: files[2:]}
    monkeypatch.setattr(sim.Cluster, "pools", lambda self: pools)
    monkeypatch.setattr(clip_scores, "FILE", tmp_path / "scores.json.gz")
    return pools


def make(d, name, monkeypatch, small=True):
    monkeypatch.setenv("DHADKAN_LOW_MEM", "1" if small else "0")
    return app_mod.create_app(d / f"{name}.db", d / f"{name}-reg.db", stream=False).state.live


def rows(live):
    q = "SELECT tick, machine, clip, score, threshold, risk, embedding FROM readings ORDER BY tick, machine"
    return [tuple(r) for r in live.c.db.execute(q)]


def test_the_scores_made_at_build_time_are_the_ones_a_computer_gets(clips, tmp_path, monkeypatch):
    builder = make(tmp_path, "build", monkeypatch)
    assert clip_scores.build(builder.c, builder._view) == 9  # 3 machines x (2 healthy + 1 faulty)

    computer, small = (
        make(tmp_path, "computer", monkeypatch, small=False),
        make(tmp_path, "small", monkeypatch),
    )
    assert len(small.c._clip_scores) == len(small.c.clip_views) == 9
    monkeypatch.setattr(small.c, "hear", lambda *a: pytest.fail("a clip was scored again"))
    for live in (computer, small):
        live.set_mode("A-F1", "fault")
        live.step(2)
    assert rows(small) == rows(computer) and len(rows(small)) == 6
    for mid in MACHINES:
        a, b = computer.cache[mid], small.cache[mid]
        assert json.loads(json.dumps(a)) == b, "the screen shows the same picture"


def test_a_file_from_other_models_or_a_broken_one_is_left_alone(clips, tmp_path, monkeypatch, capsys):
    assert clip_scores.load() == ({}, {})  # no file: nothing to say
    clip_scores.FILE.write_bytes(b"not a gzip")
    assert clip_scores.load() == ({}, {})
    builder = make(tmp_path, "build", monkeypatch)
    clip_scores.build(builder.c, builder._view)
    monkeypatch.setattr(clip_scores, "made_with", lambda: "another model")
    assert clip_scores.load() == ({}, {}) and "other models" in capsys.readouterr().out
    live = make(tmp_path, "later", monkeypatch)
    live.step()  # scored as it plays
    assert len(rows(live)) == 3


def test_the_ranking_is_worked_out_once_per_change(clips, tmp_path, monkeypatch):
    live = make(tmp_path, "node", monkeypatch)
    live.step()
    asked = []
    real = app_mod.agent.Tools.get_risk_ranking
    monkeypatch.setattr(
        app_mod.agent.Tools, "get_risk_ranking", lambda self, *a: asked.append(1) or real(self, *a)
    )
    live._ranked = None
    first = live.ranking()
    first[0]["risk"] = 99  # a caller's copy is its own
    assert live.ranking()[0]["risk"] != 99 and len(asked) == 1
    live.step()
    live.ranking()
    now = len(asked)
    assert now > 1, "a new reading is a change"
    fp = {"machine_type": "fan", "fault": "clog", "owner_label": "x", "factory": "B", "machine": "A-F1"}
    other = registry.connect(tmp_path / "node-reg.db")  # another connection, as the phone's outbox has
    other.execute(
        "INSERT INTO fingerprints (machine_type, fault, owner_label, factory, machine, created, embedding)"
        " VALUES (:machine_type, :fault, :owner_label, :factory, :machine, 0, '[]')", fp,
    )  # fmt: skip
    other.commit()
    assert next(r for r in live.ranking() if r["machine_id"] == "A-F1")["known_fault"] == "clog"
    assert len(asked) == now + 1
    assert isinstance(other, sqlite3.Connection)
