"""The agent's story for the Digital Twin's dock (server/agent_story.py, GET /api/story): six steps for the
machine that matters most, every line from a tool result the app already holds, nothing invented before
the first reading, and the rupees in the plan line are the card's own."""

import pytest
from fastapi.testclient import TestClient

from server import agent_story
from server.app import create_app
from tests.conftest import ims_world


def test_before_any_reading_nothing_is_claimed(tmp_path):
    c = TestClient(create_app(tmp_path / "node.db", tmp_path / "reg.db", stream=False))
    s = c.get("/api/story").json()
    assert s["machine"] is None and s["label"] == "DEMO"
    assert [x["step"] for x in s["steps"]] == list(agent_story.STEPS)
    assert all(x["state"] == "todo" and x["line"] is None and x["at"] is None for x in s["steps"])
    assert str(s["watched"]["total"]) in s["now"]  # "Listening to 12 machines ..."


def test_at_the_alarm_four_steps_are_done_and_the_agent_waits_for_the_owner(tmp_path):
    from server import prove

    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(prove, "KEYS", tmp_path / "keys")
        mp.setattr(prove, "LABELS", tmp_path / "labels.jsonl")
        _, client, live, _ = ims_world(tmp_path, mp)
        s = client.get("/api/story").json()
        assert s["machine"]["id"] == "A-G1" and s["machine"]["status"] == "alarm"
        by = {x["step"]: x for x in s["steps"]}
        assert by["observe"]["state"] == by["diagnose"]["state"] == by["plan"]["state"] == "done"
        assert by["ask owner"]["state"] == "done" and by["ask owner"]["alert"]["status"] == "sent"
        assert by["act"]["state"] == "waiting" and by["verify"]["state"] == "todo"
        assert "never stops a machine" in s["now"]
        # the plan line carries the card's rupees, not the agent's
        card = live.alerts.card("A-G1", "en")
        lo, hi = card["fix"]["total_inr"]
        assert f"{agent_story.inr(lo)}-{agent_story.inr(hi)}" in by["plan"]["line"]  # the alert's price
        assert agent_story.inr(card["money"]["planned_stop_inr"]) in by["plan"]["line"]
        assert agent_story.inr(card["money"]["breakdown_inr"]) in by["plan"]["line"]
        # the observe line is the machine's own ranking, on the factory clock
        assert by["observe"]["at"] and by["observe"]["at"].startswith("20")
        assert "Loom 4" in by["observe"]["line"] and "alarm level" in by["observe"]["line"]

        client.post("/api/owner/decide", json={"machine": "A-G1", "choice": "book"})  # the owner: Haan
        client.post("/api/agent/chat", json={"text": "Loom 4 theek hua?", "factory": "A"})
        s2 = client.get("/api/story").json()
        by2 = {x["step"]: x for x in s2["steps"]}
        assert by2["act"]["state"] == "done" and "mechanic" in by2["act"]["line"]
        assert by2["verify"]["state"] == "done" and "signed repair record" in by2["verify"]["line"]
    finally:
        mp.undo()


def test_inr_groups_the_indian_way():
    assert agent_story.inr(156960) == "₹1,56,960" and agent_story.inr(950) == "₹950"
    assert agent_story.inr(None) == "–"
