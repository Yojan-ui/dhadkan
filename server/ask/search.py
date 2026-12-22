"""Hybrid search: which question we know is this one asking, and which notes talk about it.

Two indexes share one scorer:
  * known questions: the live topics (kb/ask/live_questions.yaml) and the answer cards (kb/ask/cards.yaml), each with
    the ways people ask it;
  * note sentences: every `## ` section of kb/*.md and kb/ask/*.md and every fault card of server/faults.yaml.

The score has two halves, and both matter:
  recall     how much of what was asked is found in the candidate. "Price of a bearing" against "price of gold" shares
             "price" but not "gold", so gold drags recall down and the question is declined. This is what stops a
             generic answer to a specific question.
  precision  how much of the candidate the question asked for.
Words are weighted by how rare they are among all known questions; words that no note knows get the highest weight.
Words are compared as concepts (any language) or by transformer vectors (words.similar).

Beside the words, a small sentence transformer reads the whole question (encoder.py, `meaning`). It knows that "will it
see me through the weekend" is about how long a machine lasts, which no word in it says; but it also finds "price of
gold" close to "price of a bearing". So neither decides alone: engine._fits looks at both, and at whether one word
("gold") pulls the question away from its match (`pulls_away`). Where Ollama runs, granite-embedding helps to find notes.
"""

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import cache, lru_cache
from typing import Any

import numpy as np

from server import kb
from server.config import ROOT

from . import encoder, langs, words
from .words import LIGHT, Parsed, Unit

DIR = ROOT / "kb" / "ask"
WORDS = 0.45  # how much the words count beside the sentence transformer (chosen on the development questions)
GLOSS = {"cost": "cost", "howmuch": "how much", "why": "why", "when": "when", "howlong": "how long", "who": "who", "which": "which", "howto": "how to",
         "whatis": "what is", "overall": "is everything okay", "status": "how is", "fault": "fault", "do": "what should I do", "stopmachine": "stop the machine",
         "startmachine": "start the machine", "canstop": "can it stop the machine", "left": "how many days left", "sure": "are you sure",
         "worst": "which is most urgent", "phonenumber": "phone number", "you": "you", "dhadkan": "dhadkan", "machine": "machine"}  # fmt: skip


@dataclass(frozen=True)
class Known:
    """One known question, in one wording."""

    id: str
    kind: str  # live | card
    needs: str  # machine | fleet | "" (a card)
    text: str
    units: tuple[Unit, ...] = field(default=())


@dataclass
class Hit:
    id: str
    kind: str
    needs: str
    score: float
    recall: float
    precision: float
    text: str
    sem: float = 0.0  # cosine of the whole question with the closest wording

    @property
    def mix(self) -> float:
        return WORDS * self.score + (1 - WORDS) * self.sem


@cache
def cards() -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in langs.read_yaml(DIR / "cards.yaml")}


@cache
def topics() -> dict[str, dict[str, Any]]:
    return langs.read_yaml(DIR / "live_questions.yaml")


@cache
def known() -> tuple[Known, ...]:
    out = []
    for tid, t in topics().items():
        out += [Known(tid, "live", t["needs"], q, tuple(words.parse(q.replace(" day", " friday")).units)) for q in t["ask"]]  # fmt: skip
    for cid, c in cards().items():
        out += [Known(cid, "card", "", q, tuple(words.parse(q).units)) for q in c["ask"]]
    return tuple(out)


@cache
def covers(tid: str) -> frozenset[str]:
    """Every concept the wordings of one topic or card mention, with the title of the note it rests on."""
    out = {c for k in known() if k.id == tid for u in k.units for c in u.concepts}
    if tid in cards():
        out |= {c for s in cards()[tid]["cite"] for c in words.parse(section(s)["title"]).concepts}
    return frozenset(out)


@cache
def _idf() -> tuple[dict[str, float], float]:
    ks = known()
    df = Counter(k for q in ks for k in {c for u in q.units for c in (u.concepts or {u.surface})})
    top = math.log(1 + len(ks))
    return {k: math.log(1 + len(ks) / (1 + n)) / top for k, n in df.items()}, 1.0


