"""The owner's phone as the sensor (server/phone.py): sticker tokens, the 3-check phone baseline, refusals (phone
moved, too short, a machine the recorder feeds), idempotent checks, the fan trial's counts, the daily reminder,
and the planner's re-record message carrying the check link.

The clips are synthetic (the same fan-like hum as tests/test_live_recorder.py; the "fault" adds a strong tone
and broadband noise): they test the plumbing, not detection quality. The real measurement is the fan trial
(/record/trial, tools/fan_trial.py, docs/FAN_TRIAL.md)."""

import time
from types import SimpleNamespace

import numpy as np
import pytest

from edge.config import MODELS, SR
from server import app as app_mod
from server import auth, phone, regional
from server.live_feed import PHONE_LABEL
from server.planner import tools as ptools
from tests.conftest import SignedClient
from tests.test_live_recorder import clip
from tests.test_rerecord import box, opened
from tests.test_rerecord import world as eval_world

pytestmark = pytest.mark.skipif(
    not (MODELS / "fan" / "model.tflite").exists(), reason="needs trained models (python -m edge.train)"
)
MID = "A-F1"
STILL = {"available": True, "rate_hz": 60.2, "n": 602, "rms": 0.02, "moved": False}


@pytest.fixture(autouse=True)
def no_tunnel(monkeypatch):
    """An ngrok tunnel running on the developer's computer must not leak into these tests."""
    monkeypatch.setattr(phone, "tunnel_url", lambda: None)


@pytest.fixture()
def world(tmp_path):
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    return app, SignedClient(app)


def session(c, device="phone-1", mid=MID, token=None):
    return c.post("/api/phone/session", json={"machine": mid, "device": device, "token": token})


def check(c, seq, b64, device="phone-1", mid=MID, motion=None, trial=None):
    ph = {"motion": motion or STILL, **({"trial": trial} if trial else {})}
    return c.post("/api/ingest/reading", json={"device": device, "seq": seq, "machine": mid, "kind": "audio", "sr": SR,
                                                "samples_b64": b64, "source": "live", "ts": time.time(),
                                                "phone": ph})  # fmt: skip


def learn(c, rng, device="phone-1", trial=None):
    assert session(c, device).status_code == 200
    return [check(c, i, clip(rng), device, trial=trial and {**trial, "n": i}).json() for i in range(1, 4)]


def test_the_sticker_token_opens_a_session_without_a_login(world, monkeypatch):
    app, c = world
    ph = app.state.brain.phone
    monkeypatch.setattr(auth, "demo_mode", lambda: False)  # tokens set: no demo login
    assert session(c).status_code == 401
    assert session(c, token="0" * 32).status_code == 401
    ok = session(c, token=ph.token(MID))
    assert ok.status_code == 200 and len(ok.json()["device_key"]) == 64
    assert session(c, mid="A-P1", token=ph.token(MID)).status_code == 401  # one sticker, one machine
    assert ph.token(MID) == ph.token(MID) and ph.token(MID) != ph.token("A-P1")
    # the token is in the URL fragment: a phone sends it to the API, never in the page request
    assert ph.link(MID, "https://x.example").endswith(f"/record?m={MID}#t={ph.token(MID)}")


def test_stickers_have_a_qr_per_machine(world):
    app, c = world
    out = c.get("/api/phone/stickers").json()
    assert len(out["stickers"]) == len(app.state.brain.c.machines)
    s = out["stickers"][0]
    assert s["qr_svg"].startswith("<svg") and "#t=" in s["url"] and out["public"] is False


