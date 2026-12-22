"""Routes that decide, message someone or change records need a login (server/auth.py).

Without tokens the demo login is the owner only on this computer: a visitor through a tunnel (ngrok, cloudflared)
reads the demo and decides nothing.
"""

import pytest
from fastapi.testclient import TestClient

from server import auth

OWNER = {"Authorization": "Bearer own-123"}
TECH = {"Authorization": "Bearer tech-123"}
VIEW = {"Authorization": "Bearer view-123"}
# what a tunnel adds to a request it forwards to 127.0.0.1
TUNNEL = [
    {"X-Forwarded-For": "203.0.113.9"},
    {"Cf-Connecting-Ip": "203.0.113.9"},
    {"Host": "abc.ngrok-free.app"},
]
OWNER_ONLY = [
    ("POST", "/api/owner/decide", {"machine": "A-G1", "choice": "book"}),
    ("POST", "/api/alerts/reply", {"phone": "+91 90000 11111", "text": "1"}),
    ("POST", "/api/reply", {"message_id": 1, "reply": "1"}),
    ("POST", "/api/wa/simulate", {"role": "owner", "factory": "A", "text": "1"}),
    ("GET", "/api/wa/phones?factory=A", None),
    ("POST", "/api/whatsapp/test", None),
    ("POST", "/api/demo", {"on": True, "to": "+91 90000 99999"}),
    ("POST", "/api/replay", {"on": True}),
    ("POST", "/api/agent", {"engine": "rules"}),
    ("POST", "/api/reset", None),
    ("GET", "/api/owner/A/mechanics", None),
    ("POST", "/api/docs/A-G1", None),
    ("DELETE", "/api/docs/A-G1/x", None),
    ("POST", "/api/cc/decide", {"approval_id": "x", "decision": "approved"}),
    # the demo's own controls: they change what every visitor sees
    ("POST", "/api/step", {"n": 1}),
    ("POST", "/api/mode", {"machine": "A-F1", "mode": "fault"}),
    ("POST", "/api/label", {"text": "khat-khat"}),
    ("POST", "/api/publish", None),
    ("POST", "/api/machine/A-F1/operating", {"run": "stopped"}),
    ("POST", "/api/link", {"up": False}),
]
STAFF = [  # owner or technician
    ("POST", "/api/repair/A-G1", {}),
    ("GET", "/api/docs/A-G1", None),
    ("GET", "/api/docs/A-G1/x/file", None),
    ("GET", "/api/coverage/A-G1", None),
    ("GET", "/api/claim/A-G1", None),
]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from server import app as app_mod

    d = tmp_path_factory.mktemp("auth")
    return app_mod.create_app(d / "node.db", d / "registry.db", stream=False)


def ask(app, how, path, body, headers=None):
    return TestClient(app).request(how, path, json=body, headers=headers or {}).status_code


def tokens(mp):
    for role, t in (("OWNER", "own-123"), ("TECH", "tech-123"), ("VIEWER", "view-123")):
        mp.setenv(f"DHADKAN_{role}_TOKEN", t)


@pytest.mark.parametrize(("how", "path", "body"), OWNER_ONLY)
def test_owner_routes_need_the_owner(app, monkeypatch, how, path, body):
    tokens(monkeypatch)
    assert ask(app, how, path, body) == 401
    assert ask(app, how, path, body, VIEW) == 403
    assert ask(app, how, path, body, TECH) == 403
    assert ask(app, how, path, body, {"Authorization": "Bearer wrong"}) == 401


@pytest.mark.parametrize(("how", "path", "body"), STAFF)
def test_repair_and_papers_need_the_owner_or_the_technician(app, monkeypatch, how, path, body):
    tokens(monkeypatch)
    assert ask(app, how, path, body) == 401
    assert ask(app, how, path, body, VIEW) == 403


@pytest.mark.parametrize("headers", TUNNEL)
@pytest.mark.parametrize(("how", "path", "body"), OWNER_ONLY + STAFF)
def test_without_tokens_a_tunnel_visitor_decides_nothing(app, how, path, body, headers):
    assert ask(app, how, path, body, headers) == 403


def test_without_tokens_this_computer_is_still_the_demo_owner(app):
    c = TestClient(app)
    assert c.get("/api/cc/me").json() == {"role": "owner", "demo": True, "name": "Owner (demo login)"}
    assert c.get("/api/docs/A-G1").status_code == 200
    assert c.get("/api/owner/A/mechanics").status_code == 200
    r = c.post("/api/owner/decide", json={"machine": "A-G1", "choice": "later"})
    assert r.status_code == 200 and r.json()["booked"] is False


def test_a_tunnel_visitor_still_reads_the_demo(app):
    c = TestClient(app, headers=TUNNEL[0])
    assert c.get("/api/cc/me").json()["role"] == "viewer"
    for path in ("/api/cc/state", "/api/meta", "/api/state", "/api/ingest/live"):  # the phone recorder too
        assert c.get(path).status_code == 200


def test_the_owner_signs_in_through_a_tunnel(app, monkeypatch):
    tokens(monkeypatch)
    c = TestClient(app, headers=TUNNEL[0])
    assert c.get("/api/owner/A/mechanics", headers=OWNER).status_code == 200
    assert c.get("/api/docs/A-G1", headers=TECH).status_code == 200


def test_tokens_in_the_env_file_count(app, monkeypatch):
    monkeypatch.setattr("server.notify.env._dotenv", lambda: {"DHADKAN_OWNER_TOKEN": "from-file"})
    assert auth.demo_mode() is False
    assert ask(app, "GET", "/api/owner/A/mechanics", None) == 401
    assert ask(app, "GET", "/api/owner/A/mechanics", None, {"Authorization": "Bearer from-file"}) == 200


def test_the_demo_starter_sends_the_owner_token(monkeypatch):
    from server import demo

    seen = {}
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: seen.update(req.headers))
    monkeypatch.setenv("DHADKAN_OWNER_TOKEN", "own-123")
    demo._post("http://127.0.0.1:8600/api/replay", {"on": True})
    assert seen["Authorization"] == "Bearer own-123"
