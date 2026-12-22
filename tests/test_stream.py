"""The live picture keeps moving, on the recordings the website has (data/demo_clips): a stuck phone, one bad beat
or a reading being scored must not stop it for everyone, and one demo ends before another starts."""

import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from edge import data
from edge.config import MODELS, ROOT
from server import app as app_mod
from server import imsdemo
from tests.conftest import needs_ims

pytestmark = pytest.mark.skipif(
    not (MODELS / "fan" / "model.tflite").exists(), reason="needs trained models (python -m edge.train)"
)


class Viewer:
    """A browser on the stream. `stuck`: its phone went to sleep, so it takes nothing."""

    def __init__(self, stuck: bool = False) -> None:
        self.stuck, self.got, self.closed = stuck, [], None

    async def send_text(self, text: str) -> None:
        if self.stuck:
            await asyncio.sleep(3600)
        self.got.append((time.monotonic(), json.loads(text)))

    async def close(self, code: int) -> None:
        self.closed = code


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "RAW", ROOT / "data" / "demo_clips")
    return app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)


@pytest.fixture()
def live(app):
    return app.state.live


def test_a_stuck_phone_holds_nobody_up_and_is_let_go(live, monkeypatch):
    monkeypatch.setattr(app_mod, "SEND_TIMEOUT_S", 0.2)
    hub = app_mod.Hub(live)
    awake, asleep = Viewer(), [Viewer(stuck=True) for _ in range(5)]
    hub.clients.update(asleep, {awake})

    async def two_messages() -> float:
        t0 = time.monotonic()
        await hub.send_all({"type": "frame"})
        await hub.send_all({"type": "frame"})
        took = time.monotonic() - t0
        await asyncio.sleep(0)  # the closing runs beside the stream
        return took

    took = asyncio.run(two_messages())
    assert len(awake.got) == 2 and awake.closed is None
    assert took < 0.8  # one wait for all five together, and none for the second message
    assert hub.clients == {awake}
    assert [v.closed for v in asleep] == [1013] * 5  # "try again later": the page connects again


def test_one_bad_beat_does_not_end_the_stream(live, monkeypatch, capsys):
    monkeypatch.setattr(app_mod, "FRAME_S", 0.01)
    hub, viewer = app_mod.Hub(live), Viewer()
    hub.clients.add(viewer)
    live.cache["A-F1"] = {}  # frames flow while something is in the cache
    beats = iter([RuntimeError("one bad reading")])

    def frame():
        for e in beats:
            raise e
        return {"type": "frame"}

    monkeypatch.setattr(live, "frame", frame)

    async def some_beats() -> None:
        t = asyncio.create_task(hub.loop())
        for _ in range(300):
            await asyncio.sleep(0.01)
            if any(m["type"] == "frame" for _, m in viewer.got):
                break
        t.cancel()

    asyncio.run(some_beats())
    assert any(m["type"] == "frame" for _, m in viewer.got)
    assert "stream: RuntimeError: one bad reading" in capsys.readouterr().out


def test_pages_open_while_a_reading_is_scored(app, live, monkeypatch):
    """Scoring takes many seconds on the small server. History and the command centre used to wait for it."""
    client = TestClient(app)
    live.step()
    scoring, go = threading.Event(), threading.Event()
    play = live.c.play

    def slow(plan):
        scoring.set()
        go.wait(20)
        return play(plan)

    monkeypatch.setattr(live.c, "play", slow)
    t = threading.Thread(target=live.step)
    t.start()
    try:
        assert scoring.wait(10)
        for path in ("/api/state", "/api/history/A-F1", "/api/cc/state"):
            t0 = time.monotonic()
            assert client.get(path).status_code == 200
            assert time.monotonic() - t0 < 5, path
        assert live.c.tick_no() == 0  # the reading was still being scored all along
    finally:
        go.set()
        t.join()
    assert live.c.tick_no() == 1


