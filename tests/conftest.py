"""Shared fixtures: a live server that has replayed the real NASA IMS bearing failure (Demo mode).

The alert, WhatsApp, diagnosis and booking paths are exercised on Loom 4 (A-G1, Shed A), which replays NASA IMS
test 2 bearing 1. That machine deterministically crosses its alarm on real data. The MIMII/DCASE
units the scripted story replays do not: on the official DCASE test split the model cannot separate
fan id_00's faults (docs/RESULTS.md), so tests must not depend on them alarming.
"""

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import server.notify.env as _env
from edge.config import MODELS, RAW
from server import auth

# Tests never call a real model, even when a developer's Ollama is running: the planner and the
# owner agent run their rules; LLM paths are tested with scripted mock clients (tests/test_planner_core.py).
# `.\dev.ps1 eval-agent` is the live run.
os.environ["DHADKAN_LLM"] = "0"
# no partner-agent (A2A) calls on alarms unless a test turns them on (tests/test_a2a.py)
os.environ["DHADKAN_A2A_PREFETCH"] = "0"
# no voice notes unless a test turns them on with a fake engine (tests/test_voice.py): no models load in CI
os.environ["DHADKAN_VOICE"] = "0"
os.environ["DHADKAN_STT_WHISPER"] = "1"  # the same engines on every test machine, whatever its memory
os.environ["DHADKAN_STT_INDIC"] = "0"  # no IndicConformer download in tests (server/stt.py)

# Tests never read the real .env (it may hold live Twilio / Anthropic keys) and never send anything.
_env._dotenv = dict  # type: ignore[assignment]
os.environ["DHADKAN_DRY_RUN"] = "1"

# the test client counts as a browser on this computer (the demo owner) unless a test says otherwise
auth.LOCAL_CLIENTS.add("testclient")
auth.LOCAL_HOSTS.add("testserver")

# device keys for the tests' simulated devices (server/devicekeys.py): every ingest POST is signed
TEST_DEVICE_KEY = "11" * 32
os.environ["DHADKAN_DEVICE_KEYS"] = ",".join(
    f"{d}:{TEST_DEVICE_KEY}" for d in ("esp-1", "sim-device-1", "test-device")
)


class SignedClient(TestClient):
    """A TestClient whose posts to /api/ingest/register and /api/ingest/reading are signed like a device's:
    the browser recorder's session key when /api/ingest/live/start issued one, else the test device key."""

    def post(self, url: Any, *args: Any, json: Any = None, headers: Any = None, **kw: Any) -> Any:  # type: ignore[override]
        if (
            str(url) in ("/api/ingest/register", "/api/ingest/reading")
            and json is not None
            and "content" not in kw
        ):
            import json as _json

            from server import devicekeys

            body = _json.dumps(json).encode()
            dev = str(json.get("device") or "test-device")
            key = devicekeys.KEYS.session(dev) or TEST_DEVICE_KEY
            h = {"Content-Type": "application/json", **devicekeys.headers(dev, key, body), **(headers or {})}
            return super().post(url, *args, content=body, headers=h, **kw)
        return super().post(url, *args, json=json, headers=headers, **kw)


OWNER_A, SUPERVISOR_A = "+91 90000 11111", "+91 90000 22222"
# a coarser replay than the UI's (~110 readings); the alarm still comes from the real curve
TEST_READINGS = 40

needs_ims = pytest.mark.skipif(
    not (MODELS / "ims_replay.json").exists() or not (MODELS / "ims_demo_pack.npz").exists(),
    reason="needs edge/models/ims_replay.json and ims_demo_pack.npz (python -m edge.ims)",
)

# The MIMII/DCASE clips the simulated machines play live in data/raw (several GB, not in git). Without them
# those machines send no readings, so tests that step them and expect readings skip instead of failing.
needs_recordings = pytest.mark.skipif(
    next(RAW.rglob("*.wav"), None) is None if RAW.exists() else True,
    reason="needs the MIMII recordings in data/raw (.\\dev.ps1 demo-data)",
)


class Recorder:
    """A WhatsApp provider that records instead of sending."""

    name = "whatsapp_meta"

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send(self, to: str, text: str, media: list[Any], lang: str = "en", **kw: Any) -> dict[str, Any]:
        self.sent.append({"to": to, "text": text, "media": [m.mime for m in media], "lang": lang})
        return {"provider": self.name, "ids": [f"wamid.{len(self.sent)}"]}


def ims_world(d: Path, mp: pytest.MonkeyPatch, to: str | None = None, lang: str | None = None):
    """Run Demo mode to the end at full speed. Returns (app, client, live, recorder)."""
    from server import app as app_mod
    from server import imsdemo
    from server.owner_alerts import OwnerAlerts

    for k in ("WA_TOKEN", "WA_PHONE_NUMBER_ID", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_SID", "TWILIO_TOKEN",
              "TWILIO_WA_FROM", "ANTHROPIC_API_KEY"):  # fmt: skip
        mp.delenv(k, raising=False)
    mp.setenv("DHADKAN_PHONE_A", OWNER_A)
    mp.setenv("DHADKAN_SUPERVISOR_A", SUPERVISOR_A)
    mp.setenv("WA_APP_SECRET", "test-secret")
    mp.setenv("WA_VERIFY_TOKEN", "verify-me")
    mp.setattr(imsdemo, "READINGS", TEST_READINGS)
    app = app_mod.create_app(d / "node.db", d / "registry.db", stream=False)
    live = app.state.live
    rec = Recorder()
    live.alerts = OwnerAlerts(live, d / "node.db", providers=(rec, rec))
    asyncio.run(live.run_ims_demo(to, lang, tick_s=0))
    return app, TestClient(app), live, rec
