"""Demo-mode curveballs (Agentic plan A2, server/curveballs.py): each SIMULATED surprise reaches the planner the way a
real one would, the agent re-plans, and the trace says why (a "code" step naming the re-plan, then the planner's turn).

Demo mode replays the real NASA IMS bearing failure on Loom 4 (A-G1, SIMULATED machine); WhatsApp goes to a recorder;
the mechanic is the demo +0 phone. Ollama is off, so the planner's own turns are the rules."""

import pytest

from server import curveballs
from tests.conftest import needs_ims
from tests.test_repair_loop import make_world, owner

pytestmark = needs_ims
DEMO = "A-G1"


@pytest.fixture()
def world(tmp_path):
    mp, w = make_world(tmp_path)
    # a rehearsal: the owner's reply may be posed only on the dry-run provider (the recorder stands in for it)
    mp.setattr(type(w[2].alerts), "provider", property(lambda _self: "dry_run"))
    yield w
    mp.undo()


def ball(client, kind, code=200):
    r = client.post(f"/api/demo/curveball/{kind}")
    assert r.status_code == code, r.text
    return r.json()


def why(brain, tool):
    """The trace's code step for a re-plan: (its summary, its case)."""
    for d in brain.store.decisions(limit=60):
        for t in d["tool_calls"] or []:
            if d["engine"] == "code" and t["tool"] == tool:
                return t["result"]["summary"], d["case_id"]
    raise AssertionError(f"no {tool} step in the trace")


def sent(live, kind=None):
    return [a for a in live.alerts.notifier.recent(200) if kind is None or a["kind"] == kind]


def test_machine_stopped_holds_the_alarm_and_resume_releases_it(world):
    app, client, live, _rec = world
    brain = app.state.brain
    before = len(sent(live))
    out = ball(client, "machine_stopped")
    assert out["label"] == "SIMULATED" and live.demo["stopped"]
    line, cid = why(brain, "hold_alarm")
    assert "machine is off" in line and "not a fault" in line and "no WhatsApp" in line
    assert cid == brain.store.cases(DEMO)[0]["id"], "on the alarm's case"
    assert brain.store.case(cid)["context"]["held"]["why"].startswith("machine is off")
    assert len(sent(live)) == before, "nothing sent while the machine is off"
    ball(client, "resume")
    assert "released" in why(brain, "release_hold")[0] and not brain.store.case(cid)["context"]["held"]
    assert not live.demo["stopped"]


def test_sensor_muted_is_not_machine_stopped_and_asks_the_owner_to_check(world):
    app, client, live, _rec = world
    brain = app.state.brain
    alerts_before = len(sent(live, "alert"))
    ball(client, "sensor_muted")
    line, _ = why(brain, "ask_check_sensor")
    assert "sensor lost" in line and "not the machine stopping" in line and "owner asked" in line
    msg = sent(live, "sensor")
    assert len(msg) == 1 and live.c.machines[DEMO]["name"] in msg[0]["body"]
    assert len(sent(live, "alert")) == alerts_before, "no fault alarm for a quiet sensor"


def test_owner_says_wait_schedules_a_recheck_and_asks_again_then(world):
    app, client, live, _rec = world
    brain = app.state.brain
    cid = brain.store.cases(DEMO)[0]["id"]
    alerts_before = len(sent(live, "alert"))
    ball(client, "owner_wait")
    line, on = why(brain, "schedule_recheck")
    assert "owner chose later" in line and on == cid
    steps = {s["name"]: s["status"] for s in brain.store.steps(cid)}
    assert steps["await_owner_answer"] == "done" and steps["await_recheck"] == "waiting"
    # the re-check time comes (the factory clock moves on): the alert writer asks again, on the same case
    c = brain.store.case(cid)
    brain.store.update_case(cid, c["version"], context=c["context"] | {"recheck_at": 0})
    with brain.lock:
        brain.agent.tick()
    brain.settle()
    assert len(sent(live, "alert")) == alerts_before + 1, "asked again"
    re = [
        d
        for d in brain.store.decisions(limit=30)
        if d["event"].startswith("recheck:") and d["engine"] == "code"
    ]
    assert re and re[0]["case_id"] == cid
    assert owner(client, "1")["choice"] == "book", "the owner's 1 to the new question books as usual"
    assert brain.store.cases(DEMO)[0]["id"] == cid


def test_mechanic_says_no_finds_another_and_the_trace_says_why(world):
    app, client, _live, _rec = world
    brain = app.state.brain
    ball(client, "mechanic_no", 409)  # nobody booked yet
    assert owner(client, "1")["choice"] == "book"
    cid = brain.store.cases(DEMO)[0]["id"]
    first = brain.store.case(cid)["context"]["technician"]
    ball(client, "mechanic_no")
    line, on = why(brain, "replan_technician")
    assert "declined the visit" in line and "finding another mechanic" in line and on == cid
    ctx = brain.store.case(cid)["context"]
    assert first in ctx["declined"] and ctx.get("technician") != first


def test_refusals(world):
    _app, client, live, _rec = world
    ball(client, "explode", 409)
    with pytest.raises(
        curveballs.Refused, match="dry-run provider"
    ):  # never pose a real person on a real account
        curveballs.apply(live, "owner_wait", {"owner": "+919800000000"}, lambda _p: False)
    live.demo.pop("machine")
    ball(client, "machine_stopped", 409)
