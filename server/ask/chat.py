"""An owner's question on WhatsApp, typed or spoken in their own words: the same answer as on the screen, no number needed.

A phone's messages are also answers to an alert ("haan, kal bulao"), to a planner's question or to a mechanic's job, so
`Chat.reply` says None for what is not a question, and the message goes on to where it belongs. Two rules keep money
safe: a question never books, and a "yes" right after "did you mean ...?" answers that and never an alert.
"""

import re
import time
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from server import regional, voice_reply

from . import engine, langs
from .live import say

ASKS = langs.DIR.parent / "asks.yaml"
KEEP_S = 30 * 60  # "and the price?" is about the machine of the last half hour
YES_S = 10 * 60  # how long a "yes" belongs to "did you mean ...?"
_THEIRS = {"no_yes_here", "narrow"}  # a bare yes or "bearing": an answer to something else
# "should I call him", "is it safe": an English question that forgot its mark
_OPENS = re.compile(r"\s*(should|shall|can|could|will|would|is|are|am|was|does|did|has|do (i|we|you|they))\b", re.IGNORECASE)  # fmt: skip
_ANSWERS = {"book", "later", "stop", "details", "claim"}
# languages that a speech recogniser writes for one another; the owner is answered in their own
_HINDI = {
    "hi",
    "hi_latn",
    "ur",
    "mai",
    "doi",
    *(c for c in regional.codes() if regional.chain(c)[:1] == ["hi"]),
}


@dataclass
class Talk:
    """What this phone was last told, so a short follow-up has something to follow."""

    machine: str | None = None
    topic: str | None = None
    offers: list[str] = field(default_factory=list)
    at: float = 0.0


@dataclass
class Reply:
    text: str
    lang: str
    topic: str
    machine: str | None
    known: bool
    spoken: str  # the same answer for the voice note
    spoken_lang: str


def tell(key: str, lang: str, **kw: Any) -> str:
    """One of Ask Dhadkan's own sentences, in this language or the nearest that has it."""
    for lg in langs.nearest(lang):
        try:
            return say(key, lg, **kw)
        except langs.Missing:
            continue
    raise KeyError(key)


def asks(text: str, lang: str) -> bool:
    """Is this a question? By its mark, or by a question word of its language."""
    from server.owner_alerts import is_question

    if re.search(r"[?？؟]", text) or _OPENS.match(text) or is_question(text):
        return True
    said = engine.languages(text, lang)
    toks = voice_reply.tokens(text)
    days = {i for f in ("today", "tomorrow", "day_after")
            for s, e, _ in voice_reply.find(voice_reply.lexicon().get(lang, {}).get(f) or [], toks) for i in range(s, e + 1)}  # fmt: skip
    rest = " ".join(
        t for i, t in enumerate(toks) if i not in days
    )  # Tulu "tomorrow" is close to Kannada "where"
    if any(engine.is_question(rest if lg != lang else text, lg) for lg in said):
        return True
    return any(voice_reply.find(_words(lg).get("sure") or [], toks) for lg in {*said, lang})


def may_ask(text: str, lang: str) -> bool:
    """Could this be a question that only its last word or an ambiguous one gives away ("all is well there, no?")?
    Never a few words ("ok na"), nor what opens with a yes or no, nor what speaks of calling ("bula lo na").
    """
    toks = voice_reply.tokens(text)
    if len(toks) < 3 or _answers(text, lang, toks):
        return False
    for lg in {*engine.languages(text, lang), lang}:
        w = _words(lg)
        for e in w.get("end") or []:  # an ending on the verb ("மழை வருமா") says it in three words
            if (
                toks[-1].endswith(e[1:])
                if e[0] == "-"
                else len(toks) > 3 and voice_reply.find([e], toks[-len(e.split()) :])
            ):
                return True
        if len(toks) > 3 and voice_reply.find(w.get("maybe") or [], toks):
            return True
    return False


def _answers(text: str, lang: str, toks: list[str]) -> bool:
    """Does it open with a yes or a no, or speak of calling or stopping? "Loom 4 theek karane ka kharcha" does not."""
    lex = voice_reply.lexicon()
    return any(
        first == 0 or f in ("call", "stop")
        for lg in voice_reply.langs_for(lang)
        for f in ("yes", "no", "later", "call", "stop")
        for first, _, _ in voice_reply.find(lex[lg].get(f) or [], toks)
    )


