"""The public website (server/public.py, docs/HOSTING.md): visitors come through the host's proxy, so they read
the demo and decide nothing; voice uploads are off; the demo restarts itself on a timer."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from server import public
from tests.test_auth import OWNER_ONLY, STAFF

# what Render's proxy adds to every request
PROXY = {"X-Forwarded-For": "203.0.113.9", "Host": "dhadkan.onrender.com"}


@pytest.fixture
def site(tmp_path, monkeypatch):
    from server import app as app_mod

    monkeypatch.setenv("DHADKAN_PUBLIC", "1")
    for role in ("OWNER", "TECH", "VIEWER"):
        monkeypatch.delenv(f"DHADKAN_{role}_TOKEN", raising=False)
    return app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)


def test_switch_and_reset_minutes(monkeypatch):
    monkeypatch.delenv("DHADKAN_PUBLIC", raising=False)
    assert not public.on() and public.info() == {"public": False, "reset_min": None}
    monkeypatch.setenv("DHADKAN_PUBLIC", "1")
    monkeypatch.setenv("DHADKAN_PUBLIC_RESET_MIN", "nonsense")
    assert public.on() and public.reset_minutes() == public.DEFAULT_RESET_MIN
    monkeypatch.setenv("DHADKAN_PUBLIC_RESET_MIN", "-3")
    assert public.reset_minutes() == 0


def test_meta_says_it_is_the_public_demo(site):
    site_info = TestClient(site).get("/api/meta", headers=PROXY).json()["site"]
    assert site_info == {"public": True, "reset_min": public.DEFAULT_RESET_MIN}


def test_visitors_are_read_only_viewers(site):
    c = TestClient(site)
    assert c.get("/api/cc/me", headers=PROXY).json()["role"] == "viewer"
    for how, path, body in OWNER_ONLY + STAFF:
        assert c.request(how, path, json=body, headers=PROXY).status_code == 403, path


@pytest.mark.parametrize("path", ["/api/agent/voice", "/api/voice/try"])
def test_voice_uploads_are_off(site, path):
    r = TestClient(site).post(path, content=b"RIFF0000", headers=PROXY)
    assert r.status_code == 503 and "own computer" in r.json()["detail"]


def test_the_demo_restarts_itself(tmp_path, monkeypatch):
    from server import app as app_mod

    monkeypatch.setenv("DHADKAN_PUBLIC", "1")
    monkeypatch.setenv("DHADKAN_PUBLIC_RESET_MIN", "0.0005")  # 30 ms
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    started: list[str | None] = []

    async def fake_demo(self, to, lang):
        started.append(lang)

    monkeypatch.setattr(app_mod.Live, "run_ims_demo", fake_demo)

    async def run():
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0.2)

    asyncio.run(run())
    assert started and set(started) == {"hi_latn"}


def test_the_sites_owner_drives_everything_with_their_code(site, monkeypatch):
    """DHADKAN_PUBLIC_OWNER_KEY: the site's owner types the code once on a phone and may press every button;
    a visitor without it is asked for the code (401) and, with a wrong one, stays a viewer."""
    monkeypatch.setenv("DHADKAN_PUBLIC_OWNER_KEY", "owner-code-9")
    visitor, owner = TestClient(site), TestClient(site)
    how, path, body = OWNER_ONLY[0]
    assert visitor.request(how, path, json=body, headers=PROXY).status_code == 401
    assert visitor.post("/api/cc/login", json={"token": "wrong"}, headers=PROXY).status_code == 401
    assert visitor.get("/api/cc/me", headers=PROXY).json()["role"] == "viewer"
    assert (
        owner.post("/api/cc/login", json={"token": "owner-code-9"}, headers=PROXY).json()["role"] == "owner"
    )
    assert owner.get("/api/cc/me", headers=PROXY).json()["role"] == "owner"
    assert owner.request(how, path, json=body, headers=PROXY).status_code not in (401, 403)
    assert visitor.request(how, path, json=body, headers=PROXY).status_code == 401


def test_the_owner_code_counts_only_on_the_public_site(monkeypatch):
    from server import auth

    monkeypatch.delenv("DHADKAN_PUBLIC", raising=False)
    monkeypatch.setenv("DHADKAN_PUBLIC_OWNER_KEY", "owner-code-9")
    assert auth.public_owner_key() is None and auth.role_for_token("owner-code-9") is None


def test_owner_code_lets_the_owners_phone_drive_the_app_through_a_tunnel(tmp_path, monkeypatch):
    """DHADKAN_OWNER_CODE on the owner's own computer: the phone comes in through ngrok (a viewer by default),
    types the code once and is the owner, so Granite, WhatsApp and voice work from the phone like on the laptop.
    """
    from server import app as app_mod

    monkeypatch.delenv("DHADKAN_PUBLIC", raising=False)
    for role in ("OWNER", "TECH", "VIEWER"):
        monkeypatch.delenv(f"DHADKAN_{role}_TOKEN", raising=False)
    monkeypatch.setenv("DHADKAN_OWNER_CODE", "mac-code-4")
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    tunnel = {"X-Forwarded-For": "203.0.113.9", "Host": "graduate-panorama-purple.ngrok-free.dev"}
    phone, stranger = TestClient(app), TestClient(app)
    how, path, body = OWNER_ONLY[0]
    assert stranger.request(how, path, json=body, headers=tunnel).status_code == 401
    assert phone.post("/api/cc/login", json={"token": "mac-code-4"}, headers=tunnel).json()["role"] == "owner"
    assert phone.request(how, path, json=body, headers=tunnel).status_code not in (401, 403)
    assert stranger.get("/api/cc/me", headers=tunnel).json()["role"] == "viewer"
    assert TestClient(app).get("/api/cc/me").json()["role"] == "owner"  # the laptop itself: unchanged
