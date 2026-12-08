"""The built-in WhatsApp link (tools/wa-web): sending from the owner's own number, and replies coming back."""

import json

import httpx
import pytest

from server import whatsapp as wa_send
from server.notify import whatsapp as wa
from tests.conftest import OWNER_A, ims_world, needs_ims

TO = "+91 98765-43210"


def service(calls, status=200):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if status != 200:
            return httpx.Response(status, json={"error": "nope"})
        return httpx.Response(200, json={"ok": True, "ids": ["3EB0A1", "3EB0A2"]})

    return httpx.Client(transport=httpx.MockTransport(handler), headers={"Authorization": "Bearer tok"})


def test_sends_text_with_numbered_choices_and_local_media(tmp_path):
    png = tmp_path / "s.png"
    png.write_bytes(b"\x89PNG...")
    calls: list[httpx.Request] = []
    w = wa.WaWeb(client=service(calls))
    res = w.send(TO, "लूम 4: बेयरिंग", [wa.Media(png, "image/png", "before | now")], lang="hi",
                 buttons=["मिस्त्री बुलाओ", "बाद में", "पूरी जानकारी"])  # fmt: skip
    assert calls[0].url == "http://127.0.0.1:8650/send"
    body = json.loads(calls[0].content)
    assert body["to"] == "919876543210"
    assert body["text"] == "लूम 4: बेयरिंग\n\n1. मिस्त्री बुलाओ\n2. बाद में\n3. पूरी जानकारी"
    assert body["media"] == [{"path": str(png), "mime": "image/png", "caption": "before | now"}]
    assert res == {"provider": "whatsapp_web", "ids": ["3EB0A1", "3EB0A2"]}


@pytest.mark.parametrize("status, error", [(503, ConnectionError), (429, ConnectionError), (400, ValueError)])
def test_not_linked_or_capped_is_retried_and_bad_numbers_are_not(status, error):
    with pytest.raises(error):
        wa.WaWeb(client=service([], status)).send(TO, "x", [])


def test_service_not_running_is_retried():
    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ConnectionError):
        wa.WaWeb(client=httpx.Client(transport=httpx.MockTransport(down))).send(TO, "x", [])


def test_chosen_by_whatsapp_provider_web(monkeypatch):
    monkeypatch.setenv("DHADKAN_DRY_RUN", "0")
    monkeypatch.setenv("WHATSAPP_PROVIDER", "web")
    monkeypatch.setenv("WA_TOKEN", "meta-token-ignored")
    monkeypatch.setenv("WA_PHONE_NUMBER_ID", "1")
    assert isinstance(wa.from_env()[0], wa.WaWeb)
    monkeypatch.setenv("DHADKAN_DRY_RUN", "1")
    assert isinstance(wa.from_env()[0], wa.DryRun)  # the dry run still wins


def test_parse_waweb():
    assert wa.parse_waweb({"from": "919876543210", "text": " 1 ", "id": "A"}) == [
        {"from": "+919876543210", "text": "1", "id": "A"}
    ]
    assert wa.parse_waweb({"from": "123", "text": "1"}) == []
    assert wa.parse_waweb({"from": "919876543210", "text": ""}) == []


def test_parse_waweb_voice_note():
    note = {
        "from": "919876543210",
        "audio": {"data": "T2dnUw==", "mime": "audio/ogg; codecs=opus"},
        "id": "V",
    }
    assert wa.parse_waweb(note) == [
        {
            "from": "+919876543210",
            "text": None,
            "id": "V",
            "audio": {"data": "T2dnUw==", "mime": "audio/ogg; codecs=opus"},
        }
    ]
    assert wa.parse_waweb({**note, "audio": {"data": "", "mime": "audio/ogg"}}) == []
    assert wa.parse_waweb({**note, "audio": {"data": "AAAA", "mime": "image/png"}}) == []  # audio only
    assert wa.parse_waweb({**note, "audio": {"data": "A" * (wa.WAWEB_AUDIO_B64_MAX + 1)}}) == []


def test_command_centre_sender_uses_the_link_and_falls_back_to_twilio(monkeypatch):
    for k in ("TWILIO_SID", "TWILIO_TOKEN", "TWILIO_WA_FROM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DHADKAN_DRY_RUN", "0")
    monkeypatch.setenv("WHATSAPP_PROVIDER", "web")
    sent = []
    monkeypatch.setattr(wa.WaWeb, "send", lambda self, to, text, media, **kw: sent.append((to, text)) or
                        {"provider": "whatsapp_web", "ids": ["X1"]})  # fmt: skip
    assert wa_send.send(TO, "hello") == {"sid": "X1", "status": "sent_web"}
    assert sent == [("whatsapp:+919876543210", "hello")]

    def broken(self, *a, **kw):
        raise ConnectionError("not linked")

    monkeypatch.setattr(wa.WaWeb, "send", broken)
    with pytest.raises(ConnectionError):  # no Twilio configured: the error surfaces (and is retried)
        wa_send.send(TO, "hello")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("WA_WEB_TOKEN", "link-secret")
    yield ims_world(tmp_path_factory.mktemp("waweb"), mp)
    mp.undo()


