"""The answer cards: text with its ₹ and part figures filled in from server/faults.yaml, and the notes they cite."""

import re
from functools import cache
from typing import Any

from server import diagnosis, kb

from . import langs, search

_SLOT = re.compile(r"\{(price|hours|part|unit)\.(\w+)\}")


@cache
def _fault(key: str) -> dict[str, Any]:
    return diagnosis.load()["faults"][key]


def _fill(m: re.Match[str], lang: str) -> str:
    from .live import rs, span

    what, fix = m.group(1), _fault(m.group(2))["fix"]
    if what == "part":
        return fix["part"][lang]
    if what == "hours":
        return span(fix["labour_hours"])
    if what == "unit":
        return fix["price_unit"]
    return rs(*fix["price_inr"]) if fix.get("price_inr") else kb.price_text(fix)


def card_text(cid: str, lang: str) -> tuple[str, list[str]]:
    c = search.cards()[cid]
    text = c.get(lang) if lang in langs.BASE else (langs.file(lang).get("cards") or {}).get(cid)
    if not text:
        raise langs.Missing(cid, lang)
    t = _SLOT.sub(lambda m: _fill(m, lang), text)
    return t[:1].upper() + t[1:], list(c["cite"])