def weight(u: Unit) -> float:
    idf, top = _idf()
    if u.kind == "machine":
        return 0.25
    if u.kind == "day":
        return 0.6
    if u.kind == "unknown":
        return 1.3
    if u.concepts:
        return min(idf.get(c, top) * LIGHT.get(c, 1.0) for c in u.concepts)
    return idf.get(u.surface, top)


PARTS = {"bearing", "belt", "grease", "motor", "seal", "winding", "align", "bolt", "gear"}
_KIND = {"loom", "pump", "fan", "mill", "machine"}


def score(q: Parsed, units: tuple[Unit, ...], live: bool = False) -> tuple[float, float, float]:
    """(score, recall, precision) of a question against one known question's units. For a live topic the machine
    ("Loom 4", "my pump") is who the question is about, not what it asks, so it is left out of both."""
    qs = [u for u in q.units if not (live and (u.kind == "machine" or u.concepts & _KIND))]
    units = tuple(u for u in units if not (live and (u.kind == "machine" or u.concepts & _KIND)))
    if not qs or not units:
        return 0.0, 0.0, 0.0
    wq, we = [weight(u) for u in qs], [weight(u) for u in units]
    r = sum(w * words.best(u, units) for w, u in zip(wq, qs, strict=True)) / sum(wq)
    p = sum(w * words.best(u, qs) for w, u in zip(we, units, strict=True)) / sum(we)
    return (0.0 if r + p == 0 else r * p / (r + p) + 0.3 * r + 0.2 * p), r, p


# ---------------------------------------------------------------------- the sentence transformer
VECTORS = DIR / "question_vectors.npz"


def wording(k: Known) -> str:
    return k.text.replace(" day", " Friday")


def _texts() -> tuple[list[str], list[str]]:
    return [wording(k) for k in known()], [s for c in sections() for s in c["sentences"]]


def _stamp(texts: list[str]) -> str:
    return hashlib.sha256("\n".join(texts).encode("utf-8")).hexdigest()


def build_vectors() -> str:
    """Encode every known question and note sentence once, so the server only encodes what is asked."""
    qs, ss = _texts()
    pack = lambda v: np.round(v * 127).astype(np.int8)  # noqa: E731
    np.savez_compressed(VECTORS, questions=pack(encoder.encode(qs)), sentences=pack(encoder.encode(ss)), stamp=np.array(_stamp(qs + ss)))  # fmt: skip
    return f"{len(qs)} known questions and {len(ss)} note sentences -> {VECTORS}"


def in_step() -> bool:
    """False when kb/ changed after question_vectors.npz was made (tests/test_ask.py)."""
    qs, ss = _texts()
    return VECTORS.exists() and str(np.load(VECTORS, allow_pickle=False)["stamp"]) == _stamp(qs + ss)


@cache
def _encoded() -> tuple[np.ndarray, np.ndarray]:
    if in_step():
        z = np.load(VECTORS, allow_pickle=False)
        got = [z[k].astype(np.float32) for k in ("questions", "sentences")]
    else:
        got = [encoder.encode(t).astype(np.float32) for t in _texts()]
    a, b = (v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9) for v in got)
    return a, b


@cache
def _english() -> dict[str, str]:
    """concept -> the English word for it: the first entry of its line in lexicon.yaml, unless GLOSS says better."""
    raw = langs.read_yaml(words.LEXICON)
    return {c: GLOSS.get(c) or str(next((e for e in es if str(e).isascii()), c)) for c, es in raw.items()}


