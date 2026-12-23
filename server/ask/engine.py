"""Ask Dhadkan: one question in, one answer that rests on evidence, or an honest "I don't know".

    out = answer(live, "Can I run Loom 4 till Friday?", lang=None, context={"machine": "A-G1"}, role="viewer")

Order, most certain first:
    1. a question about a machine or the shed now  -> worked out by code from the live readings (live.py)
    2. a question a checked answer covers          -> that answer, with its note (kb/ask/cards.yaml)
    3. anything else the notes talk about          -> Granite writes from the retrieved notes, and every sentence must
                                                      pass the checks (granite.py); skipped where Granite is not running
    4. close to something it knows                 -> "Did you mean ...?" with buttons, never a guess
    5. nothing found                               -> "I don't know", and what it can answer

How it knows which question this is (_pick): a classifier trained on some 3,800 ways to ask (classify.py) must be sure, or
the words must match a known question closely; then the known question must be about the same thing (_same_thing), hold no
word never heard before, and not be pulled away by one word: "what does a gold bearing cost" is no question about a
bearing's price. Every reply passes checks.review before it is sent.

Read-only: it books nothing, sends nothing and writes nothing. A paid step still needs the owner's Haan on the card.
"""

import re
from difflib import SequenceMatcher
from typing import Any

from server import provider

from . import checks, classify, granite, langs, notes, reader, search, words
from .live import ALL, FLAGGED, LANGS, ONE, Out, World, button, readable, say, stop_it, suggest
from .search import PARTS
from .words import Parsed, Unit

MAX_CHARS = 400
# Chosen on questions seen before, reported on questions never seen (docs/ASK.md).
SURE = 0.5  # the classifier is sure enough to answer
VERY = 0.85  # and so sure that one odd word does not matter
SCORE, RECALL, PRECISION, SEM = 0.66, 0.62, 0.4, 0.3  # or the words agree with a known question, and
AGREE = 0.15  # the classifier does not object
PULL = 0.12  # one word that takes the question this far from its match ("gold") means it is another question
OFFER = 0.08  # likely enough to ask "did you mean ...?", never enough to answer
_SPLIT = re.compile(
    r"(?<=[?？؟])\s+|\s*[;\n]\s*|\s+(?:and also|and then|and|aur|और|आणि|also)\s+", re.IGNORECASE
)
FAULT_PARTS = {"bearing_wear": {"bearing", "motor", "grease"}, "belt_slip": {"belt"}, "cavitation": {"seal"}, "misalignment": {"align", "bolt"},
               "looseness": {"bolt"}, "motor_winding": {"motor", "winding"}}  # fmt: skip
_YES = re.compile(r"(yes|y|ok|okay|haan|han|ha|ji|ji haan|haan ji|ho|1|ok do it|do it|yes do it|haan karo|kar do|book it|हाँ|हां|हा|जी हाँ|हो|ठीक है|कर दो)[ .!]*", re.IGNORECASE)  # fmt: skip
_ASKS = re.compile(r"\b(should|shall|karun|karoon|karu|karna|kar doon|kardu|kar du|chahiye|chahie|karaycha|karaychi|karave|karavi)\b|करूं|करूँ|कर दूं|कर दूँ|करना|चाहिए|करावी|करायची|करायचे|करू का", re.IGNORECASE)  # fmt: skip
# things people own that are not machines of a shed: "my fridge leaks" is not about a pump's seal
_NOT_OURS = re.compile(r"\b(refrigerator|fridge|scooter|scooty|motorcycle|bike|car|gaadi|gadi|truck|tractor|bus|tv|television|laptop|washing machine|mixer grinder|geyser|air conditioner|microwave|oven|compressor \d+)\b|फ्रिज|फ़्रिज|स्कूटर|गाड़ी|गाडी|ट्रैक्टर|टीवी|वॉशिंग मशीन", re.IGNORECASE)  # fmt: skip
_MARATHI = re.compile(
    r"आहे|नाही|काय|कधी|किती|येईल|येणार|होईल|म्हणजे|माझ|झाल|करायला|कसा |कशी |कसे |कशाम|पाहिजे|सांगा|ळ"
)