def test_three_checks_are_the_normal_then_checks_are_scored(world):
    app, c = world
    rng = np.random.default_rng(3)
    outs = learn(c, rng)
    assert [o["checks"]["done"] for o in outs] == [1, 2, 3]
    assert [o["state"] for o in outs[:2]] == ["learning", "learning"] and outs[2]["state"] == "monitoring"
    assert all(o["risk"] is None and o["label"] == "LIVE (phone)" for o in outs)
    assert "accelerometer" in outs[0]["accel_note"] and "microphone" in outs[0]["accel_note"]
    st = app.state.brain.feed.status(MID)
    assert st["source"] == "phone" and st["label"] == PHONE_LABEL
    assert (
        app.state.brain.base.versions(MID)[0]["n_rows"] == 3 * phone.WINDOWS
    )  # learned from phone windows only
    ok = check(c, 4, clip(rng)).json()
    bad = check(c, 5, clip(rng, fault=True)).json()
    assert ok["risk"] is not None and len(ok["check"]["window_risks"]) == phone.WINDOWS
    assert bad["risk"] > ok["risk"] and bad["flagged"] and not ok["other_phone"]
    assert ok["check"]["motion"]["rate_hz"] == 60.2  # the measured rate is kept with the check
    rows = c.get(f"/api/phone/checks/{MID}").json()["checks"]
    assert [r["seq"] for r in rows] == [1, 2, 3, 4, 5]


def test_refusals_and_resends(world):
    app, c = world
    rng = np.random.default_rng(4)
    session(c)
    moved = check(c, 1, clip(rng), motion={**STILL, "moved": True})
    assert moved.status_code == 422 and "moved" in moved.json()["detail"]
    short = check(c, 2, clip(rng, seconds=4.0))
    assert short.status_code == 422 and "10 seconds" in short.json()["detail"]
    assert not app.state.brain.phone.is_phone(MID)  # nothing started from a refused check
    b64 = clip(rng)
    first = check(c, 3, b64).json()
    again = check(c, 3, b64).json()  # the phone resends after a lost reply
    assert not first["duplicate"] and again["duplicate"] and again["check"]["id"] == first["check"]["id"]
    assert len(c.get(f"/api/phone/checks/{MID}").json()["checks"]) == 1
    # a machine the live recorder feeds is not taken over by a phone
    c.post("/api/ingest/live/start", json={"machine": "A-P1", "device": "laptop", "quick": True})
    session(c, mid="A-P1")
    assert check(c, 9, clip(rng), mid="A-P1").status_code == 409


def test_another_phone_is_scored_but_marked(world):
    _, c = world
    rng = np.random.default_rng(5)
    learn(c, rng, "phone-1")
    session(c, "phone-2")
    out = check(c, 1, clip(rng), "phone-2").json()
    assert out["risk"] is not None and out["other_phone"]


def test_fan_trial_counts_only_what_was_recorded(world):
    _, c = world
    rng = np.random.default_rng(6)
    empty = c.get("/api/phone/trial/t1").json()
    assert empty["catch_rate"] is None and empty["false_alarms"] is None
    learn(c, rng, trial={"id": "t1", "phase": "learn"})
    for i in range(2):
        check(c, 10 + i, clip(rng), trial={"id": "t1", "phase": "healthy", "n": i})
        check(c, 20 + i, clip(rng, fault=True), trial={"id": "t1", "phase": "coin", "n": i})
    t = c.get("/api/phone/trial/t1").json()
    assert t["learn"] == 3 and t["healthy"]["n"] == 2 and t["coin"]["n"] == 2
    assert (
        t["catch_rate"] == f"{t['coin']['flagged']}/2" and t["false_alarms"] == f"{t['healthy']['flagged']}/2"
    )
    assert t["accel_rate_hz"] == [60]


def test_daily_reminder_once_a_day_for_flagged_phone_machines(world, monkeypatch):
    app, c = world
    b = app.state.brain
    rng = np.random.default_rng(7)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://shed.example")
    monkeypatch.setenv("DHADKAN_REMINDER_HOUR", "9")
    assert b.phone.reminder("https://shed.example") == []  # no phone-checked machine yet
    learn(c, rng)
    b.health[MID] = {**b.health[MID], "urgency": "inspect"}
    b.health["A-P1"] = {**b.health.get("A-P1", {}), "urgency": "inspect"}  # simulated: never a real reminder
    msgs = c.get("/api/phone/reminder").json()["messages"]
    assert [m["machines"] for m in msgs] == [[MID]]
    assert f"https://shed.example/record?m={MID}#t=" in msgs[0]["body"]
    morning = time.mktime((2026, 12, 7, 8, 0, 0, 0, 0, -1))
    assert b.phone.tick(morning) == []  # before the hour
    sent = b.phone.tick(morning + 2 * 3600)
    assert len(sent) == 1 and sent[0]["status"]
    assert b.phone.tick(morning + 3 * 3600) == []  # once a day
    assert len(b.phone.tick(morning + 26 * 3600)) == 1  # the next day again