def gloss(q: Parsed, skip: Unit | None = None) -> str:
    """The question as the encoder reads it: English, with "the machine" for "Loom 4". `skip` leaves one unit out."""
    if q.lang:
        return in_concepts(q, skip)
    english = q.text.isascii() and not words.hinglish(q.text)
    if english:
        t = words.norm(q.text)
        for u in q.units:
            if u.kind == "machine":
                t = t.replace(u.surface, "the machine")
        if skip is not None:
            t = re.sub(rf"\b{re.escape(skip.surface)}\b", " ", t)
        return re.sub(r"\s+", " ", t).strip()
    out = []
    for u in q.units:
        if u is skip:
            continue
        if u.kind == "machine":
            out.append("the machine")
        elif u.kind == "day":
            out.append("Friday")
        elif u.concepts:
            out.append(_english()[min(u.concepts)])
        elif u.kind == "word":
            out.append(u.surface)
    return " ".join(out)


@cache
def _order() -> dict[str, int]:
    """Question words first, then the concepts as lexicon.yaml lists them."""
    first = ["howmuch", "howlong", "when", "why", "who", "where", "which", "howto", "whatis"]
    return {c: i for i, c in enumerate([*first, *(c for c in _english() if c not in first)])}


def in_concepts(q: Parsed, skip: Unit | None = None) -> str:
    """The question as its concepts only, always in the same order: "how much cost repair the machine". This is how the 27
    languages with their own word lists are read, and what the second classifier (classify.py) is trained on.
    """
    us = [u for u in q.units if u is not skip]
    cs = sorted(
        {min(u.concepts, key=lambda c: _order()[c]) for u in us if u.concepts}, key=lambda c: _order()[c]
    )
    out = [_english()[c] for c in cs if c != "machine"]
    if any(u.kind == "day" for u in us):
        out.append("Friday")
    if any(u.kind == "machine" or "machine" in u.concepts for u in us):
        out.append("the machine")
    return " ".join(out)


@lru_cache(maxsize=256)
def vector(text: str) -> np.ndarray:
    return encoder.encode([text])[0]


def meaning(text: str) -> dict[str, tuple[float, str]]:
    """topic or card -> (cosine of the closest wording, that wording)"""
    v = vector(text)
    out: dict[str, tuple[float, str]] = {}
    for k, s in zip(known(), _encoded()[0] @ v, strict=True):
        if k.id not in out or s > out[k.id][0]:
            out[k.id] = (float(s), k.text)
    return out


@cache
def _pool(tid: str) -> tuple[Unit, ...]:
    """Every unit in any wording of one topic or card, but for the question words: "where can I buy it" is not answered by
    a card that also knows "where is the number written"."""
    us = [
        u
        for k in known()
        if k.id == tid
        for u in k.units
        if not (u.concepts and u.concepts <= words.QUESTION)
    ]
    return tuple({(u.kind, u.concepts or u.surface): u for u in us}.values())


def pulls_away(q: Parsed, h: Hit) -> tuple[float, str]:
    """How much closer the question gets to its match when one word that the match does not have is left out, and that
    word. "How much does a gold bearing cost" gets much closer to the price of a bearing without "gold"."""
    pool, worst = _pool(h.id), (0.0, "")
    for u in q.units:
        if u.kind in ("word", "unknown") and words.best(u, pool) < 1 and len(q.units) > 1:
            worst = max(worst, (meaning(gloss(q, skip=u))[h.id][0] - h.sem, u.surface))
    return worst


def match(q: Parsed) -> list[Hit]:
    """Known questions, best first; one entry per topic or card.

    "Can we keep running it for one more week" may meet half of itself in one wording and half in another, so what the
    best wording lacks counts half when another wording of the same topic has it."""
    top: dict[str, Hit] = {}
    for k in known():
        s, r, p = score(q, k.units, k.kind == "live")
        s -= 0.06 * len(PARTS & {c for u in k.units for c in u.concepts} - q.concepts)
        if s > 0 and (k.id not in top or s > top[k.id].score):
            top[k.id] = Hit(k.id, k.kind, k.needs, s, r, p, k.text)
    for h in top.values():
        if h.score >= 0.4 and h.recall < 1:
            wide = score(q, _pool(h.id), h.kind == "live")[1]
            gain = max(0.0, wide - h.recall) / 2
            h.recall, h.score = h.recall + gain, h.score + gain / 2
    sem = meaning(gloss(q) or q.text)
    for tid, (cos, like) in sem.items():
        h = top.setdefault(tid, Hit(tid, *_about(tid), 0.0, 0.0, 0.0, like))
        h.sem = cos
        h.text = like if cos > 0.7 else h.text
    return sorted(top.values(), key=lambda h: -h.mix)