def languages(text: str, hint: str | None = None) -> list[str]:
    """The languages a question may be in, best first. The hint (the owner's language, or the screen's) decides between
    languages that share a script, and speaks for a text that does not say: "Loom 4"."""
    if got := langs.native(text, hint):
        plain = "mr" if _MARATHI.search(text) else "hi"
        return list(dict.fromkeys(plain if x in ("hi", "mr") else x for x in got))
    lang = langs.romanised(text, hint) or ("hi_latn" if words.hinglish(text) else None)
    if not lang and hint in LANGS and len(re.findall(r"[a-z]+", text.lower())) <= 2:
        return [hint]
    own = (
        [hint] if hint in langs.ALL and hint not in langs.BASE else []
    )  # an owner's own words in English letters
    return list(dict.fromkeys([lang or "en", *own]))


def language(text: str, hint: str | None = None) -> str:
    """The language to answer in: the one the question is written in."""
    return languages(text, hint)[0]


def is_question(text: str, lang: str) -> bool:
    """Does it hold a word that asks (why, how much, till when) in this language?"""
    return bool(reader.read(text, lang).concepts & words.QUESTION)


def names_machine(text: str, lang: str) -> bool:
    """Only a machine's name ("Loom 1"): its number is no reply to an alert."""
    q = reader.read(text, lang)
    return bool(q.kinds or q.mids) and all(u.kind == "machine" or u.concepts & {"loom", "pump", "fan", "mill"} for u in q.units)  # fmt: skip


def _same_thing(q: Parsed, h: search.Hit, named: bool) -> bool:
    """Sure is not enough: the known question must also be about the same thing."""
    if h.id == "phone_no" and "phonenumber" not in q.concepts:
        return False
    if h.id == "book" and q.concepts & {"when", "who", "howlong", "howmuch"}:
        return False  # "when did you call the mechanic" asks, it does not order
    if h.id == "cause" and not {c for u in q.units for c in u.concepts} - {
        "fault",
        "machine",
        "whatis",
        "status",
        "ok",
        "alert",
        "loom",
        "pump",
        "fan",
        "mill",
    }:
        return False  # "what is the problem in Loom 4" asks what is wrong, not what brought it about
    like = words.parse(h.text).concepts
    if (h.kind == "card" or not named) and (q.concepts & PARTS) - search.covers(h.id):
        return False  # "how long does a bearing last" is about bearings, not about how long Loom 4 lasts
    about = (
        h.kind == "card" and search.cards()[h.id]["cite"][0].startswith("kb/ask/") and "dhadkan" not in like
    )
    return not ("dhadkan" in q.concepts and h.kind == "card" and not ("dhadkan" in like or about))