def reply(client, text, token="link-secret"):
    digits = "".join(c for c in OWNER_A if c.isdigit())
    return client.post("/webhooks/waweb", json={"from": digits, "text": text, "id": "m1"},
                       headers={"Authorization": f"Bearer {token}"})  # fmt: skip


@needs_ims
def test_reply_from_whatsapp_shows_on_the_website(world):
    _, client, _, _ = world
    assert reply(client, "1", token="wrong").status_code == 403
    handled = reply(client, "3").json()["handled"]
    assert handled[0]["choice"] == "details"
    handled = reply(client, "मिस्त्री बुलाओ").json()["handled"]
    assert handled[0]["choice"] == "book"
    card = next(
        a
        for a in client.get("/api/state").json()["alerts"]
        if a["machine"] == "A-G1" and a["kind"] == "alert"
    )
    assert card["choice"] == "book"  # what the alert card on the website reads


def test_tilde_never_strikes_through_amounts():
    # "~₹315-680 ... ~₹2,000" made WhatsApp cross out everything between the two ~
    calls: list[httpx.Request] = []
    wa.WaWeb(client=service(calls)).send(TO, "अभी ~₹315-680; टूटने पर ~₹2,000", [])
    assert json.loads(calls[0].content)["text"] == "अभी ≈₹315-680; टूटने पर ≈₹2,000"
    assert wa.text_payload(TO, "~₹1")["text"]["body"] == "≈₹1"
    assert wa.interactive_payload(TO, "~₹1", ["a"])["interactive"]["body"]["text"] == "≈₹1"


def _status(code: int, body: dict | None = None):
    def handler(req: httpx.Request) -> httpx.Response:
        if isinstance(body, Exception):
            raise body
        return httpx.Response(code, json=body or {})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "client, running, linked, hint",
    [
        (lambda: _status(200, {"ready": True, "me": "917892729176"}), True, True, None),
        (lambda: _status(200, {"ready": False}), True, False, "scan the QR"),
        (lambda: _status(401, {"error": "bad token"}), True, False, "WA_WEB_TOKEN"),
        (lambda: _status(0, httpx.ConnectError("refused")), False, False, "make wa-web"),  # type: ignore[arg-type]
    ],
)
def test_link_status_says_why_an_alert_would_only_queue(client, running, linked, hint):
    st = wa.WaWeb(client=client()).link()
    assert (st["running"], st["linked"]) == (running, linked)
    assert (st["hint"] is None) if hint is None else (hint in st["hint"])


def test_demo_mode_refuses_a_number_when_the_link_is_down(tmp_path, monkeypatch):
    """Entering a number with tools/wa-web stopped used to start the replay and leave the alert 'queued'
    with nothing on screen saying why. Now Demo mode says what to run before it starts."""
    from fastapi.testclient import TestClient

    from server import app as app_mod

    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    live = app.state.live
    live.alerts.notifier.wa = wa.WaWeb(client=_status(0, httpx.ConnectError("refused")))  # type: ignore[arg-type]
    c = TestClient(app)
    assert c.get("/api/state").json()["whatsapp"]["link"]["running"] is False
    r = c.post("/api/demo", json={"on": True, "to": TO})
    assert r.status_code == 409 and "make wa-web" in r.json()["detail"]


def test_queue_goes_out_as_soon_as_the_link_comes_up(tmp_path):
    """An alert queued while tools/wa-web was down is sent on the first tick after it links, not after backoff."""
    from fastapi.testclient import TestClient  # noqa: F401  (app import side effects match the other tests)

    from server import app as app_mod

    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    alerts = app.state.live.alerts
    state = {"up": False}
    sent: list[str] = []

    class Link:
        name = "whatsapp_web"

        def link(self):
            return {"running": state["up"], "linked": state["up"], "hint": None}

        def send(self, to, text, media, **kw):
            if not state["up"]:
                raise ConnectionError("down")
            sent.append(to)
            return {"provider": self.name, "ids": ["X"]}

    alerts.notifier.wa = Link()
    alerts.notifier.outbox.put("alert", {"alert_id": 0, "to": TO, "lang": "en", "body": "b", "media": [],
                                         "template": None, "buttons": None})  # fmt: skip
    alerts.notifier.outbox.flush(force=True)  # fails: link down, backs off
    assert not sent
    alerts.tick()
    assert not sent  # still down
    state["up"] = True
    alerts.tick()
    assert sent == [TO]


@needs_ims
def test_voice_note_from_whatsapp_reaches_the_voice_reply_path(world, monkeypatch):
    from server.owner_alerts import OwnerAlerts

    heard = []
    monkeypatch.setattr(
        OwnerAlerts, "on_audio", lambda self, phone, audio, mime="": heard.append((phone, audio, mime))
    )
    _, client, _, _ = world
    digits = "".join(c for c in OWNER_A if c.isdigit())
    r = client.post("/webhooks/waweb", json={"from": digits, "id": "v1", "audio": {"data": "T2dnUw==", "mime": "audio/ogg"}},
                    headers={"Authorization": "Bearer link-secret"})  # fmt: skip
    assert r.status_code == 200
    assert heard == [("+" + digits, b"OggS", "audio/ogg")]  # decoded and handed to speech-to-text
