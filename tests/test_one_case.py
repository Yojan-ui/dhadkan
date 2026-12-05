"""One brain, one case (Agentic plan A1): the case exists from the first alarm, and every step of the run is
recorded on it, from the owner's alert through the owner's "1", the mechanic, the repair and the verification.

Demo mode replays the real NASA IMS bearing failure on Loom 4 (A-G1, SIMULATED machine). Ollama is off in tests,
so the planner's own turns are the rules; the trace still names each step's engine.
"""

import pytest

from tests.conftest import needs_ims
from tests.test_repair_loop import PNG, make_world, mechanic, owner, timeline

pytestmark = needs_ims
DEMO = "A-G1"


@pytest.fixture()
def world(tmp_path):
    mp, w = make_world(tmp_path)
    yield w
    mp.undo()


def decisions(brain, machine=DEMO):
    return [d for d in brain.store.decisions(limit=400) if d["machine"] == machine]


def test_the_case_opens_at_the_alarm_and_every_step_carries_it(world):
    app, _client, _live, rec = world
    brain = app.state.brain
    cases = brain.store.cases(DEMO)
    assert len(cases) == 1, "one alarm, one case"
    case = cases[0]
    assert case["context"]["driver"] == "alert" and case["context"]["source"] == "alarm"
    steps = {s["name"]: s["status"] for s in brain.store.steps(case["id"])}
    assert steps["await_owner_answer"] == "waiting", "the case waits for the owner's answer to the alert"
    ds = decisions(brain)
    assert ds and all(d["case_id"] == case["id"] for d in ds), [(d["event_type"], d["case_id"]) for d in ds]
    assert {d["engine"] for d in ds} >= {"code", "rules", "template"}
    assert len(rec.sent) == 1, "opening the case sent nothing more than the one alert"


def test_from_alarm_to_verified_repair_is_one_case_with_every_decision_on_it(world):
    app, client, live, _rec = world
    brain = app.state.brain
    first = brain.store.cases(DEMO)[0]["id"]
    assert owner(client, "1")["choice"] == "book"
    q = brain.modules.replies.open_for(live.alerts.notifier.recent(1)[0]["to_phone"]) or []
    if q:  # the part's own yes (MOCK dealer)
        owner(client, f"1 {q[0]['ref']}")
    mechanic(client, "1")
    mechanic(client, None, image_b64=PNG, mime="image/png")
    assert mechanic(client, "ho gaya: bearing badla")["handled"][0]["repair_done"]

    assert next(c["id"] for c in brain.store.cases(DEMO)) == first, "the owner's 1 adopted the alarm's case"
    t = timeline(client, first)
    assert t["case"]["state"] == "closed" and t["case"]["outcome"] == "repair_fixed"
    by_case = [d for d in decisions(brain) if d["case_id"] == first]
    types = {d["event_type"] for d in by_case}
    assert {"alarm", "owner_reply", "repair_done", "verify_result"} <= types, types
    # the repair loop's events are decided by the planner (the rules, with Ollama off), not only logged
    for ev in ("repair_done", "verify_result"):
        assert any(d["event_type"] == ev and d["engine"] in ("rules", "granite") for d in by_case), ev
    trace = client.get("/api/agent/trace", params={"case": first}).json()
    assert [c["case"] for c in trace["cases"]] == [first]


def test_the_run_button_is_a_planner_event_in_the_trace(world):
    app, client, _live, _rec = world
    brain = app.state.brain
    out = client.post("/api/agent", json={"engine": "rules"}).json()
    assert out["run_id"].startswith("rules-") and out["decision"]
    manual = [d for d in brain.store.decisions(limit=50) if d["event_type"] == "daily_tick"
              and (brain.store.event(d["event"]) or {}).get("source") == "screen"]  # fmt: skip
    engines = sorted(d["engine"] for d in manual)
    assert engines == ["code", "rules"], engines  # the alert writer, then the planner's turn


def test_a_note_without_a_case_joins_the_machine_s_open_case(world):
    app, _client, _live, _rec = world
    brain = app.state.brain
    cid = brain.store.cases(DEMO)[0]["id"]
    kw = {"machine": DEMO, "factory": "A", "engine": "code", "source": "owner", "outcome": "noted",
          "tools": [], "reasoning": "test", "idem": "note:test:join"}  # fmt: skip
    did = brain.planner.note("owner_voice_note", **kw)
    assert did > 0 and brain.planner.note("owner_voice_note", **kw) == -1  # a retry is one decision
    assert next(d for d in brain.store.decisions(limit=20) if d["id"] == did)["case_id"] == cid


def test_the_owner_s_chat_about_the_machine_lands_on_its_case(world):
    app, client, live, _rec = world
    brain = app.state.brain
    cid = brain.store.cases(DEMO)[0]["id"]
    name = live.c.machines[DEMO]["name"]
    r = client.post("/api/agent/chat", json={"text": f"{name} kaisa hai?", "factory": "A", "lang": "hi_latn"})
    assert r.status_code == 200 and r.json()["reply"]
    chat = [d for d in brain.store.decisions(limit=20) if d["event_type"] == "owner_reply"
            and (brain.store.event(d["event"]) or {}).get("payload", {}).get("channel") == "chat"]  # fmt: skip
    assert chat and chat[0]["case_id"] == cid