def _pick(
    q: Parsed, named: bool, open_: bool = False
) -> tuple[search.Hit | None, list[tuple[float, search.Hit]]]:
    """(the known question this is, or None; all of them with the classifier's odds, best first). `open_`: a machine's
    panel is open, so "and the price?" is about that machine."""
    if _NOT_OURS.search(q.text):
        return None, []
    p = classify.probabilities(q)
    hits = {h.id: h for h in search.match(q)}
    ranked = sorted(((p[h.id], h) for h in hits.values()), key=lambda x: -x[0])
    if not named and _all_well(q):
        return hits["alerts"], [(1.0, hits["alerts"]), *ranked]
    odds, best = ranked[0]
    if q.lang and best.id in ("why", "status", "cause"):  # "what is wrong with it" is why it is red
        if best.id == "cause" and not _same_thing(q, best, True):
            best = hits["why"]
        odds = max(odds, p["why"] + p["status"] + (p["cause"] if best.id == "why" else 0))
    if (
        q.lang and best.id == "place" and "who" in q.concepts
    ):  # "who comes for Loom 4", with a "come" we do not know
        return hits["who"], ranked
    if q.lang and named and best.id in ("cost_wait", "risk_money"):  # "how much do I lose": either answers it
        odds = max(odds, p["cost_wait"] + p["risk_money"])
    if q.lang and named and "ok" in q.concepts and q.concepts <= _FINE:
        return (
            hits["status"],
            ranked,
        )  # "is Pump 1 running well?", also with a word for "running" we do not know
    if q.lang and named and "howlong" in q.concepts and q.concepts <= _LASTS and not q.unknown:
        return hits["time_left"], ranked  # "Loom 4, how many days more?"
    if q.lang and named and {"alert", "why"} <= q.concepts <= _WHY_RED:
        return hits["why"], ranked  # "why did the alert come for Loom 4", also with a "come" we do not know
    if best.id == "run_until" and not named and not q.concepts & _RUNS:
        return None, ranked  # "will it rain tomorrow?": a day alone is not about a machine
    if q.lang and {"stopmachine", "startmachine"} & q.concepts and "dhadkan" in q.concepts:
        return hits["can_it_stop"], ranked  # "can Dhadkan stop the machine?"
    if {"stopmachine", "startmachine"} & q.concepts and best.id in ("stop_it", "do_now"):
        asks = _ASKS.search(q.text) or (q.lang and ("do" in q.concepts or re.search(r"[?？؟]", q.text)))
        return hits["do_now" if asks else "stop_it"], ranked  # "should I stop it?" asks, "stop it" orders
    if (
        odds < SURE
        and named
        and "repair" in q.concepts
        and {"howmuch", "cost"} & q.concepts
        and not q.concepts & {"warranty", "insurance", "claim"}
    ):
        return hits["cost_fix"], ranked  # "its belt is loose, how much to fix it"
    if p["none"] > odds:
        odds = 0.0
    if odds < SURE:  # not sure: a question whose words match a known one may still pass
        near = [
            h
            for h in hits.values()
            if _lexical(h) and (p[h.id] >= AGREE or (open_ and len(q.units) <= 2 and h.needs == "machine"))
        ]
        if not near:
            return None, ranked
        best = max(near, key=lambda h: h.mix + p[h.id] + 0.2 * (open_ and h.needs == "machine"))
    elif (strange := classify.odd(q)) and (
        odds < (0.8 if q.lang else VERY) or not (named or (q.lang and _enough(q, strange)))
    ):
        return None, ranked
    if not _same_thing(q, best, named or q.refers) or (odds < VERY and search.pulls_away(q, best)[0] > PULL):
        return None, ranked
    return best, ranked


_FINE_WORD = re.compile(r"th?[iey]+k")  # ठीक, theek: "fine", and also "repair"


def _all_well(q: Parsed) -> bool:
    """ "Is everything fine in the factory today?", also with one word that was heard badly: it asks about the whole shed,
    and its "fine" is no yes to an alert."""
    shed = "factory" in q.concepts
    fine = any("ok" in u.concepts or _FINE_WORD.match(langs.latin(u.surface)) for u in q.units if u.concepts)
    rest = q.concepts - {"overall", "factory", "ok", "repair", "status", "machine", "whatis"}
    return ("overall" in q.concepts or (shed and fine)) and not rest and not q.day and len(q.unknown) <= shed


_FINE = words.QUESTION | {"ok", "machine", "pump", "loom", "fan", "mill", "run", "left", "work", "status"}
_LASTS = frozenset({"howlong", "machine", "pump", "loom", "fan", "mill", "run", "left"})
_WHY_RED = frozenset({"alert", "why", "come", "machine", "pump", "loom", "fan", "mill", "sound", "status"})
_RUNS = frozenset({"run", "left", "until", "break", "ok", "wait", "safe", "stopmachine", "machine"})


def _enough(q: Parsed, strange: list[str]) -> bool:
    """One word that this language's list lacks, beside a part and what is asked about it ("how much grease to <put> in
    a bearing"): the rest says enough."""
    return (
        len(strange) == 1 and bool(q.concepts & PARTS) and len(q.concepts - words.QUESTION - {"machine"}) >= 2
    )


