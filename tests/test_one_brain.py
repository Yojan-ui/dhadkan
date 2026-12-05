"""One brain: every alarm and every reply is a decision in the planner's one trace, naming its engine.

Demo mode's alarm is one `alarm` event. The planner's alert executor tells the owner at once (engine
"code", tool alert_owner), and the planner's own turn on the same event follows (Granite, or the rules
without Ollama). Things another part already acted on (a WhatsApp stage message, a reply the stage flow
answered, an approval button) are recorded as handled events, so the planner never acts on them twice.
"""

import pytest

from edge.config import MODELS
from server import provider
from tests.conftest import ims_world

pytestmark = pytest.mark.skipif(
    not (MODELS / "fan" / "model.tflite").exists(), reason="needs trained models (python -m edge.train)"
)
DEMO = "A-G1"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("DHADKAN_LLM", "0")  # no local model: the planner's turn is the rules
    return ims_world(tmp_path, monkeypatch)


def test_demo_alarm_is_one_event_alerted_by_the_planner_and_traced_with_its_engine(world):
    app, client, _live, _rec = world
    brain = app.state.brain
    alarms = [
        d for d in brain.store.decisions(limit=400) if d["machine"] == DEMO and d["event_type"] == "alarm"
    ]
    events = {d["event"] for d in alarms}
    demo_events = [e for e in events if (brain.store.event(e) or {}).get("source") == "owner_agent"]
    assert len(demo_events) == 1, "Demo mode's alarm is one planner event"
    same = [d for d in alarms if d["event"] == demo_events[0]]
    code = [d for d in same if d["engine"] == "code"]
    assert (
        len(code) == 1
        and code[0]["tool_calls"][0]["tool"] == "alert_owner"
        and code[0]["tool_calls"][0]["ok"]
    )
    assert [d["engine"] for d in same if d["engine"] != "code"] == ["rules"]  # Ollama off: the rules decide
    # the owner's WhatsApp alert for the demo machine went out once
    owner_alerts = [
        a for a in client.get("/api/state").json()["alerts"] if a["machine"] == DEMO and a["kind"] == "alert"
    ]
    assert len(owner_alerts) == 1
    # the trace the command centre shows names the engine of every step
    trace = client.get("/api/agent/trace", params={"machine": DEMO}).json()
    engines = {s["engine"] for c in trace["cases"] for s in c["steps"]}
    assert {"code", "rules"} <= engines
    assert all(s["engine"] for c in trace["cases"] for s in c["steps"])


def test_a_recorded_decision_is_never_handled_again_and_a_retry_is_one_event(world):
    app, _client, _live, _rec = world
    brain = app.state.brain
    kw = {"machine": DEMO, "factory": "A", "engine": "code", "source": "owner", "outcome": "owner chose book",
          "tools": [{"tool": "apply_choice", "input": {"choice": "book"}, "ok": True, "result": {}}],
          "reasoning": "test", "idem": "note:test:retry"}  # fmt: skip
    first = brain.planner.note("owner_reply", **kw)
    again = brain.planner.note("owner_reply", **kw)  # the same webhook, retried
    assert first > 0 and again == -1
    assert brain.store.event("note:test:retry")["status"] == "handled"
    assert all(e.idem != "note:test:retry" for e in brain.bus.pending())
    assert len([d for d in brain.store.decisions(limit=400) if d["event"] == "note:test:retry"]) == 1


def test_the_owner_s_button_answer_is_in_the_trace(world):
    app, client, live, _rec = world
    row = live.c.db.execute("SELECT id, ask FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    assert row is not None, "Demo mode drafted an owner message"
    client.post("/api/reply", json={"message_id": row["id"], "reply": "1"})
    brain = app.state.brain
    got = [d for d in brain.store.decisions(limit=400) if d["event_type"] == "owner_reply" and d["engine"] == "code"
           and d["tool_calls"] and d["tool_calls"][0]["tool"] == "record_approval"]  # fmt: skip
    assert len(got) == 1 and got[0]["machine"] == row["ask"].split("|")[0]


def test_without_ollama_the_alert_still_goes_out(world):
    app, client, _live, _rec = world
    assert not app.state.brain.planner.llm_on and provider.NAME
    assert any(a["machine"] == DEMO for a in client.get("/api/state").json()["alerts"])