def test_reminder_and_link_texts_cover_every_language():
    for code in regional.codes():
        assert phone.REMIND[code] and phone.OPEN_LINK[code]


def test_rerecord_message_carries_the_check_link(tmp_path, monkeypatch):
    w = eval_world(tmp_path)
    cid = opened(w)
    stub = SimpleNamespace(b=SimpleNamespace(c=SimpleNamespace(machines={"C-G1": {}})),
                           link=lambda mid, base: f"{base}/record?m={mid}#t=abc")  # fmt: skip
    monkeypatch.setattr(phone, "ACTIVE", stub)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://shed.example")
    out = box(w).dispatch("request_rerecord", {"case_id": cid, "reason": "low confidence", "when": "now"})
    assert out["phone_link"] and "https://shed.example/record?m=C-G1#t=abc" in out["text"]
    assert phone.OPEN_LINK["hi_latn"] in out["text"]
    assert ptools.MEASURE["audio"]["hi_latn"].split("{m}")[0] in out["text"]


def test_no_link_without_a_public_url(monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert phone.link_for("A-F1") is None  # a phone cannot open 127.0.0.1


def test_a_phone_check_reaches_the_planner_on_an_open_case(world):
    app, c = world
    b = app.state.brain
    rng = np.random.default_rng(8)
    learn(c, rng)
    b.health[MID] = {**b.assess(MID), "urgency": "inspect", "confidence": "high"}
    case = b.agent.observe(MID, b.health[MID])
    assert case and b.store.open_case(MID)
    check(c, 4, clip(rng, fault=True))
    evs = [e for e in b.store.events(limit=500) if e["type"] == "owner_voice_note"]
    assert evs and evs[-1]["payload"]["channel"] == "phone_check" and evs[-1]["source"] == "phone"


def test_fan_trial_file_is_blank_until_run_and_filled_from_checks_only(world, tmp_path):
    from edge.config import ROOT
    from tools import fan_trial

    committed = (ROOT / "docs" / "FAN_TRIAL.md").read_text(encoding="utf-8")
    assert "**Catch rate** (coin checks flagged) | **_not run yet_**" in committed  # no invented numbers
    _, c = world
    rng = np.random.default_rng(9)
    learn(c, rng, trial={"id": "t2", "phase": "learn"})
    check(c, 30, clip(rng), trial={"id": "t2", "phase": "healthy", "n": 0})
    rows = fan_trial.load(tmp_path / "brain_maint.db", None)
    s = phone.summarise_trial("t2", rows)
    md = fan_trial.render(s, "test")
    assert s["coin"]["n"] == 0 and "**Catch rate** (coin checks flagged) | **_not run yet_**" in md
    assert f"| **False alarms** (healthy checks flagged) | **{s['false_alarms']}** |" in md


def test_every_check_says_in_plain_words_what_it_found(world):
    _, c = world
    rng = np.random.default_rng(9)
    outs = learn(c, rng)
    assert [o["verdict"]["kind"] for o in outs] == ["learning"] * 3  # the 3rd check completes the normal
    assert outs[2]["verdict"]["left"] == 0
    first = outs[0]["verdict"]
    assert first["left"] == 2 and "1 of 3 recordings saved" in first["text"]  # honest about baseline learning
    assert "सीख" in outs[0]["verdict_hi"]["text"]
    ok = check(c, 4, clip(rng)).json()["verdict"]
    unsure = check(c, 5, clip(rng, fault=True)).json()["verdict"]
    bad = check(c, 6, clip(rng, fault=True)).json()["verdict"]
    assert ok["kind"] == "normal" and "sounds normal" in ok["text"]
    # one flagged check is "not sure yet": lift the phone, put it back, check again; two in a row is "sounds off"
    assert unsure["kind"] == "confirm" and "same spot" in unsure["text"]
    assert bad["kind"] == "off" and "sounds off" in bad["text"] and "mechanic" in bad["text"]
    # why, in numbers: the band that moved (dB against this machine's normal), the detector, the classifier
    assert bad["why"]["risk"] == bad["risk"] and "detector" in bad["why_text"]
    if bad["change"]:
        assert bad["change"]["db"] is not None and "Hz" in bad["why_text"] and " dB" in bad["why_text"]
    if bad["likely"]:  # a guess from the changed band, named from server/faults.yaml, said to be a guess
        assert "not confirmed" in bad["text"] and set(bad["likely"]) <= set(phone.diagnosis.load()["faults"])


def test_the_verdict_goes_to_whatsapp_in_the_chosen_language(world):
    app, c = world
    rng = np.random.default_rng(10)
    assert c.post("/api/phone/alert-to", json={"to": "+91 90000 00001", "lang": "ta"}).json()["set_here"]
    assert c.post("/api/phone/alert-to", json={"to": "+91 9", "lang": "xx"}).status_code == 422
    outs = learn(c, rng)
    sent = [o["whatsapp"] for o in outs]
    assert all(s and s["to"] == "+91 90000 00001" and s["lang"] == "ta" for s in sent)
    assert "LIVE (phone)" in sent[0]["body"] and "கற்றுக்கொள்கிறோம்" in sent[0]["body"]
    check(c, 5, clip(rng, fault=True))  # the first flagged check: "not sure yet, check once more"
    bad = check(c, 6, clip(rng, fault=True)).json()
    assert bad["flagged"] and "சரியில்லை" in bad["whatsapp"]["body"]
    rows = app.state.brain.live.alerts.notifier.db.execute(
        "SELECT kind, lang FROM alerts WHERE kind IN ('phone_check', 'alert')").fetchall()  # fmt: skip
    assert [r[0] for r in rows] == ["phone_check"] * 4 + ["alert"] and {r[1] for r in rows} == {"ta"}


def test_without_a_number_only_a_check_that_sounds_off_is_sent(world):
    _, c = world
    rng = np.random.default_rng(11)
    outs = learn(c, rng)
    assert all(o["whatsapp"] is None for o in outs)
    assert check(c, 4, clip(rng)).json()["whatsapp"] is None
    assert check(c, 5, clip(rng, fault=True)).json()["whatsapp"] is None  # not sure yet: nothing sent
    bad = check(c, 6, clip(rng, fault=True)).json()
    assert bad["whatsapp"] is not None  # to the owner on file (or logged as no_contact)


def test_record_with_phone_panel_gives_the_https_link_and_qr(world, monkeypatch):
    _, c = world
    none = c.get("/api/phone/link").json()
    assert none["url"] is None and none["qr_svg"] is None and "tunnel" in none["how"]
    monkeypatch.setattr(phone, "tunnel_url", lambda: "https://abc.ngrok-free.dev")
    got = c.get(f"/api/phone/link?machine={MID}").json()
    assert got["https"] and got["url"].startswith(f"https://abc.ngrok-free.dev/?panel=record&rm={MID}#t=")
    assert got["qr_svg"].startswith("<svg") and got["machine"] == MID and got["machines"]


def test_phone_verdict_texts_cover_every_language():
    for table in (
        phone.SAY_OK,
        phone.SAY_OFF,
        phone.SAY_LIKELY,
        phone.SAY_LEARNING,
        phone.SHOW_MECHANIC,
        phone.SAY_MECHANIC,
    ):
        for code in phone.diagnosis.LANGS:
            assert table[code]
    assert phone.SAY_OK["ta"] != phone.SAY_OK["en"] and phone.SAY_OK["ur"] != phone.SAY_OK["hi"]
    for code in phone.diagnosis.LANGS:
        phone.SAY_LEARNING[code].format(m="x", done=1, target=3)
        phone.SAY_LIKELY[code].format(fault="y")


def test_a_phone_alone_runs_a_check_on_the_public_website(tmp_path, monkeypatch):
    """The hosted site (server/public.py): a phone visitor learns, gets a verdict, and the QR is the site's own
    https address. No tunnel, no computer of the owner's; WhatsApp stays off there (it runs on the owner's computer).
    """
    monkeypatch.setenv("DHADKAN_PUBLIC", "1")
    for role in ("OWNER", "TECH", "VIEWER"):
        monkeypatch.delenv(f"DHADKAN_{role}_TOKEN", raising=False)
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    c = SignedClient(app)
    c.headers.update(
        {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https", "Host": "dhadkan.onrender.com"}
    )
    rng = np.random.default_rng(21)
    link = c.get(f"/api/phone/link?machine={MID}").json()
    assert link["site_public"] and link["how"] is None and link["qr_svg"].startswith("<svg")
    assert link["url"].startswith(f"https://dhadkan.onrender.com/?panel=record&rm={MID}#t=")
    assert c.post("/api/phone/alert-to", json={"to": "+91 90000 00001"}).status_code == 503
    outs = learn(c, rng)
    assert [o["checks"]["done"] for o in outs] == [1, 2, 3] and all("whatsapp" not in o for o in outs)
    first = check(c, 4, clip(rng, fault=True)).json()
    assert first["flagged"] and first["verdict"]["kind"] == "confirm"
    bad = check(c, 5, clip(rng, fault=True)).json()
    assert bad["flagged"] and bad["verdict"]["kind"] == "off" and "whatsapp" not in bad


def test_send_on_whatsapp_sends_the_latest_check_with_the_machines_health(world):
    """The panel's number box and Send: the latest check's verdict, why and health go to that number, in that
    language, separate from Demo mode. Before any check there is nothing to send."""
    app, c = world
    rng = np.random.default_rng(31)
    assert c.post("/api/phone/send", json={"machine": MID, "to": "+91 98765 43210"}).status_code == 409
    learn(c, rng)
    check(c, 4, clip(rng, fault=True))
    bad = check(c, 5, clip(rng, fault=True)).json()
    assert bad["flagged"] and bad["health"]["status"]
    got = c.post("/api/phone/send", json={"machine": MID, "to": "+91 98765 43210", "lang": "en"}).json()[
        "sent"
    ]
    assert got["to"] == "+91 98765 43210" and got["lang"] == "en"
    assert "sounds off" in got["body"] and "Machine health:" in got["body"] and "alarm" in got["body"]
    hi = c.post("/api/phone/send", json={"machine": MID, "to": "+91 98765 43210", "lang": "hi"}).json()[
        "sent"
    ]
    assert "मशीन की सेहत" in hi["body"]
    # the same package as Demo mode: diagnosis text, before/now clip + picture, buttons, a logged question
    assert got["kind"] == "alert" and got["media"] == ["audio/ogg", "image/png"] and got["buttons"]
    assert "Reply 1" in got["body"] and got["message_id"]
    ta = c.post("/api/phone/send", json={"machine": MID, "to": "+91 98765 43210", "lang": "ta"}).json()[
        "sent"
    ]
    assert ta["lang"] == "ta" and any("\u0b80" <= ch <= "\u0bff" for ch in ta["body"])  # Tamil script
    alerts = app.state.live.alerts
    assert alerts.on_reply("+919876543210", "1")["choice"] == "book"  # "1" books through the owner's yes
    assert any(e["kind"] == "repair_loop_started" for e in app.state.live.events)
    assert "6205" in alerts.details(MID, "en")
    assert c.post("/api/phone/send", json={"machine": MID, "to": "12345"}).status_code == 422
    # the box is seeded from the number on file, stored as "whatsapp:+91...": that form sends too, to that number
    wa = c.post("/api/phone/send", json={"machine": MID, "to": "whatsapp:+91 91234 56789", "lang": "en"})
    assert wa.status_code == 200 and wa.json()["sent"]["to"] == "+91 91234 56789"
    assert c.get(f"/api/phone/checks/{MID}").json()["health"]["status"] == bad["health"]["status"]


def test_a_normal_check_sends_its_verdict_clip_and_picture_without_booking_buttons(world):
    _, c = world
    rng = np.random.default_rng(33)
    learn(c, rng)
    ok = check(c, 4, clip(rng)).json()
    assert ok["verdict"]["kind"] == "normal"
    got = c.post("/api/phone/send", json={"machine": MID, "to": "+91 98765 43210", "lang": "en"}).json()[
        "sent"
    ]
    assert got["kind"] == "phone_check" and not got["buttons"] and got["message_id"] is None
    assert got["media"] == ["audio/ogg", "image/png"] and "sounds normal" in got["body"]


def test_after_a_check_demo_modes_number_is_not_messaged(world):
    """Demo mode's typed number is for the demo; a phone check only goes to the number set on the panel."""
    app, c = world
    rng = np.random.default_rng(32)
    for mid in app.state.live.c.machines:
        app.state.live.alerts.contact_override[mid] = "+919800000002"
    outs = learn(c, rng)
    assert all(o["whatsapp"] is None for o in outs)


def test_a_phone_without_the_owner_code_sends_only_the_recording_it_just_made(tmp_path, monkeypatch):
    """Owner code set on the Mac: a friend's phone through the tunnel can record, and send that one result on
    WhatsApp, signed with its own session key, within 15 minutes, at most 5 times an hour. Unsigned, another
    phone's recording, or an old one: refused."""
    import json as _json

    from server import devicekeys

    monkeypatch.delenv("DHADKAN_PUBLIC", raising=False)
    for role in ("OWNER", "TECH", "VIEWER"):
        monkeypatch.delenv(f"DHADKAN_{role}_TOKEN", raising=False)
    monkeypatch.setenv("DHADKAN_OWNER_CODE", "mac-code-5")
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    c = SignedClient(app)
    tunnel = {"X-Forwarded-For": "203.0.113.9", "Host": "graduate-panorama-purple.ngrok-free.dev"}
    rng = np.random.default_rng(41)
    assert (
        c.post("/api/phone/session", json={"machine": MID, "device": "friend"}, headers=tunnel).status_code
        == 200
    )
    for i in range(1, 6):
        assert check(c, i, clip(rng, fault=i >= 4), device="friend").status_code == 200

    def send(device, headers=tunnel, sign=True):
        body = _json.dumps({"machine": MID, "to": "+91 98765 43210", "lang": "en"}).encode()
        key = devicekeys.KEYS.session(device)
        h = {
            "Content-Type": "application/json",
            **headers,
            **(devicekeys.headers(device, key, body) if sign else {}),
        }
        return c.post("/api/phone/send", content=body, headers=h)

    assert send("friend", sign=False).status_code == 401  # no signature: the owner code prompt, as before
    assert (
        c.post("/api/phone/session", json={"machine": MID, "device": "other"}, headers=tunnel).status_code
        == 200
    )
    assert send("other").status_code == 403  # not the phone that recorded it
    ok = send("friend")
    assert ok.status_code == 200 and ok.json()["sent"]["kind"] == "alert"
    for _ in range(phone.SEND_PER_HOUR - 1):
        assert send("friend").status_code == 200
    assert send("friend").status_code == 429
    monkeypatch.setattr(phone, "SEND_WINDOW_S", -1)
    assert send("other").status_code == 403
    # the papers, the every-check number and bookings stay owner-only
    assert c.post("/api/phone/alert-to", json={"to": "+91 90000 00001"}, headers=tunnel).status_code == 401


def test_a_change_in_every_band_alike_is_named_as_maybe_position_or_shed():
    """The phone put down further away, or the shed got louder: every band moves by about the same dB. The first
    time it is "not sure yet" and says so; if it stays after the phone is put back, "sounds off" with a caveat.
    """
    for d in (6.0, -6.0):
        v = phone.verdict("Pump 1", "pump", 2.5, True, 3, 3, None, "en", band_db=[d] * 64, confirmed=False)
        assert v["kind"] == "confirm" and v["even_change"] and "position" in v["text"]
        v2 = phone.verdict("Pump 1", "pump", 2.5, True, 3, 3, None, "en", band_db=[d] * 64, confirmed=True)
        assert v2["kind"] == "off" and v2["even_change"] and "quiet" in v2["text"]
    one_band = [0.0] * 64
    one_band[40:46] = [12.0] * 6
    v = phone.verdict("Pump 1", "pump", 2.5, True, 3, 3, None, "en", band_db=one_band, confirmed=False)
    assert v["kind"] == "confirm" and not v["even_change"]
    v = phone.verdict("Pump 1", "pump", 2.5, True, 3, 3, None, "en", band_db=one_band, confirmed=True)
    assert v["kind"] == "off" and not v["even_change"]
    for code in phone.diagnosis.LANGS:
        assert phone.SAY_CONFIRM[code].format(m="x") and phone.SAY_NOISE[code] and phone.SAY_REPLACE[code]
        assert phone.SAY_EVEN_TWICE[code]
