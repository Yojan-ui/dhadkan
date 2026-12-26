"""No visitor ever gets somebody's phone number, whichever page it would have been on.

server/app.public_view and the owner-only routes keep numbers out where we know they are stored. But a number can
also sit inside free text: an owner's WhatsApp reply kept in a case, a planner's trace, a provider's error. So the
last step before an answer leaves for anyone who isn't signed in as the owner or the technician is hide(): every phone
number in every text of a JSON (or plain text or HTML) answer is shortened to its last 3 digits. The live stream goes to
everybody at once, so it is always hidden there (server/app.public_view).

What counts as a number: "+" and 10 to 15 digits; an Indian mobile number (10 digits from 6-9, with or without 91 or
0), also written 98765 43210, 987 654 3210 or 9876 543 210; and the digits of a WhatsApp id (9198...@c.us). JSON
numbers (readings, times) are never touched, only texts.
"""

import json
import re
import unicodedata
from typing import Any

from fastapi import HTTPException, Request
from starlette.datastructures import MutableHeaders

from . import auth

PHONE = re.compile(
    r"\+\d(?:[ ()-]{0,2}\d){9,14}(?!\d)"
    r"|(?<![A-Za-z0-9.])(?:(?:91|0)[ -]?)?[6-9](?:\d{4}[ -]?\d{5}|\d{2}[ -]\d{3}[ -]\d{4}|\d{3}[ -]\d{3}[ -]\d{3})"
    r"(?![A-Za-z0-9]|\.\d)"
    r"|(?<!\d)\d{10,15}(?=@)"
)
# ९८७६ -> 9876: the digits of every other script (all below U+ABFA, one character each), so PHONE reads them all
ASCII_DIGITS = {
    c: str(d) for c in range(0x80, 0xABFA) if (d := unicodedata.decimal(chr(c), None)) is not None
}
# in raw JSON a new line is the two characters \ and n: that n must not look like a letter stuck to the number after it
ESCAPE = re.compile(r"\\[bfnrt]")
TEXT = ("application/json", "text/plain", "text/html")
SEES_NUMBERS = ("owner", "technician")


def hide_text(text: str) -> str:
    out, at = [], 0
    for m in PHONE.finditer(text.translate(ASCII_DIGITS)):  # same length, so its places are the text's own
        out += [text[at : m.start()], "…", "".join(ch for ch in m[0] if ch.isdigit())[-3:]]
        at = m.end()
    return "".join([*out, text[at:]]) if out else text


def hide(value: Any) -> Any:
    """The same value with the phone numbers in its texts (and in the names of its fields) shortened."""
    if isinstance(value, str):
        return hide_text(value)
    if isinstance(value, dict):
        return {hide(k): hide(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [hide(v) for v in value]
    return value


def hide_body(body: bytes, content_type: str) -> bytes:
    text = body.decode("utf-8", "replace")
    if not PHONE.search(
        ESCAPE.sub("  ", text.translate(ASCII_DIGITS))
    ):  # nearly every answer: nothing to do, and not a byte changes
        return body
    if content_type.startswith("application/json"):
        return json.dumps(hide(json.loads(text)), ensure_ascii=False, separators=(",", ":")).encode()
    return hide(text).encode()


def may_see(request: Request) -> bool:
    try:
        return auth.current(request)["role"] in SEES_NUMBERS
    except HTTPException:  # not signed in
        return False


class HidePhoneNumbers:
    """ASGI middleware: hide_body() on every text answer to anyone but the owner and the technician."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or may_see(Request(scope)):
            await self.app(scope, receive, send)
            return
        start: dict[str, Any] | None = None  # held back until the whole text is here
        body = bytearray()

        async def out(message: Any) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                kind = MutableHeaders(scope=message).get("content-type", "")
                if kind.startswith(TEXT):
                    start = message
                    return
            if start is None or message["type"] != "http.response.body":
                await send(message)
                return
            body.extend(message.get("body", b""))
            if message.get("more_body"):
                return
            headers = MutableHeaders(scope=start)
            done = hide_body(bytes(body), headers["content-type"])
            if len(done) != len(body):
                headers["content-length"] = str(len(done))
            await send(start)
            await send({"type": "http.response.body", "body": done})

        await self.app(scope, receive, out)
