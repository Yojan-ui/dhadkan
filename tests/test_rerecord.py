"""Decisions the planner owns (Agentic plan A3): the machine's operating state, and a fresh recording that holds the
visit question when the agent is unsure. Granite picks these tools; the rules have a fallback; code enforces the hold.
"""

import inspect

import numpy as np

from edge.baseline import BaselineStore
from edge.summary import S
from server.planner import evaluate as ev
from server.planner import tools as ptools
from server.planner.tools import Env, ToolBox, rerecord_pending
from tests.test_baseline import OK, normal_rows

H = 3600.0


def learned(tmp_path, n: int = 60) -> BaselineStore:
    b = BaselineStore(tmp_path / "e.db", detectors=["rms", "spectral"])
    b.register("m1", "pump", learning_days=1, now=0.0)
    for i, r in enumerate(normal_rows(n)):
        b.observe("m1", r, OK, ts=i * 3000.0, source="simulated")
    return b


def feed(b: BaselineStore, drop: float, n: int, t0: float) -> list[dict]:
    out = []
    for i, r in enumerate(normal_rows(n, seed=9)):
        r[S.log_rms] -= drop
        out.append(b.observe("m1", r, OK, ts=t0 + i * 600.0, source="simulated"))
    return out


# ---------------------------------------------------------------- operating state (code)
def test_operating_state_unknown_while_learning(tmp_path):
    b = BaselineStore(tmp_path / "e.db", detectors=["rms", "spectral"])
    b.register("m1", "pump", learning_days=5, now=0.0)
    assert b.operating_state("m1")["state"] == "unknown"


def test_operating_state_loaded_idle_off(tmp_path):
    b = learned(tmp_path)
    t = 60 * 3000.0
    feed(b, 0.0, 6, t)
    assert b.operating_state("m1")["state"] == "loaded"
    feed(b, 0.5, 6, t + 10 * H)  # ~10 dB quieter: running unloaded
    st = b.operating_state("m1")
    assert st["state"] == "idle" and st["readings"]["idle"] == 6 and 0.3 <= st["last_drop_log10"] <= 1.0
    obs = feed(b, 1.5, 6, t + 20 * H)  # 30 dB quieter: off
    assert b.operating_state("m1")["state"] == "off"
    assert all(o["state"] == "not_running" and o["risk"] is None for o in obs)  # off is never scored


def test_idle_readings_are_still_scored_but_labelled(tmp_path):
    b = learned(tmp_path)
    obs = feed(b, 0.5, 3, 60 * 3000.0)
    assert all(
        o["risk"] is not None for o in obs
    )  # scoring is unchanged; the state says how much to trust it
    assert "idle" in b.operating_state("m1")["summary"]


# ---------------------------------------------------------------- the planner's tools
def world(tmp_path, client=None) -> ev.World:
    return ev.World(tmp_path, client)


def box(w: ev.World) -> ToolBox:
    return ToolBox(Env(store=w.store, agent=w.agent, factories={"C": w.profile}, health_of=w.health.get,
                       factory="C", lang="hi_latn", event_idem="test"))  # fmt: skip


def opened(w: ev.World, idle: bool = False) -> str:
    for i, r in enumerate(ev._rows(6, w.rng, fault=1.0)):
        if idle:
            r[S.log_rms] -= 0.8
        w.base.observe("C-G1", r, OK, ts=w.clock.t - 6 * H + i * H, source="simulated")
    w.health["C-G1"] = {**ev.HEALTH, "urgency": "inspect", "confidence": "high",
                        "operating_state": w.base.operating_state("C-G1")}  # fmt: skip
    return w.agent.observe("C-G1", w.health["C-G1"])["id"]


def booking(cid: str, day: str = "2099-01-01") -> dict:
    return {"case_id": cid, "question": "Mistri bulaun?",
            "options": [{"label": "haan", "means": "approve_booking", "technician": "T1", "day": day},
                        {"label": "baad mein", "means": "later", "technician": None, "day": None}]}  # fmt: skip


