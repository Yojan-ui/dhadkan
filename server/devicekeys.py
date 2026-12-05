"""Signed device readings: every POST to /api/ingest/register and /api/ingest/reading carries an HMAC.

Headers (all three required):
    X-Dhadkan-Device  the device id (it must match the body's "device" on a reading)
    X-Dhadkan-Ts      unix seconds when it was signed (refused if more than SKEW_S away from the server's clock)
    X-Dhadkan-Sig     hex HMAC-SHA256(key, ts + "\\n" + raw body)

Keys:
  * a device's own key: DHADKAN_DEVICE_KEYS=esp-1:<hex>,sim-device-1:<hex> in .env (make device-key NAME=esp-1)
  * the browser recorder (?view=record) cannot keep a secret, so /api/ingest/live/start gives it a session key
    for one machine, held in memory here for SESSION_S and never written to disk.

A body replayed inside the time window is still one reading (device:seq is idempotent in the stores); outside
it the timestamp is refused. Unsigned, unknown device, bad signature, stale time: 401, and nothing is stored.
"""

import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

from fastapi import HTTPException

from .notify import env

SKEW_S = 300
SESSION_S = 12 * 3600
H_DEVICE, H_TS, H_SIG = "x-dhadkan-device", "x-dhadkan-ts", "x-dhadkan-sig"


def sign(key: bytes, ts: str, body: bytes) -> str:
    return hmac.new(key, ts.encode() + b"\n" + body, hashlib.sha256).hexdigest()


def headers(device: str, key: bytes | str, body: bytes, now: float | None = None) -> dict[str, str]:
    """What a device sends (tools/sim_device.py, the tests; the ESP32 sketch does the same in C)."""
    k = bytes.fromhex(key) if isinstance(key, str) else key
    ts = str(int(now if now is not None else time.time()))
    return {"X-Dhadkan-Device": device, "X-Dhadkan-Ts": ts, "X-Dhadkan-Sig": sign(k, ts, body)}


def new_key() -> str:
    return secrets.token_hex(32)


def configured() -> dict[str, bytes]:
    """Device keys from .env (read on each call, so a key added to .env works without a restart)."""
    out: dict[str, bytes] = {}
    for part in (env.get("DHADKAN_DEVICE_KEYS") or "").split(","):
        dev, _, hexkey = part.strip().partition(":")
        if dev and hexkey:
            try:
                out[dev] = bytes.fromhex(hexkey.strip())
            except ValueError:
                continue  # a malformed key never matches
    return out


class Keys:
    def __init__(self) -> None:
        self._sessions: dict[str, tuple[bytes, str, float]] = {}  # device -> (key, machine, expires)
        self._lock = threading.Lock()

    def issue(self, device: str, machine: str, now: float | None = None) -> dict[str, Any]:
        """A session key for the browser recorder: one device, one machine, SESSION_S."""
        t = now if now is not None else time.time()
        k = new_key()
        with self._lock:
            self._sessions[device] = (bytes.fromhex(k), machine, t + SESSION_S)
        return {"device_key": k, "key_expires": int(t + SESSION_S)}

    def session(self, device: str) -> str | None:
        with self._lock:
            s = self._sessions.get(device)
        return s[0].hex() if s else None

    def revoke(self, device: str) -> None:
        with self._lock:
            self._sessions.pop(device, None)

    def verify(self, hdrs: Any, body: bytes, machine: str | None, now: float | None = None) -> str:
        """The device id when the signature is good; HTTPException(401) otherwise."""
        dev, ts, sig = hdrs.get(H_DEVICE), hdrs.get(H_TS), hdrs.get(H_SIG)
        if not (dev and ts and sig):
            raise HTTPException(
                401, "unsigned reading: X-Dhadkan-Device, X-Dhadkan-Ts and X-Dhadkan-Sig are required"
            )
        t = now if now is not None else time.time()
        try:
            if abs(t - int(ts)) > SKEW_S:
                raise HTTPException(401, "signature time is too far from the server's clock")
        except ValueError as e:
            raise HTTPException(401, "bad X-Dhadkan-Ts") from e
        candidates: list[bytes] = []
        if (k := configured().get(dev)) is not None:
            candidates.append(k)
        with self._lock:
            s = self._sessions.get(dev)
        if s is not None and s[2] > t and (machine is None or s[1] == machine):
            candidates.append(s[0])
        if not candidates:
            raise HTTPException(401, "unknown device (or its session key expired, or is for another machine)")
        if not any(hmac.compare_digest(sign(k, ts, body), sig) for k in candidates):
            raise HTTPException(401, "bad signature")
        return dev


KEYS = Keys()  # one per server process: session keys live only in memory


if __name__ == "__main__":  # make device-key NAME=esp-1: a new key line for .env
    import sys

    name = sys.argv[1] if len(sys.argv) > 1 else "device-1"
    print(f"{name}:{new_key()}")
    print("add it to DHADKAN_DEVICE_KEYS in .env (comma separated) and flash the same hex key to the device")