def _lexical(h: search.Hit) -> bool:
    return h.score >= SCORE and h.recall >= RECALL and h.precision >= PRECISION and h.sem >= SEM


def offers(
    w: World, mid: str | None, lang: str, ranked: list[tuple[float, search.Hit]]
) -> list[dict[str, str]]:
    """Up to three known questions that are close to this one, for "Did you mean ...?": [{id, text}]."""
    out = []
    for odds, h in ranked[:3]:
        if odds < OFFER or (h.needs == "machine" and not mid) or not readable(h.id, lang):
            continue
        out.append(button(w, h.id, mid if h.needs == "machine" else None, lang))
    return out


def _which(w: World, mids: list[str], lang: str) -> Out:
    """Ask which machine is meant rather than guess."""
    many = mids or w.flagged() or list(w.machines)
    lst = w.names(many[:6], lang, full=True) + (" …" if len(many) > 6 else "")
    names = [w.name(x, "en", full=True) for x in many]
    return Out([say("which", lang, list=lst)], [("Machines on this screen", ", ".join(names))])


def _missing(w: World, asked: str, lang: str) -> Out:
    """The machine asked about is not here; these are."""
    mids = list(w.machines)
    return Out([say("no_machine", lang, asked=asked, list=w.names(mids, lang, True))], [("Machines on this screen", w.names(mids, "en", True))])  # fmt: skip


def _choose(w: World, q: Parsed, ctx: str | None) -> tuple[str | None, list[str], str | None]:
    """(the machine meant, or None; the candidates; a name that does not exist here)."""
    got, missing = w.find(q)
    if missing:
        return None, [], missing
    if len(got) == 1:
        return got[0], got, None
    if got:
        if ctx in got:  # "the pump" while Pump 1 (Gupta) is open
            return ctx, got, None
        hot = [m for m in got if w.machines[m]["status"] in FLAGGED]
        exact = any(n is not None for _, n, _ in q.kinds)
        return (hot[0] if len(hot) == 1 and not exact else None), got, None
    if ctx in w.machines:
        return ctx, [], None
    hot = w.flagged()
    return (hot[0] if len(hot) == 1 else None), [], None


def _premise(w: World, mid: str, lang: str, q: Parsed, out: Out) -> Out:
    """ "Loom 4's gearbox is broken, what will it cost?": say first what was measured, before a price for something else."""
    f, c = w.fault(mid), w.card(mid)
    other = [
        u.surface for u in q.units if u.concepts & PARTS and not u.concepts & FAULT_PARTS.get(f or "", set())
    ]
    if f and c and c.get("fault") and other:
        out.text.insert(0, say("other_part", lang, m=w.name(mid, lang), fault=c["name"][lang], word=other[0]))
        out.facts.append((f"{w.name(mid, 'en')}: named fault", c["name"]["en"]))
    return out


def _small_talk(q: Parsed, lang: str) -> tuple[str, Out] | None:
    """Greetings, a bare "yes" and a bare "bearing": answered, never guessed at."""
    if _YES.fullmatch(
        q.text.strip()
    ):  # a yes in a chat is no approval: that is the button's and the coded reply's job
        return "no_yes_here", Out([say("no_yes_here", lang)])
    cs = [u.concepts for u in q.units]
    if cs and all(c & {"hello", "thanks", "help", "you", "dhadkan"} for c in cs):
        if "thanks" in q.concepts:
            return "hello", Out([say("thanks", lang)])
        if {"hello", "help"} & q.concepts:
            return "hello", Out([say("hello", lang)])
    if len(cs) == 1 and cs[0] & PARTS and len(words.tokens(q.text)) <= 2:
        return "narrow", Out([say("narrow", lang, word=q.units[0].surface)])
    return None


