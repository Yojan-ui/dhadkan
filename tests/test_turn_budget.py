"""What the first live Granite run showed (docs/runs/planner_20261206T095059Z.json): on a laptop CPU, Granite calls
one tool per turn and used all its turns reading, so the owner was never asked. Two fixes: a "decide now" note when
two turns are left, and the fixed plan takes the case over when the model ends out of turns without deciding.
"""

from server.planner import evaluate as ev
from server.planner import llm
from server.planner.agent import NUDGE
from tests.test_planner_core import Script, tool, turn


class Reader(Script):
    """A model that only ever reads (what Granite did on every alarm in the first live run)."""

    def _next(self, endpoint, kw):
        self.calls.append({"endpoint": endpoint, **kw, "messages": list(kw["messages"])})
        return turn(tool("get_machine_health", machine_id="C-G1"))


def test_the_loop_says_decide_now_with_two_turns_left():
    c = Reader()
    res = llm.run_loop(c, "m", None, "sys", [], [{"role": "user", "content": "x"}], lambda n, a: {"ok": 1},
                       max_turns=4, nudge=NUDGE)  # fmt: skip
    assert res.stop == "turns" and res.turns == 4
    notes = [b["text"] for call in c.calls for m in call["messages"] if m["role"] == "user"
             and isinstance(m["content"], list) for b in m["content"] if b.get("type") == "text"]  # fmt: skip
    assert any("2 turn(s) left" in n for n in notes) and any("1 turn(s) left" in n for n in notes)


def test_no_note_without_a_nudge():
    c = Reader()
    llm.run_loop(
        c, "m", None, "sys", [], [{"role": "user", "content": "x"}], lambda n, a: {"ok": 1}, max_turns=3
    )
    assert not any(isinstance(m["content"], list) and any(b.get("type") == "text" for b in m["content"])
                   for call in c.calls for m in call["messages"] if m["role"] == "user")  # fmt: skip


def test_out_of_turns_hands_the_case_to_the_fixed_plan_and_the_owner_is_asked(tmp_path, monkeypatch):
    monkeypatch.setenv("DHADKAN_PLANNER_MAX_TURNS", "3")
    w = ev.World(tmp_path, Reader())
    w.alarm()
    d = [x for x in w.store.decisions(limit=20) if x["event_type"] == "alarm"][-1]
    assert d["status"] == "budget" and "fixed plan took the case over" in d["outcome"]
    case = w.store.case("C-G1#1")
    assert case["context"].get("driver") == "rules"
    assert w.store.approval("C-G1#1:booking") is not None  # the fixed plan asked the owner about a visit
    assert not w.sent("book_job")  # and nothing was booked without the owner's yes


def test_a_model_that_decides_is_not_taken_over(tmp_path, monkeypatch):
    monkeypatch.delenv("DHADKAN_PLANNER_MAX_TURNS", raising=False)
    w = ev.World(tmp_path, ev.PolicyLLM())
    w.alarm()
    assert not [x for x in w.store.decisions(limit=20) if "took the case over" in (x["outcome"] or "")]


def test_an_alarm_turn_is_not_offered_the_reads_code_already_ran(tmp_path, monkeypatch):
    from tests.test_planner_core import alarm, make_world, text

    w = make_world(tmp_path, monkeypatch)
    client = Script(turn(tool("get_machine_health", machine_id="C-G1")), turn(text("done")))
    out = w.make(client).handle(alarm(w))
    offered = {t["name"] for t in client.calls[0]["tools"]}
    assert not offered & {"get_machine_health", "machine_state", "diagnose_fault"}
    assert {"recall", "ask_owner", "request_rerecord"} <= offered
    repeat = out["calls"][0]["result"]
    assert "already in observed" in repeat["note"] and "error" not in repeat
