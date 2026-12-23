"""No visitor gets a phone number (server/private.py), wherever it is stored: also inside free text, such as an old
WhatsApp reply. The owner still sees it."""

import json
import re

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.testclient import TestClient

from server import app as app_mod
from server import auth, phone, private

VISITOR = {"X-Forwarded-For": "203.0.113.9", "Host": "dhadkan.example"}  # through a tunnel or a host's proxy
OWNER = {"Host": "127.0.0.1"}  # a browser on this computer
NUMBER = "+91 98765 43210"
MID = "A-G1"


@pytest.fixture(autouse=True)
def demo_login(monkeypatch):
    """The usual demo: no tokens, no owner code, and the test client counts as this computer."""
    monkeypatch.setattr(auth, "demo_mode", lambda: True)
    monkeypatch.setattr(auth, "public_owner_key", lambda: None)
    monkeypatch.setattr(auth, "LOCAL_CLIENTS", {*auth.LOCAL_CLIENTS, "testclient"})
    monkeypatch.setattr(phone, "tunnel_url", lambda: None)


@pytest.mark.parametrize(
    "text",
    [
        "+919876543210", "+91 98765 43210", "+91-98765-43210", "whatsapp:+919876543210", "919876543210@c.us",
        "9876543210", "09876543210", "98765 43210", "987-654-3210", "9876 543 210", "91 9876543210",
        "wa_9876543210", "https://wa.me/919876543210", "call 9876543210, now", "9876543210.", "९८७६५४३२१० पर फोन करो",
    ],
)  # fmt: skip
def test_a_number_in_any_spelling_keeps_only_its_last_3_digits(text):
    out = private.hide(text)
    assert sum(ch.isdigit() for ch in out) == 3 and "…" in out


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-23T09:29:23Z", "1766480000", "1766480000123", "₹12,500 to ₹18,000", "0.9876543210", "SKF 6205-2RS",
        "3f9876543210ab", "reading 7 2026-12-23 09:29", "+05:30", "99.8% of 540 cases", "6 10 20 30 40 50",
        "+91…210", "8 of 24 readings, 9 to 17 h",
    ],
)  # fmt: skip
def test_other_figures_are_left_alone(text):
    assert private.hide(text) == text


@pytest.mark.parametrize("gap", ["\n", "\t", "\r\n"])
def test_a_number_that_starts_a_line_is_hidden_in_a_json_answer_too(gap):
    body = json.dumps({"text": f"Mistri:{gap}9876543210"}).encode()
    assert json.loads(private.hide_body(body, "application/json")) == {"text": f"Mistri:{gap}…210"}


def test_numbers_in_json_are_hidden_in_texts_and_field_names_but_readings_stay():
    got = private.hide(
        {NUMBER: [{"t": f"call {NUMBER}"}], "ts": 9876543210, "risk": 0.5, "ok": True, "none": None}
    )
    assert got == {"…210": [{"t": "call …210"}], "ts": 9876543210, "risk": 0.5, "ok": True, "none": None}


@pytest.fixture()
def pages():
    app = FastAPI()
    app.add_middleware(private.HidePhoneNumbers)
    app.get("/json")(lambda: {"text": f"ज़रा {NUMBER} पर", "n": 1.5})
    app.get("/clean")(lambda: {"text": "ठीक है", "n": 1.5})
    app.get("/text")(lambda: PlainTextResponse(NUMBER))
    app.get("/html")(lambda: HTMLResponse(f"<p>{NUMBER}</p>"))

    @app.websocket("/ws")
    async def ws(sock: WebSocket) -> None:
        await sock.accept()
        await sock.send_text("open")

    return app


def test_every_text_answer_is_hidden_from_a_visitor_and_whole_for_the_owner(pages):
    visitor, owner = TestClient(pages, headers=VISITOR), TestClient(pages, headers=OWNER)
    for url in ("/json", "/text", "/html"):
        r = visitor.get(url)
        assert r.status_code == 200 and "…210" in r.text and "43210" not in r.text
        assert int(r.headers["content-length"]) == len(r.content)
        assert NUMBER in owner.get(url).text
    assert visitor.get("/json").json() == {"text": "ज़रा …210 पर", "n": 1.5}
    assert visitor.get("/clean").content == owner.get("/clean").content  # not a byte changes without a number
    with visitor.websocket_connect("/ws") as ws:
        assert ws.receive_text() == "open"


def test_with_tokens_set_only_the_owner_and_the_technician_see_numbers(pages, monkeypatch):
    monkeypatch.setattr(auth, "demo_mode", lambda: False)
    monkeypatch.setattr(auth, "tokens", lambda: {r: f"{r}-token" for r in auth.ROLES})
    client = TestClient(pages, headers=OWNER)
    for role, sees in (("owner", True), ("technician", True), ("viewer", False)):
        text = client.get("/text", headers={"Authorization": f"Bearer {role}-token"}).text
        assert (text == NUMBER) == sees
    assert client.get("/text").text == "…210"  # not signed in


@pytest.fixture()
def world(tmp_path):
    return app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)


def shows(text: str) -> bool:
    return "9876543210" in re.sub(r"[ ()\-]", "", text)


def test_an_old_reply_with_a_number_in_it_reaches_no_visitor(world):
    """An owner once answered an alert with somebody's number. It stays in the case and its trace."""
    brain = world.state.brain
    brain.health[MID] = {**brain.assess(MID), "urgency": "inspect", "confidence": "high"}
    case = brain.agent.observe(MID, brain.health[MID])
    brain.ingest("owner_reply", case_id=case["id"], machine=MID, factory="A", idem="wa:1", source="owner",
                 payload={"text": f"call Ramesh on {NUMBER}", "channel": "whatsapp"})  # fmt: skip
    world.state.live.event("reply", text=f"call Ramesh on {NUMBER}")
    visitor, owner = TestClient(world, headers=VISITOR), TestClient(world, headers=OWNER)
    fill = {"mid": MID, "machine": MID, "factory": "A", "which": "now", "lang": "en"}
    held = []
    for path, ops in world.openapi()["paths"].items():
        if "get" not in ops:
            continue
        url = re.sub(r"\{(\w+)(:path)?\}", lambda m: fill.get(m[1], "1"), path)
        r = visitor.get(url)
        if "audio" in r.headers.get("content-type", ""):
            continue
        assert not shows(r.text), f"{url} shows a phone number"
        if r.status_code == 200 and shows(owner.get(url).text):
            held.append(url)
    assert {"/api/agent/trace", "/api/cc/planner"} <= set(held), held  # the owner does see it there
    with visitor.websocket_connect("/ws") as ws:
        assert not shows(json.dumps(ws.receive_json()))


def test_only_the_owner_reads_or_sends_the_daily_reminder(world, monkeypatch):
    """It holds the owner's number and the machines' sticker links, and POST sends a real WhatsApp message."""
    ph = world.state.brain.phone
    sent = []
    monkeypatch.setattr(ph, "reminder", lambda base: [{"to": NUMBER, "body": "/record?m=A-F1#t=abc"}])
    monkeypatch.setattr(ph, "send_reminder", lambda base: sent.append(base) or [])
    visitor, owner = TestClient(world, headers=VISITOR), TestClient(world, headers=OWNER)
    assert visitor.get("/api/phone/reminder").status_code == 403
    assert visitor.post("/api/phone/reminder").status_code == 403 and not sent
    assert owner.get("/api/phone/reminder").json()["messages"][0]["to"] == NUMBER
    assert owner.post("/api/phone/reminder").status_code == 200 and len(sent) == 1