def _from_notes(q: Parsed, lang: str, client: Any) -> tuple[Out | None, str, dict[str, Any]]:
    """Granite writes from the retrieved notes and the checks keep what they support. (answer, engine, trace)

    Without Granite nothing is answered here. Quoting the nearest note sentence was tried: on the development
    questions all 8 quotes it gave were near the topic and beside the question: the generic answer to avoid.
    """
    found, how = search.retrieve(q)
    trace: dict[str, Any] = {"search": how, "retrieved": [{"id": c["id"], "recall": round(c["recall"], 2)} for c in found]}  # fmt: skip
    if not found or (found[0]["recall"] < 0.45 and not any(c["recall"] >= 0.45 for c in found)):
        return None, "none", trace
    lines, ids = [], []
    for c in found[:5]:
        for s in c["sentences"]:
            lines.append(s)
            ids.append(c["id"])
    got = (
        granite.answer(q.text, lines, client or None)
        if client or (client is None and provider.available())
        else None
    )
    if got is not None:
        trace["granite"] = {k: got[k] for k in ("answerable", "dropped", "judge")}
        if got["sentences"]:
            text = " ".join(s["text"] for s in got["sentences"])
            used = sorted({i for s in got["sentences"] for i in s["evidence"]})
            shown = text if lang == "en" else say("from_notes", lang, text=text)
            return Out([shown], [("note:" + ids[i - 1], lines[i - 1]) for i in used]), provider.NAME, trace
        return None, provider.NAME, trace
    return None, "none", trace


def _title(cid: str) -> str:
    return str(search.section(cid)["title"])


def _sources(out: Out) -> list[dict[str, Any]]:
    """What the answer rests on, for the "From" line: [{label, quote}]."""
    src: list[dict[str, Any]] = []
    for label, text in out.facts:
        if label.startswith("note:"):
            cid = label[5:]
            src.append({"label": _title(cid), "quote": text, "id": cid})
        else:
            src.append({"label": label, "quote": text, "id": "live"})
    for cid in out.cards:
        src.append(
            {"label": _title(cid), "quote": search.section(cid)["text"].split(" (Source:")[0], "id": cid}
        )
    return src


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"([.!?।])\1+", r"\1", text)
    return re.sub(r"([.!?] )([a-z])", lambda m: m.group(1) + m.group(2).upper(), text[:1].upper() + text[1:])


def _read(w: World, text: str, lang: str) -> Parsed:
    """The question, with factory and owner names ("Gupta", "Chakan") read as saying which machine, not as content."""
    q = reader.read(text, lang)
    if q.lang:  # "குப்தா", "ਗੁਪਤਾ": the factory's name in letters it is not written in here
        names = {
            langs.skeleton(n): (fid, n.lower())
            for fid, f in w.factories.items()
            for n in f["name"].split()[:1]
        }
        for i, u in enumerate(q.units):
            if u.kind == "unknown" and len(k := langs.skeleton(u.surface)) >= 3:
                said = langs.latin(
                    u.surface
                )  # "ಚಿನ್ನದ" (of gold) has the consonants of Shinde and does not sound like it
                hit = [f for key, (f, n) in names.items() if len(key) >= 3 and k.startswith(key) and SequenceMatcher(None, said[: len(n) + 1], n).ratio() > 0.65]  # fmt: skip
                if hit:
                    q.factory, q.units[i] = hit[0], Unit("machine", u.surface)
    who = {t for f in w.factories.values() for k in ("name", "name_local", "area", "area_local") for t in words.tokens(str(f.get(k) or ""))}  # fmt: skip
    q.units = [
        Unit("machine", u.surface) if u.kind in ("word", "unknown") and u.surface in who else u
        for u in q.units
    ]
    return q


