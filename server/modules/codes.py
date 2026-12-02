"""The 4-character code every module question carries ("1 K7Q2"), and how the reply parsers recognise one.

Letter, digit, letter, digit, starting with a letter that is not a hex digit: never a word, and never one of the
command centre's hex refs. Looks like nothing else an owner types, so a coded reply can be told apart from a
plain "1" everywhere (no imports here: every reply parser uses it).
"""

import hashlib
import re

_A, _D, _L = "GHJKMNPQRTVWXYZ", "23456789", "ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE = re.compile(r"[GHJKMNPQRTVWXYZ][2-9][A-HJ-NP-Z][2-9]", re.I)
_IN_TEXT = re.compile(rf"(?<!\w){CODE.pattern}(?!\w)", re.I)


def code(key: str) -> str:
    n = int(hashlib.sha256(key.encode()).hexdigest(), 16)
    out = ""
    for chars in (_A, _D, _L, _D):
        n, i = divmod(n, len(chars))
        out += chars[i]
    return out


def find(text: str) -> str | None:
    """The code in a text, upper case, or None."""
    m = _IN_TEXT.search(text or "")
    return m.group(0).upper() if m else None
