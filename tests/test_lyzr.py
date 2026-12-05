"""Lyzr Agent Studio as the WhatsApp alert writer (server/lyzr.py, server/wa_agent.compose): off by default,
facts fetched by code, the same number check as Claude, one rewrite round, templates when Lyzr fails.
No network: lyzr.chat is replaced."""

import json

import pytest

from server import lyzr, wa_agent

GOOD = "[Owner] Loom 4: bearing ghis raha hai, 2-5 din. Abhi ₹315-680. " + wa_agent.OPTIONS
BAD = "[Owner] Loom 4: bearing. Abhi ₹999 lagenge. " + wa_agent.OPTIONS


class FakeFlow:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.logs: list[str] = []

    def contact(self, role):
        return {"language": "hi_latn"}

    def display(self, mid):
        return {"name": "Loom 4", "shed": "Shed A"}

    def health(self, mid):
        return {"time_left": "2-5 days to the maintenance threshold (estimate)", "summary": "alarm"}

    def diagnosis(self, mid):
        return {"fault": "bearing_wear", "part": "bearing", "fix_now_inr_incl_labour": [315, 680],
                "summary": "bearing_wear"}  # fmt: skip

    def mechanic(self, mid):
        return {"name": "Ramesh", "summary": "Ramesh"}

    def stock(self, mid, part=""):
        return {"summary": "in stock"}

    def log(self, mid, *a, **k):
        self.logs.append(str(a[-1]))

    def send(self, mid, role, text, stage=None, by="flow"):
        self.sent.append((role, text, by))
        return {"status": "dry_run"}

    def template(self, mid, role, stage):
        return f"[{role}] template"


@pytest.fixture
def lyzr_on(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "DHADKAN_WA_ENGINE", "DHADKAN_LYZR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LYZR_API_KEY", "sk-test")
    monkeypatch.setenv("LYZR_AGENT_ID", "agent-test")


def test_off_without_key_and_agent(monkeypatch):
    for k in ("LYZR_API_KEY", "LYZR_AGENT_ID", "DHADKAN_WA_ENGINE", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(k, "")
    assert not lyzr.configured() and wa_agent.engine() == "template"


def test_switch_off_and_force(lyzr_on, monkeypatch):
    assert wa_agent.engine() == "lyzr"
    monkeypatch.setenv("DHADKAN_LYZR", "0")
    assert not lyzr.configured()
    monkeypatch.setenv("DHADKAN_WA_ENGINE", "template")
    assert wa_agent.engine() == "template"


def test_lyzr_writes_refused_text_is_rewritten_once(lyzr_on, monkeypatch):
    asked: list[tuple[str, str | None]] = []
    replies = [json.dumps({"owner": BAD, "supervisor": "[Supervisor] Loom 4: aaj shift mein grease check karo."}),
               "```json\n" + json.dumps({"owner": GOOD}) + "\n```"]  # fmt: skip

    def chat(message, session_id=None, agent_id=None):
        asked.append((message, session_id))
        return replies[len(asked) - 1]

    monkeypatch.setattr(lyzr, "chat", chat)
    f = FakeFlow()
    out = wa_agent.compose(f, "A-G1", "repair_soon", {"owner", "supervisor"})
    assert "FACTS:" in asked[0][0] and "315" in asked[0][0]  # the facts came from code, not the agent
    assert asked[1][0].startswith("REFUSED") and "999" in asked[1][0]
    assert asked[0][1] == asked[1][1]  # same Lyzr session for the rewrite
    assert out["owner"] == GOOD and ("owner", GOOD, "agent") in f.sent
    assert not any(t == BAD for _, t, _ in f.sent)  # the invented ₹999 never went out
    assert any(r == "supervisor" and by == "agent" for r, _, by in f.sent)


def test_lyzr_down_templates_go_out(lyzr_on, monkeypatch):
    def chat(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(lyzr, "chat", chat)
    f = FakeFlow()
    out = wa_agent.compose(f, "A-G1", "repair_soon", {"owner", "supervisor"})
    assert out == {"owner": "[owner] template", "supervisor": "[supervisor] template"}
    assert any("Lyzr unavailable" in x for x in f.logs)


def test_parse_and_reply_text():
    assert lyzr.parse_messages('Here: {"Owner": "hi", "supervisor": ""}') == {"owner": "hi"}
    assert lyzr.parse_messages("no json") == {}
    assert lyzr.reply_text({"response": "ok"}) == "ok"
    assert lyzr.reply_text({"response": {"message": "nested"}}) == "nested"


def test_planner_never_calls_lyzr():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    files = [*root.glob("server/planner/**/*.py"), root / "server" / "provider.py"]
    assert not [f for f in files if "lyzr" in f.read_text(encoding="utf-8").lower()]