@cache
def _asking() -> dict[str, dict[str, list[str]]]:
    raw: dict[str, dict[str, list[str]]] = langs.read_yaml(ASKS)
    return raw


def _words(lang: str) -> dict[str, list[str]]:
    return _asking().get(lang, {})


def about_another(live: Any, text: str, lang: str, factory: str, machine: str) -> bool:
    """Does it name a machine that this alert is not about? "Loom 1 is fine" is no yes for Loom 4."""
    w = engine.World(live, "viewer", factory)
    got, missing = w.find(engine.reader.read(text, lang))
    return bool(missing) or (bool(got) and machine not in got)


class Chat:
    def __init__(self, clock: Any = time.time) -> None:
        self.clock = clock
        self.talks: dict[str, Talk] = {}

    def talk(self, phone: str) -> Talk:
        t = self.talks.get(_digits(phone))
        return t if t and self.clock() - t.at <= KEEP_S else Talk()

    def forget(self, phone: str) -> None:
        """The phone was told something else since: its next "yes" is not about "did you mean ...?"."""
        if t := self.talks.get(_digits(phone)):
            t.offers = []

    def reply(self, live: Any, phone: str, text: str, factory: str, lang: str, machine: str | None = None,
              known_owner: bool = True, waiting: bool = False, client: Any = False, spoken: bool = False) -> Reply | None:  # fmt: skip
        """The answer, or None when the message is not a question. `machine`: the one this phone was last alerted on.
        `known_owner`: False for a number that only got an alert: it is not told "I don't know" about its own affairs.
        `waiting`: an alert waits for this phone's yes, so "can you send the mechanic?" is about that.
        """
        t = self.talk(phone)
        meant = voice_reply.understand(text, lang)
        question, tagged = asks(text, lang), may_ask(text, lang)
        pick, guess = None, False
        if spoken and meant["intent"] == "sound" and not question:
            return None  # "khat khat awaaz aa rahi hai" tells how it sounds
        if t.offers and self.clock() - t.at <= YES_S and meant["intent"] == "book" and not (question or meant["call"]):  # fmt: skip
            pick = t.offers[0]
        elif meant["intent"] in _ANSWERS and not question and not engine.names_machine(text, lang):
            toks = voice_reply.tokens(text)
            if len(toks) < 4 or _answers(text, lang, toks):
                return None
            guess = True
        else:
            question = question or tagged
        ctx = {"machine": t.machine or machine, "topic": t.topic}
        now = engine.World(live, "viewer", factory)
        out = engine.answer(live, text, lang, ctx, client=client, pick=pick, world=now, spoken=spoken)
        topic = out["topic"]
        if topic in _THEIRS or (topic == "book" and waiting) or (topic == "hello" and len(text.split()) > 6):
            return None
        if topic == "none" and not (question and (known_owner or out["offers"])):
            return None
        if guess and (topic in ("book", "visit") or not (out["known"] or topic in ("which", "no_machine"))):
            return None
        other = (
            topic in ("status", "why")
            and machine is not None
            and about_another(live, text, lang, factory, machine)
        )
        if (
            not question and out["read_as"] and not other
        ):  # "let us see": no question, and it only resembles one
            return None  # "Pump 1 is running well" gets how Pump 1 is, whether it was asked or said
        own = lang if spoken and {lang, out["lang"]} <= _HINDI else out["lang"]
        if own != out["lang"]:
            out = engine.answer(
                live, text, lang, ctx, client=client, pick=pick, world=now, spoken=spoken, say_in=own
            )
        aloud = "hi" if own == "hi_latn" else own  # a voice reads Hindi in its own letters
        heard = out if aloud == own else engine.answer(live, text, lang, ctx, client=client, pick=pick, world=now, spoken=spoken, say_in=aloud)  # fmt: skip
        self.talks[_digits(phone)] = Talk(
            out["machine"] or ctx["machine"],
            out["wants"] or topic,
            [x["id"] for x in out["offers"]],
            self.clock(),
        )
        return Reply(_with_offers(out), own, topic, out["machine"], out["known"], _with_offers(heard), heard["said_in"])  # fmt: skip


def _with_offers(out: dict[str, Any]) -> str:
    return "\n".join([out["reply"], *(f"- {x['text']}" for x in out["offers"])])


def _digits(phone: str) -> str:
    return "".join(c for c in str(phone) if c.isdigit())