def test_a_machine_stopped_while_it_was_scored_gets_no_reading(live, monkeypatch):
    live.step()
    play = live.c.play

    def stopped_meanwhile(plan):
        out = play(plan)
        live.set_operating("A-F1", "stopped", None)
        return out

    monkeypatch.setattr(live.c, "play", stopped_meanwhile)
    live.step()
    assert live.c.history("A-F1", 1)[0]["tick"] == 0 and live.c.history("B-F1", 1)[0]["tick"] == 1
    assert "A-F1" not in live.cache


def test_play_its_normal_is_never_a_recording_the_readings_replay(app, live):
    """The website has only test recordings. "Play its normal" answered with an error there."""
    client = TestClient(app)
    live.step()
    pools = live.c.pools()
    replayed = {f"{p.parent.name}/{p.name}" for by in pools.values() for clips in by.values() for p in clips}
    for mid in live.c.machines:
        r = client.get(f"/api/audio/{mid}/normal.wav")
        assert r.status_code == 200 and r.content[:4] == b"RIFF", mid
        assert r.headers["x-clip"] not in replayed


def test_history_says_what_the_screen_said_then(live):
    """The first days are learning, without an alarm. The marks are those of the days on the chart."""
    live.c.cfg["learning_days"] = 2
    per_day = round(24 / live.c.cfg["tick_hours"])
    for mode, days in (("fault", 1), ("normal", 3)):
        live.set_mode("A-F1", mode)
        live.step(days * per_day)
    h = live.history("A-F1", days=4)
    status = [r["status"] for r in h["rows"]]
    assert set(status[: 2 * per_day - 1]) == {"learning"} and "learning" not in status[2 * per_day :]
    assert h["fault_sound"]["tick"] == 0
    recent = live.history("A-F1", days=1)
    assert len(recent["rows"]) == per_day and recent["fault_sound"] is None  # that was before this chart
    for mid in live.c.machines:
        short = live.history(mid, days=1)
        shown = {r["tick"] for r in short["rows"]}
        for mark in ("first_warning", "fault_sound"):
            assert short[mark] is None or short[mark]["tick"] in shown


@needs_ims
def test_one_demo_at_a_time_and_the_machine_reads_again_after_it(app, live, monkeypatch):
    monkeypatch.setattr(imsdemo, "READINGS", 6)
    client = TestClient(app)
    asyncio.run(live.run_ims_demo(None, None, tick_s=0))
    live.demo["on"] = True
    for path, body in (
        ("/api/step", {"n": 1}),
        ("/api/mode", {"machine": "A-F1", "mode": "fault"}),
        ("/api/publish", None),
    ):
        assert client.post(path, json=body).status_code == 409
    live.demo["on"] = False
    assert live.demo["name"] == live.c.cfg["demo_machine_name"]["name"]  # the panel names the machine shown
    live.reset()
    live.step()
    assert [m for m in live.c.machines if not live.c.history(m)] == []


def test_a_visit_that_is_over_is_marked(live, monkeypatch):
    """The top bar showed "Next stop 08:20" of a day long gone. A leg says itself whether its time is over."""
    plan = {
        "date": live.c.now(0).date().isoformat(),
        "stops": ["B-F1 (Shed B)", "C-F1 (Shed C)"],
        "not_today": [],
    }
    live.c.db.execute(
        "INSERT INTO tool_calls (ts, tool, input, output) VALUES (?,?,?,?)",
        (live.c.now(0).isoformat(), "plan_technician_route", "{}", json.dumps(plan)),
    )
    first, second = live.route()["legs"]
    assert [first["passed"], second["passed"]] == [False, False]
    later = app_mod.datetime.fromisoformat(first["leave"]) + app_mod.timedelta(minutes=1)
    monkeypatch.setattr(live.c, "now", lambda tick=None: later)
    assert [leg["passed"] for leg in live.route()["legs"]] == [True, False]