def _one(
    w: World, text: str, asked: str, ctx: dict[str, Any], client: Any, pick: str | None, lang: str
) -> dict[str, Any]:
    """One question, read in the language it was asked in and answered in `lang`."""
    q = _read(w, text, asked)
    mid, cands, missing = _choose(w, q, ctx.get("machine"))
    named = bool(q.kinds and any(n is not None for _, n, _ in q.kinds)) or bool(q.mids) or (bool(cands) and mid is not None)  # fmt: skip
    trace: dict[str, Any] = {}
    topic, engine, out = "none", "none", None
    ask: list[dict[str, str]] = []
    read_as = wants = None
    bare = [u for u in q.units if u.kind != "machine"]
    if not pick and (small := _small_talk(q, lang)):
        (topic, out), engine = small, "live"
    elif (
        not pick
        and bare
        and not named
        and "machine" not in ctx
        and all(u.concepts and u.concepts <= words.QUESTION for u in bare)
    ):
        pass  # "why?", "how much?" with nothing before it
    elif (
        not pick
        and (cands or named or missing)
        and len(words.tokens(text)) <= 5
        and all(u.kind == "machine" or u.concepts & {"loom", "pump", "fan", "mill"} for u in q.units)
    ):  # just "Loom 4"
        last = ctx.get("topic")
        topic = last if last in ONE else "status"
        engine = "live"
        if missing:
            topic, out = "no_machine", _missing(w, missing, lang)
        elif mid:
            out = ONE[topic](w, mid, lang, q)
        else:
            topic, out, wants = "which", _which(w, cands, lang), topic
    else:
        h, ranked = (search.exactly(pick), []) if pick else _pick(q, named, "machine" in ctx)
        trace["odds"] = {x.id: round(o, 2) for o, x in ranked[:3]}
        if h:
            if not pick and ranked[0][0] < VERY and (mid or h.needs != "machine"):
                read_as = button(w, h.id, mid if h.needs == "machine" else None, lang)[
                    "text"
                ]  # say how it was understood
            trace["match"] = {
                "id": h.id,
                "words": round(h.score, 2),
                "meaning": round(h.sem, 2),
                "like": h.text,
            }
        if missing and (h is None or h.kind == "live"):
            topic, engine, out = "no_machine", "live", _missing(w, missing, lang)
        elif h and h.kind == "live":
            topic, engine = h.id, "live"
            if h.id == "stop_it":
                out = stop_it(w, mid if named or ctx.get("machine") else None, lang, q)
            elif h.needs == "fleet":
                out = ALL[h.id](w, lang, q)
            elif mid:
                out = _premise(w, mid, lang, q, ONE[h.id](w, mid, lang, q))
            else:
                topic, out, wants = "which", _which(w, cands, lang), h.id
        elif h:
            t, cites = notes.card_text(h.id, lang)
            topic, engine, out = h.id, "card", Out([t], cards=cites)
        else:
            out, engine, tr = _from_notes(q, lang, client)
            topic = "notes" if out else "none"
            trace |= tr
            if out is None:
                ask = offers(w, mid, lang, ranked)
    if out is None:
        word = next((u for u in q.unknown if u.isascii()), None)
        out = Out(
            [
                (
                    say("did_you_mean", lang)
                    if ask
                    else say("unknown_word", lang, word=word) if word else say("dont_know", lang)
                )
            ]
        )
        topic = "none"
    reply = _tidy(" ".join(out.text))
    sources = _sources(out)
    bad = checks.review(reply, [f"{s['label']} {s['quote']}" for s in sources], text) if topic not in ("none", "hello", "narrow", "no_yes_here") else []  # fmt: skip
    if bad:  # never send what the evidence does not carry
        trace["blocked"] = bad
        reply, sources, topic, engine, out = say("dont_know", lang), [], "none", "none", Out([])
    return {"reply": reply, "topic": topic, "engine": engine, "sources": sources, "machine": out.machine, "tab": out.tab,
            "approve": out.approve, "offers": ask, "wants": wants, "read_as": read_as if topic != "none" else None, "trace": trace}  # fmt: skip


def _parts(text: str, lang: str) -> list[str]:
    """ "Why is it red and what will it cost?" is two questions, when each half is one on its own."""
    bits = [b.strip(" ,.") for b in _SPLIT.split(text) if b and b.strip(" ,.?")]
    if not 2 <= len(bits) <= 3:
        return [text]
    tops = []
    for b in bits:
        h, ranked = _pick(reader.read(b, lang), True)
        if h is None or (ranked[0][0] < SURE and h.score < 0.75):
            return [text]
        tops.append(h.id)
    return bits if len(set(tops)) == len(tops) else [text]


