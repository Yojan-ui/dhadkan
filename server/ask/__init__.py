"""Ask Dhadkan: the owner's questions answered from evidence only. See server/ask/engine.py and docs/ASK.md."""

from .engine import answer, reply_to_owner

__all__ = ["answer", "reply_to_owner"]
