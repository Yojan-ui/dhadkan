"""The WhatsApp QR page for a server with no terminal (server/walink.py): owner only, draws the QR, says linked."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import auth, walink

for_tunnel = {"X-Forwarded-For": "1.2.3.4"}


def fake_link(qr: str | None, ready: bool, me: str | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer tok"
        if request.url.path == "/qr":
            return httpx.Response(200, json={"ready": ready, "qr": qr})
        return httpx.Response(200, json={"ready": ready, "me": me})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def web_link(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("DHADKAN_OWNER_TOKEN", "DHADKAN_TECH_TOKEN", "DHADKAN_VIEWER_TOKEN", "DHADKAN_PUBLIC"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WHATSAPP_PROVIDER", "web")
    monkeypatch.setenv("WA_WEB_TOKEN", "tok")


def test_draws_the_qr_while_whatsapp_waits(web_link: None) -> None:
    st = walink.status(fake_link("2@abc,def,ghi", ready=False))
    assert st["running"] and not st["ready"]
    assert st["svg"].startswith("<svg")


def test_says_linked_once_scanned(web_link: None) -> None:
    st = walink.status(fake_link(None, ready=True, me="919800000000"))
    assert st == {"running": True, "ready": True, "me": "919800000000", "svg": None, "hint": None}


def test_link_not_running(web_link: None) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    st = walink.status(httpx.Client(transport=httpx.MockTransport(down)))
    assert not st["running"] and st["svg"] is None and st["hint"]


def test_off_unless_the_built_in_link_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WHATSAPP_PROVIDER", "twilio")
    assert walink.status(fake_link("x", ready=False))["svg"] is None


def test_only_the_owner_sees_the_qr(web_link: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever scans makes their number the sender, so a visitor through the host's proxy gets nothing."""
    monkeypatch.setenv("DHADKAN_OWNER_CODE", "abc123")
    monkeypatch.setattr(walink, "status", lambda: {"svg": "<svg/>"})
    app = FastAPI()
    app.include_router(walink.router())

    @app.post("/api/cc/login")
    def login(body: dict[str, str]) -> dict[str, str]:  # the real one is server/cc_api.py
        from fastapi.responses import JSONResponse

        r = JSONResponse({"role": "owner"})
        if auth.role_for_token(body["token"]) == "owner":
            r.set_cookie(auth.COOKIE, auth.session("owner"))
        return r  # type: ignore[return-value]

    web = TestClient(app, base_url="https://dhadkan.example")
    assert web.get("/whatsapp/link", headers=for_tunnel).status_code == 200  # the page itself shows no QR
    assert web.get("/api/wa-web/link", headers=for_tunnel).status_code in (401, 403)
    web.post("/api/cc/login", json={"token": "abc123"}, headers=for_tunnel)
    assert web.get("/api/wa-web/link", headers=for_tunnel).json() == {"svg": "<svg/>"}