def exactly(tid: str) -> Hit:
    """The topic of a pressed button."""
    return Hit(tid, *_about(tid), 1.0, 1.0, 1.0, "", 1.0)


@cache
def _about(tid: str) -> tuple[str, str]:
    return ("live", topics()[tid]["needs"]) if tid in topics() else ("card", "")


# ---------------------------------------------------------------------- the notes
@cache
def sections() -> tuple[dict[str, Any], ...]:
    """Every note section, split into sentences: {id, title, text, sentences, units}."""
    guides = [*kb.guide_chunks()]
    for c in kb.guide_chunks(DIR):
        guides.append({**c, "id": c["id"].replace("kb/", "kb/ask/", 1), "source": c["source"].replace("kb/", "kb/ask/", 1)})  # fmt: skip
    out = []
    for c in [*guides, *kb.fault_chunks()]:
        ss = sentences(c["text"])
        out.append({**c, "sentences": ss, "units": tuple(words.parse(c["title"] + ". " + c["text"]).units),
                    "sunits": [tuple(words.parse(s).units) for s in ss], "head": tuple(words.parse(c["title"]).units)})  # fmt: skip
    return tuple(out)


@cache
def section(cid: str) -> dict[str, Any]:
    return next(c for c in sections() if c["id"] == cid)


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s*\(Source: [\w, ]+\)", "", text)
    out = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9₹\"])", text.strip())
    joined: list[str] = []
    for s in out:  # "(Rs. 324 ...)", "e.g." and the like are not sentence ends
        if joined and (
            joined[-1].endswith(("Rs.", "e.g.", "i.e.", "M.", "A.", "vs.")) or len(joined[-1]) < 12
        ):
            joined[-1] += " " + s
        else:
            joined.append(s)
    return joined


def _vectors(q: str) -> np.ndarray | None:
    """Whole-question similarity to every section from granite-embedding; None without Ollama."""
    from server import provider

    if not provider.available(provider.embed_model()):
        return None
    try:
        kb.build(DIR.parent.parent / "data" / "kb" / "ask_index.npz", list(sections()))
        ix = kb.load_index(DIR.parent.parent / "data" / "kb" / "ask_index.npz")
        v = np.asarray(provider.embed([q])[0], dtype=np.float32)
    except (OSError, ValueError, KeyError):
        return None
    if ix is None or ix["vectors"].shape[1] != v.shape[0]:
        return None
    return np.asarray(ix["vectors"] @ (v / (np.linalg.norm(v) + 1e-9)))


def retrieve(q: Parsed, k: int = 6) -> tuple[list[dict[str, Any]], str]:
    """The sections most likely to hold the answer: [{id, title, sentences, recall}], and how they were found."""
    ss = sections()
    wq = [weight(u) for u in q.units]
    rec = np.zeros(len(ss))
    if q.units:
        for i, c in enumerate(ss):
            rec[i] = sum(w * words.best(u, c["units"]) for w, u in zip(wq, q.units, strict=True)) / sum(wq)
            rec[i] += (
                0.15 * sum(w * words.best(u, c["head"]) for w, u in zip(wq, q.units, strict=True)) / sum(wq)
            )
    key = kb.bm25(q.text, list(ss))
    mix = 0.75 * rec + 0.25 * (key / key.max() if key.size and key.max() > 0 else key)
    vec = _vectors(q.text)
    if vec is not None:
        mix = 0.5 * mix + 0.5 * vec
    order = np.argsort(-mix)[:k]
    how = "concepts + word vectors + keywords" + (" + granite-embedding" if vec is not None else "")
    return [{**ss[i], "recall": float(min(1.0, rec[i])), "score": float(mix[i])} for i in order if mix[i] > 0], how  # fmt: skip
