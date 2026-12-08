"""Public website mode: DHADKAN_PUBLIC=1 when Dhadkan runs on a hosting service for anyone to open.

What changes (and only this):
  * Every visitor arrives through the host's proxy, so server/auth.py already makes them a viewer: they look
    around, and approving, booking, paying or replying as the owner is refused (403). Nothing here loosens that.
  * Voice uploads (/api/agent/voice, /api/voice/try) answer 503: the speech models are large and run on the
    owner's own computer, not on the small public server.
  * The demo restarts itself every DHADKAN_PUBLIC_RESET_MIN minutes (default 15, 0 = never), so a visitor who
    changes a SIMULATED machine never leaves the site broken for the next one.

The page says what it is: everything on the public site is demo data, labelled as such.
"""

from fastapi import HTTPException

from .notify import env

DEFAULT_RESET_MIN = 15
VOICE_OFF = "Voice replies run on the owner's own computer; this public demo site does not take recordings."


def on() -> bool:
    return (env.get("DHADKAN_PUBLIC") or "").strip().lower() in {"1", "true", "yes", "on"}


def reset_minutes() -> float:
    try:
        return max(0.0, float(env.get("DHADKAN_PUBLIC_RESET_MIN") or DEFAULT_RESET_MIN))
    except ValueError:
        return float(DEFAULT_RESET_MIN)


def no_voice_upload() -> None:
    if on():
        raise HTTPException(503, VOICE_OFF)


def info() -> dict[str, object]:
    """What the page may show: whether this is the public demo site and how often it restarts."""
    return {"public": on(), "reset_min": reset_minutes() if on() else None}
