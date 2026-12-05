"""Signed device ingest (server/devicekeys.py): unsigned, unknown, bad, stale or misdirected posts are refused
with 401 and store nothing; a good signature is accepted; the browser recorder's session key is bound to one
machine; with owner tokens configured only the owner can start the recorder (and so get a key)."""

import json
import time

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import devicekeys, ingest
from tests.conftest import TEST_DEVICE_KEY
from tools.sim_device import payload, vibration

T0 = 1_795_000_000.0


def raw_client(tmp_path) -> TestClient:
    app = FastAPI()
    app.include_router(ingest.router(tmp_path / "ingest.db"))
    return TestClient(app)


def post(c, path, obj, device="esp-1", key=TEST_DEVICE_KEY, now=None, tamper=None, drop=None):
    body = json.dumps(obj).encode()
    h = {"Content-Type": "application/json", **devicekeys.headers(device, key, body, now)}
    if tamper:
        body = tamper(body)
    for k in drop or ():
        h.pop(k)
    return c.post(path, content=body, headers=h)


def reading(seq=0, device="esp-1", machine="m"):
    return payload(device, seq, machine, vibration(seq, None), 1000, "vibration", ts=T0 + seq)


def registered(tmp_path):
    c = raw_client(tmp_path)
    assert post(c, "/api/ingest/register", {"machine": "m", "mtype": "motor", "ts": T0}).status_code == 200
    return c


def count(c):
    return len(c.get("/api/ingest/m").json()["readings"])


def test_a_signed_reading_is_accepted(tmp_path):
    c = registered(tmp_path)
    assert post(c, "/api/ingest/reading", reading()).status_code == 200
    assert count(c) == 1


def test_unsigned_posts_are_refused_and_nothing_is_stored(tmp_path):
    c = registered(tmp_path)
    assert c.post("/api/ingest/reading", json=reading()).status_code == 401
    for h in ("X-Dhadkan-Device", "X-Dhadkan-Ts", "X-Dhadkan-Sig"):
        assert post(c, "/api/ingest/reading", reading(), drop=[h]).status_code == 401
    assert c.post("/api/ingest/register", json={"machine": "x", "mtype": "motor"}).status_code == 401
    assert count(c) == 0


def test_bad_signature_unknown_device_and_tampered_body_are_refused(tmp_path):
    c = registered(tmp_path)
    assert post(c, "/api/ingest/reading", reading(), key="22" * 32).status_code == 401
    assert post(c, "/api/ingest/reading", reading(device="nobody"), device="nobody").status_code == 401
    assert (
        post(
            c, "/api/ingest/reading", reading(), tamper=lambda b: b.replace(b'"seq": 0', b'"seq": 9')
        ).status_code
        == 401
    )
    assert count(c) == 0


def test_a_stale_timestamp_is_refused(tmp_path):
    c = registered(tmp_path)
    old = time.time() - devicekeys.SKEW_S - 60
    assert post(c, "/api/ingest/reading", reading(), now=old).status_code == 401
    assert count(c) == 0


def test_a_device_cannot_sign_another_device_s_reading(tmp_path):
    c = registered(tmp_path)
    assert post(c, "/api/ingest/reading", reading(device="sim-device-1"), device="esp-1").status_code == 401


def test_a_replayed_body_inside_the_window_is_still_one_reading(tmp_path):
    c = registered(tmp_path)
    body = json.dumps(reading()).encode()
    h = {"Content-Type": "application/json", **devicekeys.headers("esp-1", TEST_DEVICE_KEY, body)}
    assert c.post("/api/ingest/reading", content=body, headers=h).status_code == 200
    assert c.post("/api/ingest/reading", content=body, headers=h).status_code == 200
    assert count(c) == 1


def test_a_session_key_works_only_for_its_machine_and_until_it_expires():
    keys = devicekeys.Keys()
    now = time.time()
    k = keys.issue("phone-9", "A-P1", now=now)["device_key"]
    body = b"{}"
    h = devicekeys.headers("phone-9", k, body, now)
    hdrs = {k2.lower(): v for k2, v in h.items()}
    assert keys.verify(hdrs, body, "A-P1", now=now) == "phone-9"
    for machine, t in (("A-P2", now), ("A-P1", now + devicekeys.SESSION_S + 1)):
        try:
            keys.verify({**hdrs, "x-dhadkan-ts": str(int(t))} if t != now else hdrs, body, machine, now=t)
        except Exception as e:  # HTTPException 401
            assert getattr(e, "status_code", None) == 401
        else:
            raise AssertionError(f"accepted for {machine} at {t}")


def test_with_owner_tokens_only_the_owner_starts_the_recorder(tmp_path, monkeypatch):
    from server import app as app_mod
    from server import auth

    monkeypatch.setenv("DHADKAN_OWNER_TOKEN", "owner-secret")
    monkeypatch.setenv("DHADKAN_VIEWER_TOKEN", "viewer-secret")
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    c = TestClient(app)
    body = {"machine": "A-P1", "device": "phone-1", "quick": True}
    assert c.post("/api/ingest/live/start", json=body).status_code in (401, 403)
    c.post("/api/cc/login", json={"token": "owner-secret"})
    got = c.post("/api/ingest/live/start", json=body)
    assert got.status_code == 200 and len(got.json()["device_key"]) == 64
    assert not auth.demo_mode()


def test_keys_from_env_ignore_malformed_entries(monkeypatch):
    monkeypatch.setenv("DHADKAN_DEVICE_KEYS", f"good:{'ab' * 32}, bad:zz, :{'cd' * 32}, nokey")
    assert set(devicekeys.configured()) == {"good"}
    assert np.isfinite(len(devicekeys.new_key()))
