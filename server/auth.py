"""Who may do what. Three roles, each with a token in .env:

    DHADKAN_OWNER_TOKEN       owner: approves or rejects bookings, purchases, production decisions
    DHADKAN_TECH_TOKEN        technician: reports a repair done
    DHADKAN_VIEWER_TOKEN      viewer: reads everything, changes nothing

Sign in with POST /api/cc/login {"token": ...}; the server sets an HttpOnly cookie holding a signed
session (HMAC over role + expiry). A Bearer token header works too (scripts, the phone app).

Tokens come from the environment or .env (server/notify/env.py), like every other key.

With NO tokens configured the server runs in demo mode: a visitor on this computer acts as the owner and the
UI says so ("demo login"). A visitor who arrives any other way (a tunnel such as ngrok or cloudflared, another
computer) is a viewer: reads the demo, decides nothing. Configure tokens before any real factory uses it.

An owner code lets the owner's own phone press every button from afar while every other visitor stays a
read-only viewer: DHADKAN_OWNER_CODE in .env (this computer, reached from the phone through the tunnel), or
DHADKAN_PUBLIC_OWNER_KEY on the public demo website (server/public.py). The page asks for the code once, when an
owner-only button is pressed; that browser is then the owner for 12 hours.
"""

import base64
import hashlib
import hmac
import secrets
import time
from typing import Any

from fastapi import HTTPException, Request

from .notify import env

ROLES = ("owner", "technician", "viewer")
ENV = {"owner": "DHADKAN_OWNER_TOKEN", "technician": "DHADKAN_TECH_TOKEN", "viewer": "DHADKAN_VIEWER_TOKEN"}
COOKIE = "dhadkan_session"
TTL_S = 12 * 3600
_SECRET = env.get("DHADKAN_SESSION_SECRET") or secrets.token_hex(32)
LOCAL_CLIENTS = {"127.0.0.1", "::1", "localhost"}
LOCAL_HOSTS = {"127.0.0.1", "[::1]", "localhost"}
FORWARDED = (
    "x-forwarded-for",
    "x-forwarded-host",
    "forwarded",
    "cf-connecting-ip",
)  # added by a tunnel or proxy


def tokens() -> dict[str, str]:
    return {r: t for r, v in ENV.items() if (t := env.get(v))}


def demo_mode() -> bool:
    return not tokens()


def public_owner_key() -> str | None:
    """The owner code for a phone away from this computer: DHADKAN_OWNER_CODE (the owner's own computer, reached
    through a tunnel such as ngrok), or DHADKAN_PUBLIC_OWNER_KEY, which counts only on the public demo site.
    """
    from . import public

    code = (env.get("DHADKAN_OWNER_CODE") or "").strip()
    if not code and public.on():
        code = (env.get("DHADKAN_PUBLIC_OWNER_KEY") or "").strip()
    return code or None


def role_for_token(token: str) -> str | None:
    key = public_owner_key()
    if key and demo_mode() and hmac.compare_digest(token.encode(), key.encode()):
        return "owner"
    for role, t in tokens().items():
        if hmac.compare_digest(token.encode(), t.encode()):
            return role
    return None


def session(role: str, now: float | None = None) -> str:
    exp = int((now or time.time()) + TTL_S)
    msg = f"{role}.{exp}"
    sig = hmac.new(_SECRET.encode(), msg.encode(), hashlib.sha256).digest()
    return f"{msg}.{base64.urlsafe_b64encode(sig).decode().rstrip('=')}"


def role_for_session(value: str, now: float | None = None) -> str | None:
    try:
        role, exp_s, sig = value.split(".")
        exp = int(exp_s)
    except ValueError:
        return None  # malformed or tampered cookie
    want = base64.urlsafe_b64encode(
        hmac.new(_SECRET.encode(), f"{role}.{exp_s}".encode(), hashlib.sha256).digest()
    )
    if (
        not hmac.compare_digest(want.decode().rstrip("="), sig)
        or exp < (now or time.time())
        or role not in ROLES
    ):
        return None
    return role


def is_local(request: Request) -> bool:
    """A browser on this computer. A tunnel also connects from 127.0.0.1, but keeps the public Host or says whom
    it forwards; checking Host also stops a web page that points its own name at 127.0.0.1."""
    host = request.headers.get("host", "")
    name = host if host.endswith("]") else host.rsplit(":", 1)[0]
    client = request.client.host if request.client else ""
    return (
        client in LOCAL_CLIENTS and name in LOCAL_HOSTS and not any(h in request.headers for h in FORWARDED)
    )


def current(request: Request) -> dict[str, Any]:
    if demo_mode():
        if is_local(request):
            return {"role": "owner", "demo": True, "name": "Owner (demo login)"}
        if public_owner_key() and role_for_session(request.cookies.get(COOKIE, "")) == "owner":
            return {"role": "owner", "demo": True, "name": "Owner (signed in)"}
        return {"role": "viewer", "demo": True, "name": "Viewer (demo, read only)"}
    h = request.headers.get("authorization", "")
    role = role_for_token(h[7:]) if h.lower().startswith("bearer ") else None
    role = role or role_for_session(request.cookies.get(COOKIE, ""))
    if role is None:
        raise HTTPException(401, "sign in")
    return {"role": role, "demo": False, "name": role.capitalize()}


def require(request: Request, *roles: str) -> dict[str, Any]:
    who = current(request)
    if who["role"] not in roles and who["demo"] and who["role"] == "viewer" and public_owner_key():
        raise HTTPException(401, "sign in")  # the public site's owner types the code once (web/src/api.ts)
    if who["role"] not in roles:
        raise HTTPException(403, f"needs the {' or '.join(roles)} role")
    return who


def owner(request: Request) -> dict[str, Any]:
    """FastAPI dependency: only the owner."""
    return require(request, "owner")


def owner_or_demo(request: Request) -> dict[str, Any]:
    """FastAPI dependency for the live recorder's controls: anyone while the server runs as a demo (no tokens:
    the phone recorder arrives through a tunnel and has no way to log in), only the owner once tokens are set.
    """
    if demo_mode():
        return {"role": "owner", "demo": True}
    return require(request, "owner")


def staff(request: Request) -> dict[str, Any]:
    """FastAPI dependency: the owner or the technician."""
    return require(request, "owner", "technician")