def _answers(
    w: World, text: str, lg: str, ctx: dict[str, Any], client: Any, pick: str | None, own: str
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """(the answers to one message read as `lg`, the context after it, the language they are written in): one language
    for the whole reply, `own` or the nearest to it that has all of it."""
    parts = [text] if pick else _parts(text, lg)
    for said in langs.nearest(own):
        try:
            rows, now = [], dict(ctx)
            for part in parts:
                r = _one(w, part, lg, now, client, pick, said)
                if r["machine"]:
                    now["machine"] = r["machine"]
                rows.append(r)
            return rows, now, said
        except langs.Missing:
            continue
    raise AssertionError("English has every answer")


def answer(live: Any, text: str, lang: str | None = None, context: dict[str, Any] | None = None, role: str = "viewer",
           client: Any = None, pick: str | None = None, factory: str | None = None, say_in: str | None = None,
           world: World | None = None, spoken: bool = False) -> dict[str, Any]:  # fmt: skip
    """The answer for the screen and for WhatsApp. `context`: {"machine", "topic"} of the last answer or the open panel.
    `pick`: the id of a pressed button (live.button), so the question need not be recognised again.
    `factory`: only this factory's machines exist for the one who asks. `client`: False for "without Granite".
    `say_in`: answer in this language, not in the question's (a voice reads Hindi in its own letters).
    `world`: the moment to answer about, so two wordings of one answer hold the same figures.
    `spoken`: heard as `lang`, so it is read in that language first, however much its letters look like Hindi.
    """
    text = re.sub(r"\s+", " ", text or "").strip()[:MAX_CHARS]
    w, ctx = world or World(live, role, factory), dict(context or {})
    if ctx.get("machine") not in w.machines:
        ctx.pop("machine", None)
    pick = pick if pick in search.topics() or pick in search.cards() else None
    guesses = [lang] if pick and lang in LANGS else languages(text, lang)
    if spoken and lang in guesses:
        guesses = [lang, *(x for x in guesses if x != lang)]
    lg = guesses[0]
    rows, now, said = _answers(w, text, lg, ctx, client, pick, say_in or lg)
    for other in guesses[
        1:3
    ]:  # not understood as Hindi: the same letters also write Bhojpuri, Dogri, Haryanvi ...
        if any(r["topic"] != "none" for r in rows):
            break
        tell = (
            guesses[0] if langs.clearly(text, guesses[0], other) else other
        )  # one Sanskrit word in a Hindi question
        again = _answers(w, text, other, ctx, client, pick, say_in or tell)
        if any(r["topic"] != "none" for r in again[0]):
            lg, (rows, now, said) = tell, again
    ctx, lg = now, say_in or lg
    good = [r for r in rows if r["topic"] != "none"] or rows[:1]
    first = good[0]
    src: list[dict[str, Any]] = []
    for r in good:
        src += [s for s in r["sources"] if s not in src]
    mid = next((r["machine"] for r in good if r["machine"]), None)
    known = first["topic"] != "none"
    lead = [] if said == lg else [say("borrowed", lg, lang=langs.NAMES[said])]
    return {
        "reply": " ".join([*lead, *(r["reply"] for r in good)]),
        "lang": lg,
        "said_in": said,
        "known": known,
        "topic": first["topic"],
        "engine": first["engine"],
        "machine": mid,
        "tab": first["tab"],
        "approve": any(r["approve"] for r in good),
        "read_as": first["read_as"] if len(good) == 1 else None,
        "sources": src,
        "offers": first["offers"],  # "did you mean ...?"
        "wants": first["wants"],  # the question that waits for a machine's name
        "suggestions": first["offers"] or suggest(w, mid or ctx.get("machine"), lg, skip=first["topic"]),
        "trace": [{"topic": r["topic"], **r["trace"]} for r in rows],
    }


def first_questions(live: Any, lang: str, machine: str | None = None) -> list[dict[str, str]]:
    """Three questions that have an answer now, in this language, to press before anything was asked."""
    w = World(live)
    return suggest(w, machine if machine in w.machines else None, lang)
