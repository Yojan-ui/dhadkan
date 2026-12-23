"""Which known question is this? A small classifier trained on some 2,600 ways of asking (kb/ask/phrasings.yaml and the
wordings of the topics and cards), 220 of which are questions Dhadkan must not answer.

    probabilities(words.parse("loom 4 ka kya karun"))  -> {"do_now": 0.91, "status": 0.02, ...}

One question is read three ways, side by side:
    meaning   the sentence transformer's vector (encoder.py)
    concepts  the units found through the lexicon (words.py)
    sounds    its words and word pairs in English letters, by sound: "कितना खर्च" and "kitna kharcha" are the same
              here, and Gujarati or Punjabi letters land close to their Hindi cousins
The model is one matrix (multinomial logistic regression), trained by tools/ask_classifier.py, kept in 8 bits.
"none" is one of its classes: for the price of gold it should win.

A second, smaller matrix reads the 27 languages that have their own word lists (reader.py). There are no training
questions in those languages, so it learned the same questions as concepts only, without their words or their order:
"लूम 4 ठीक कराने में कितना खर्च" and "லூம் 4 சரி செய்ய எவ்வளவு செலவு" are one and the same line to it.
"""

import hashlib
import unicodedata
from functools import cache
from typing import Any

import numpy as np

from server.config import ROOT

from . import langs, words
from .words import Parsed

FILE = ROOT / "kb" / "ask" / "classifier.npz"
BUCKETS = 4096
SCALE = (1.0, 0.45, 0.5)  # meaning, concepts, sounds
SCALE_CONCEPTS = (1.0, 1.0)  # meaning, concepts: the reading without words
_CONS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह", "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l l v sh sh s h".split(), strict=True))  # noqa: SIM905  # fmt: skip
_VOWEL = dict(zip("अआइईउऊएऐओऔऋ", "a aa i i u u e ai o au ri".split(), strict=True))  # noqa: SIM905
_SIGN = dict(zip("ािीुूेैोौृॉॅ", "aa i i u u e ai o au ri o e".split(), strict=True))  # noqa: SIM905


def roman(text: str) -> str:
    """Any northern or southern Indian script in English letters, roughly: खर्चा -> kharchaa, ખર્ચ -> kharch."""
    out: list[str] = []
    s = unicodedata.normalize("NFD", text)
    for i, c in enumerate(s):
        o = ord(c)
        if 0x0980 <= o < 0x0D80:  # these scripts share one layout, 128 characters apart
            c = chr(0x0900 + (o - 0x0900) % 0x80)
        if c in _CONS:
            nxt = s[i + 1] if i + 1 < len(s) else " "
            n = ord(nxt)
            nxt = chr(0x0900 + (n - 0x0900) % 0x80) if 0x0980 <= n < 0x0D80 else nxt
            out.append(_CONS[c] + ("" if nxt in _SIGN or nxt == "्" or not nxt.strip() or (not nxt.isalpha() and nxt not in "ंँ़") else "a"))  # fmt: skip
        elif c in _VOWEL:
            out.append(_VOWEL[c])
        elif c in _SIGN:
            out.append(_SIGN[c])
        elif c in "ंँ":
            out.append("n")
        elif ord(c) < 128:
            out.append(c)
    return "".join(out)


def sounds(q: Parsed) -> list[str]:
    """The words by sound, with one word for any machine and one for any day."""
    t = " " + words.norm(q.text) + " "
    for u in q.units:
        if u.kind in ("machine", "day"):
            t = t.replace(u.surface, f" {'mmm' if u.kind == 'machine' else 'ddd'} ", 1)
    ws = []
    for w in roman(t).split():
        w = "".join(c for c in w.lower() if c.isalpha())
        if w:
            ws.append(words.sound(w) or w)
    return ws + [f"{a}_{b}" for a, b in zip(["^", *ws], [*ws, "$"], strict=True)]


def _bucket(w: str) -> int:
    return int.from_bytes(hashlib.blake2b(w.encode("utf-8"), digest_size=4).digest(), "little") % BUCKETS


@cache
def _concepts() -> dict[str, int]:
    return {c: i for i, c in enumerate(sorted(langs.read_yaml(words.LEXICON)))}


def _found(q: Parsed) -> np.ndarray:
    ix = _concepts()
    a = np.zeros(len(ix) + 4, np.float32)
    for c in q.concepts:
        a[ix[c]] = 1
    strange = any(u.kind in ("unknown", "word") for u in q.units) if q.lang else bool(q.unknown)
    a[-4:] = [bool(q.kinds or q.mids), q.day is not None, q.refers and not q.lang, strange]
    return a


def features(q: Parsed, vector: np.ndarray) -> np.ndarray:
    parts = [vector, _found(q)]
    if not q.lang:
        b = np.zeros(BUCKETS, np.float32)
        for w in sounds(q):
            b[_bucket(w)] = 1
        parts.append(b)
    scale = SCALE_CONCEPTS if q.lang else SCALE
    return np.concatenate([s * p / (np.linalg.norm(p) + 1e-9) for s, p in zip(scale, parts, strict=True)]).astype(np.float32)  # fmt: skip


@cache
def _load() -> dict[str, Any]:
    z = np.load(FILE, allow_pickle=False)
    two = {k: {"w": z["w" + k].astype(np.float32) * z["scale" + k][:, None], "b": z["b" + k], "ids": [str(i) for i in z["ids" + k]]} for k in ("", "_concepts")}  # fmt: skip
    return {**two, "heard": frozenset(map(str, z["heard"]))}


def stamp() -> str:
    """Changes when anything the classifier was trained on changes (tests/test_ask.py)."""
    names = ("phrasings.yaml", "live_questions.yaml", "cards.yaml", "lexicon.yaml")
    text = "".join((FILE.parent / n).read_text(encoding="utf-8") for n in names)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def in_step() -> bool:
    return FILE.exists() and str(np.load(FILE, allow_pickle=False)["stamp"]) == stamp()


_SMALL = frozenset(
    ("लेकर", "किस", "बात", "वाला", "वाली", "वाले", "नेमका", "नेमकं", "नेमकी")
)  # "लूम 4 को लेकर अलर्ट किस बात का है"


def odd(q: Parsed) -> list[str]:
    """Words that no lexicon, no English vocabulary and no training question knows: "bukhar", "jeetega"."""
    if q.lang:
        return [u.surface for u in q.units if u.kind in ("unknown", "word")]
    heard = _load()["heard"]
    return [u.surface for u in q.units if u.kind == "unknown" and u.surface not in _SMALL and not {words.sound(w) or w for w in roman(u.surface).split()} & heard]  # fmt: skip


def probabilities(q: Parsed) -> dict[str, float]:
    from . import search

    m = _load()["_concepts" if q.lang else ""]
    s = m["w"] @ features(q, search.vector(search.gloss(q) or q.text)) + m["b"]
    p = np.exp(s - s.max())
    return dict(zip(m["ids"], (p / p.sum()).tolist(), strict=True))