def test_machine_state_tool_reads_the_code_state(tmp_path):
    w = world(tmp_path)
    opened(w, idle=True)
    out = box(w).dispatch("machine_state", {"machine_id": "C-G1"})
    assert out["state"] == "idle" and out["source"].startswith("code")


def test_rerecord_holds_the_visit_question_until_scored(tmp_path):
    w = world(tmp_path)
    cid = opened(w)
    b = box(w)
    out = b.dispatch("request_rerecord", {"case_id": cid, "reason": "detectors disagree", "when": "now"})
    assert out["send"] in ("sent", "queued") and "holds_visit_question_until" in out
    assert rerecord_pending(w.store.case(cid), w.clock.t)
    refused = b.dispatch("ask_owner", booking(cid))
    assert "held" in refused["error"] and not w.store.questions(case_id=cid)
    again = b.dispatch("request_rerecord", {"case_id": cid, "reason": "again", "when": "now"})
    assert "already" in again["error"]
    # a question that books nothing is still allowed (the hold is only on the visit)
    ok = b.dispatch("ask_owner", {"case_id": cid, "question": "Machine chal rahi hai?",
                                  "options": [{"label": "haan", "means": "info", "technician": None, "day": None},
                                              {"label": "nahi", "means": "info", "technician": None, "day": None}]})  # fmt: skip
    assert "error" not in ok


def test_rerecord_hold_ends_when_it_expires(tmp_path):
    w = world(tmp_path)
    cid = opened(w)
    box(w).dispatch("request_rerecord", {"case_id": cid, "reason": "low confidence", "when": "now"})
    w.clock.t += (ptools.RERECORD_H + 0.1) * H
    assert rerecord_pending(w.store.case(cid), w.clock.t) is None
    day = (np.datetime64(int(w.clock.t), "s") + np.timedelta64(2, "D")).astype(str)[:10]
    assert "error" not in box(w).dispatch("ask_owner", booking(cid, day))


def test_recording_from_the_owner_releases_the_hold(tmp_path):
    w = world(tmp_path)
    cid = opened(w)
    box(w).dispatch("request_rerecord", {"case_id": cid, "reason": "low confidence", "when": "now"})
    w.emit("owner_voice_note", machine="C-G1", case_id=cid, payload={"text": "", "risk": 1.5})
    rr = w.store.case(cid)["context"]["rerecord"]
    assert rr["status"] == "received" and rr["risk"] == 1.5
    assert rerecord_pending(w.store.case(cid), w.clock.t) is None


def test_when_loaded_adds_the_loaded_sentence_in_the_owner_language(tmp_path):
    w = world(tmp_path)
    cid = opened(w)
    out = box(w).dispatch(
        "request_rerecord", {"case_id": cid, "reason": "idle readings", "when": "when_loaded"}
    )
    assert ptools.LOADED["hi_latn"] in out["text"]


# ---------------------------------------------------------------- the rules' fallback
def test_rules_ask_for_a_loaded_recording_on_an_idle_alarm(tmp_path):
    w = world(tmp_path, client=None)
    cid = opened(w, idle=True)
    out = w.emit("alarm", machine="C-G1", case_id=cid, payload={"health": w.health["C-G1"]})
    assert out["engine"] == "rules"
    assert [c["tool"] for c in out["calls"]] == ["request_rerecord"]
    assert w.store.case(cid)["context"]["rerecord"]["when"] == "when_loaded"


def test_rules_leave_a_loaded_alarm_alone(tmp_path):
    w = world(tmp_path, client=None)
    cid = opened(w)
    out = w.emit("alarm", machine="C-G1", case_id=cid, payload={"health": w.health["C-G1"]})
    assert out["calls"] == [] and "rerecord" not in w.store.case(cid)["context"]


def test_new_tools_control_nothing():
    src = inspect.getsource(ToolBox.t_request_rerecord) + inspect.getsource(ToolBox.t_machine_state)
    for word in ("stop", "set_speed", "switch_off", "write_register"):
        assert word not in src
