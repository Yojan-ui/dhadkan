"""The owner answers an alert by voice note ("haan, kal bulao"), in their own language, and Dhadkan understands it.

voice note -> speech-to-text (server/stt.py: IndicConformer / Whisper / opt-in Sarvam)
           -> what the owner wants (understand(): word lists in server/voice_intents.yaml, by rules; local Granite
              only for a transcript the rules cannot read, and its answer is checked against a fixed list)
           -> echo back: "Maine suna: '...'. Kya mistri kal bulaun? Haan boliye ya 1 bhejiye." (text + voice note)
           -> only the owner's confirmation books (the same logged approval as a typed 1).

Why an echo: speech-to-text mishears, more so on a factory floor, so a voice note never books a paid visit on
its own. "Nahi / baad mein" is acted on at once (nothing is spent) unless the alert is Stop-now or Replace, where
Dhadkan asks once more. "Band karo" gets the usual answer: only the owner can stop a machine; nothing here can.
Questions and sound descriptions take the paths they always took (owner agent / weak label).
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import cache
from typing import TYPE_CHECKING, Any

import yaml

from . import regional
from .config import ROOT

if TYPE_CHECKING:
    from .owner_alerts import OwnerAlerts

FILE = ROOT / "server" / "voice_intents.yaml"
FIELDS = ("yes", "call", "no", "later", "today", "tomorrow", "day_after", "stop", "details", "claim")
NEAR = 2  # a "no" word this many words from a "call" word negates it ("mat bulao", "கூப்பிட வேண்டாம்")
PENDING_S = 6 * 3600  # an unanswered "shall I call the mechanic?" lapses after this
SEVERE = ("stop_now", "replace")  # a "not now" on these alerts is asked once more
# Indic letters with their vowel signs (as server/notify/service.WORD), plus Latin letters and digits
WORD = re.compile(r"[\wऀ-ॣ०-ൿؐ-ًؚ-ٰٟۖ-ۭ᱐-ᱽꯣ-ꯪ꯬꯭]+")
# the languages whose words are always listened for: owners mix English and Roman Hindi into every language
ALWAYS = ("en", "hi_latn")


def norm(text: str) -> str:
    """Lower case, NFC, apostrophes dropped (don't -> dont), so a spoken phrase matches the list."""
    return unicodedata.normalize("NFC", (text or "").lower()).replace("'", "").replace("’", "")


def tokens(text: str) -> list[str]:
    return WORD.findall(norm(text))


@cache
def lexicon() -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    # YAML 1.1 reads the keys yes: / no: as booleans
    return {c: {{True: "yes", False: "no"}.get(k, k): v for k, v in b.items()} for c, b in raw.items()}


def langs_for(lang: str | None, heard: str | None = None) -> list[str]:
    """The word lists to listen with: the owner's language, its fallbacks, what the recogniser heard, then
    English and Roman Hindi. Lists of unrelated languages are left out ("हो" is yes in Marathi, not Hindi)."""
    out: list[str] = []
    for c in (lang, heard):
        if not c:
            continue
        chain = regional.chain(c) if c in regional.codes() else []
        out += [c, *chain]
        if c in ("hi", "hi_latn", "bho", "raj", "hne", "bgc", "mai", "doi"):
            out += ["hi", "ur"]  # Whisper writes Hindi speech in Devanagari or in Urdu script
    lex = lexicon()
    seen: list[str] = []
    for c in [*out, *ALWAYS]:
        if c in lex and c not in seen:
            seen.append(c)
    return seen


def _matches(word: str, tok: str) -> bool:
    if word.startswith("="):
        return tok == word[1:]
    return tok == word or (len(word) >= 3 and tok.startswith(word))


def find(words: list[str], toks: list[str]) -> list[tuple[int, int, str]]:
    """Every place a list entry (word or phrase) occurs: (first token, last token, entry)."""
    hits = []
    for entry in words:
        exact = entry.startswith("=")
        parts = [("=" + p) if exact else p for p in tokens(entry.lstrip("="))]
        n = len(parts)
        for i in range(len(toks) - n + 1) if n else ():
            if all(_matches(parts[k], toks[i + k]) for k in range(n)):
                hits.append((i, i + n - 1, entry.lstrip("=")))
    return hits


def understand(text: str, lang: str | None = None, heard: str | None = None) -> dict[str, Any]:
    """What a spoken (or typed) reply to an alert means.

    -> {intent: book | later | details | claim | stop | question | sound | unclear | none,
        call: the owner named the mechanic ("bulao", not only "haan"), when: today | tomorrow | day_after | None,
        hint: for unclear, what it looked like, words: [[field, word], ...] (the "why"), langs: lists used}
    """
    from .folk import extract, load_lexicon
    from .notify.service import parse_choice
    from .owner_alerts import is_question

    toks = tokens(text)
    lex = lexicon()
    used = langs_for(lang, heard)
    hits: dict[str, list[tuple[int, int, str]]] = {f: [] for f in FIELDS}
    for c in used:
        for f in FIELDS:
            hits[f] += find(lex[c].get(f) or [], toks)
    words = sorted({(f, w) for f, hs in hits.items() for _, _, w in hs})
    out: dict[str, Any] = {"text": text, "intent": "none", "call": False, "when": None, "hint": None,
                           "words": [list(x) for x in words], "langs": used}  # fmt: skip
    if hits["day_after"]:
        out["when"] = "day_after"
    elif hits["tomorrow"]:
        out["when"] = "tomorrow"
    elif hits["today"] and not hits["later"]:
        out["when"] = "today"

    no_at = [i for s, e, _ in hits["no"] for i in range(s, e + 1)]
    call_pos = [(s, e) for s, e, _ in hits["call"] if not any(s - NEAR <= i <= e + NEAR for i in no_at)]
    negated_call = len(call_pos) < len(hits["call"])
    positive = bool(hits["yes"] or call_pos)
    negative = bool(hits["no"] or hits["later"] or negated_call)
    out["call"] = bool(call_pos)

    if not toks:
        return out
    if len(toks) <= 2 and not any(hits.values()):  # "1", "३", "details": the typed reply words still count
        choice = parse_choice(text)
        if choice:
            out["intent"] = choice
            return out
    if hits["stop"]:
        out["intent"] = "stop"
    elif positive and negative:
        out["intent"], out["hint"] = "unclear", "both"
    elif positive:
        out["intent"] = "book"
    elif negative:
        out["intent"] = "later"
    elif hits["claim"]:
        out["intent"] = "claim"
    elif hits["details"]:
        out["intent"] = "details"
    elif is_question(text):
        out["intent"] = "question"
    elif extract(text, load_lexicon()):
        out["intent"] = "sound"
    elif out["when"]:
        out["intent"], out["hint"] = "unclear", "book"  # "kal" alone: tomorrow what? ask
    else:
        out["intent"] = "unclear"
    return out


GRANITE_INTENTS = ("book", "later", "details", "claim", "stop", "question", "sound", "unclear")


def granite_intent(text: str, lang: str, client: Any = None) -> dict[str, Any] | None:
    """A second look by the local Granite model, only for a transcript the word lists could not read. Its
    answer must be one of GRANITE_INTENTS, and a "book" still waits for the owner's confirmation."""
    from . import provider

    client = client or provider.make_client()
    if client is None:
        return None
    schema = {"type": "object", "additionalProperties": False, "required": ["intent", "when"],
              "properties": {"intent": {"type": "string", "enum": list(GRANITE_INTENTS)},
                             "when": {"type": "string", "enum": ["today", "tomorrow", "day_after", "none"]}}}  # fmt: skip
    try:
        resp = client.messages.create(
            model=provider.chat_model(), max_tokens=200,
            output_config={"format": {"type": "json_schema", "schema": schema}},
            system=("A small-factory owner in India got a WhatsApp alert about a machine that asks: call a mechanic? "
                    "They answered with a voice note, transcribed below (it may be misheard). Say what they want: "
                    "book (call the mechanic), later (not now / no), details, claim (warranty or insurance), stop "
                    "(they want the machine stopped), question, sound (they describe the machine's sound), or "
                    "unclear. Choose unclear rather than guess."),
            messages=[{"role": "user", "content": f"Language: {lang}. Transcript: {text}"}],
        )  # fmt: skip
        got = json.loads("".join(b.text for b in resp.content if getattr(b, "type", "") == "text"))
        assert got["intent"] in GRANITE_INTENTS
    except Exception:
        return None
    return {"intent": got["intent"], "when": None if got.get("when") == "none" else got.get("when")}


# ---------------------------------------------------------------------- what Dhadkan says back
ECHO: dict[str, dict[str, str]] = {
    "heard": {
        "en": "I heard: “{heard}”.",
        "hi_latn": "Maine suna: “{heard}”.",
        "hi": "मैंने सुना: “{heard}”।",
        "mr": "मी ऐकले: “{heard}”.",
        "gu": "મેં સાંભળ્યું: “{heard}”.",
    },
    "ask_book": {
        "en": "Shall I call a mechanic for {machine}{when}? Say yes, or send 1.",
        "hi_latn": "Kya {machine} ke liye mistri {when}bulaun? Haan boliye, ya 1 bhejiye.",
        "hi": "क्या {machine} के लिए मिस्त्री {when}बुलाऊँ? हाँ बोलिए, या 1 भेजिए।",
        "mr": "{machine} साठी मिस्त्री {when}बोलवू का? हो म्हणा, किंवा 1 पाठवा.",
        "gu": "{machine} માટે મિસ્ત્રી {when}બોલાવું? હા બોલો, અથવા 1 મોકલો.",
    },
    "ask_later": {
        "en": "Are you sure you do not want a mechanic now? {machine} needs urgent attention. If sure, say no or send 2. "
              "To call one, say yes, call.",
        "hi_latn": "Pakka abhi mistri nahi bulana? {machine} ko turant dhyan chahiye. Pakka ho to nahi boliye ya 2 "
                   "bhejiye. Bulana ho to haan, bulao boliye.",
        "hi": "पक्का अभी मिस्त्री नहीं बुलाना? {machine} को तुरंत ध्यान चाहिए। पक्का हो तो नहीं बोलिए या 2 भेजिए। "
              "बुलाना हो तो हाँ, बुलाओ बोलिए।",
        "mr": "नक्की आत्ता मिस्त्री नको? {machine} कडे लगेच लक्ष द्यायला हवे. नक्की असेल तर नको म्हणा किंवा 2 पाठवा. "
              "बोलवायचा असेल तर हो, बोलवा म्हणा.",
        "gu": "પાકું હમણાં મિસ્ત્રી નથી બોલાવવો? {machine} પર તરત ધ્યાન જોઈએ. પાકું હોય તો ના બોલો અથવા 2 મોકલો. "
              "બોલાવવો હોય તો હા, બોલાવો બોલો.",
    },
    "booked": {
        "en": "OK, calling a mechanic for {machine}. You will get updates here.",
        "hi_latn": "Theek hai, {machine} ke liye mistri bula rahe hain. Aage ki khabar yahin milegi.",
        "hi": "ठीक है, {machine} के लिए मिस्त्री बुला रहे हैं। आगे की ख़बर यहीं मिलेगी।",
        "mr": "ठीक आहे, {machine} साठी मिस्त्री बोलवत आहोत. पुढची माहिती इथेच मिळेल.",
        "gu": "ઠીક છે, {machine} માટે મિસ્ત્રી બોલાવીએ છીએ. આગળની માહિતી અહીં મળશે.",
    },
    "later_done": {
        "en": "OK, no mechanic for now. Dhadkan keeps listening to {machine} and will tell you if it changes.",
        "hi_latn": "Theek hai, abhi mistri nahi bulaya. Dhadkan {machine} ko sunta rahega aur badla to batayega.",
        "hi": "ठीक है, अभी मिस्त्री नहीं बुलाया। Dhadkan {machine} को सुनता रहेगा और बदला तो बताएगा।",
        "mr": "ठीक आहे, आत्ता मिस्त्री बोलवला नाही. Dhadkan {machine} ऐकत राहील आणि बदल झाला तर सांगेल.",
        "gu": "ઠીક છે, હમણાં મિસ્ત્રી નથી બોલાવ્યો. Dhadkan {machine} ને સાંભળતું રહેશે અને બદલાશે તો જણાવશે.",
    },
    "unclear": {
        "en": "Sorry, I did not understand. To call a mechanic say yes, call. Otherwise say no. Or send 1 or 2.",
        "hi_latn": "Maaf kijiye, samajh nahi aaya. Mistri bulana ho to haan, bulao boliye. Nahi to nahi boliye. "
                   "Ya 1 ya 2 bhejiye.",
        "hi": "माफ़ कीजिए, समझ नहीं आया। मिस्त्री बुलाना हो तो हाँ, बुलाओ बोलिए। नहीं तो नहीं बोलिए। या 1 या 2 भेजिए।",
        "mr": "माफ करा, समजले नाही. मिस्त्री बोलवायचा असेल तर हो, बोलवा म्हणा. नाहीतर नको म्हणा. किंवा 1 किंवा 2 पाठवा.",
        "gu": "માફ કરશો, સમજાયું નહીં. મિસ્ત્રી બોલાવવો હોય તો હા, બોલાવો બોલો. નહીં તો ના બોલો. અથવા 1 કે 2 મોકલો.",
    },
    "stop": {
        "en": "Stopping a machine is only your decision. Dhadkan cannot stop or start any machine. If it must stop, "
              "switch it off yourself. I have noted your message.",
        "hi_latn": "Machine band karna sirf aapka faisla hai. Dhadkan kisi machine ko band ya chalu nahi kar sakta. "
                   "Band karni ho to khud switch se band kijiye. Maine yeh note kar liya hai.",
        "hi": "मशीन बंद करना सिर्फ़ आपका फ़ैसला है। Dhadkan किसी मशीन को बंद या चालू नहीं कर सकता। बंद करनी हो तो खुद "
              "स्विच से बंद कीजिए। मैंने यह नोट कर लिया है।",
        "mr": "मशीन बंद करणे हा फक्त तुमचा निर्णय आहे. Dhadkan कोणतीही मशीन बंद किंवा चालू करू शकत नाही. बंद करायची असेल "
              "तर स्वतः स्विचने बंद करा. मी हे नोंदवले आहे.",
        "gu": "મશીન બંધ કરવું ફક્ત તમારો નિર્ણય છે. Dhadkan કોઈ મશીન બંધ કે ચાલુ કરી શકતું નથી. બંધ કરવું હોય તો જાતે "
              "સ્વિચથી બંધ કરો. મેં આ નોંધી લીધું છે.",
    },
    "ask_option": {
        "en": 'Did you mean: {label}? Say yes, or send {how}.',
        "hi_latn": 'Aapka matlab: {label}? Haan boliye, ya {how} bhejiye.',
        "hi": 'आपका मतलब: {label}? हाँ बोलिए, या {how} भेजिए।',
        "mr": 'तुम्हाला म्हणायचे आहे: {label}? हो म्हणा, किंवा {how} पाठवा.',
        "gu": 'તમારો મતલબ: {label}? હા બોલો, અથવા {how} મોકલો.',
    },
    "unclear_option": {
        "en": 'Sorry, I did not understand. Say yes or no, or send {how}.',
        "hi_latn": 'Maaf kijiye, samajh nahi aaya. Haan ya nahi boliye, ya {how} bhejiye.',
        "hi": 'माफ़ कीजिए, समझ नहीं आया। हाँ या नहीं बोलिए, या {how} भेजिए।',
        "mr": 'माफ करा, समजले नाही. हो किंवा नको म्हणा, किंवा {how} पाठवा.',
        "gu": 'માફ કરશો, સમજાયું નહીં. હા કે ના બોલો, અથવા {how} મોકલો.',
    },
    "noted_sound": {
        "en": 'I noted this as how {machine} sounds. To call a mechanic, say yes, call, or send 1.',
        "hi_latn": 'Ise {machine} ki aawaz ke roop mein note kar liya. Mistri bulana ho to haan, bulao boliye ya 1 bhejiye.',
        "hi": 'इसे {machine} की आवाज़ के रूप में नोट कर लिया। मिस्त्री बुलाना हो तो हाँ, बुलाओ बोलिए या 1 भेजिए।',
        "mr": 'हे {machine} चा आवाज म्हणून नोंदवले. मिस्त्री बोलवायचा असेल तर हो, बोलवा म्हणा किंवा 1 पाठवा.',
        "gu": 'આને {machine} ના અવાજ તરીકે નોંધી લીધું. મિસ્ત્રી બોલાવવો હોય તો હા, બોલાવો બોલો અથવા 1 મોકલો.',
    },
    "not_heard": {
        "en": 'I could not hear that voice note clearly. Please send it again, or type your answer.',
        "hi_latn": 'Voice note saaf sunai nahi diya. Phir se bhejiye, ya jawab likh dijiye.',
        "hi": 'वॉइस नोट साफ़ सुनाई नहीं दिया। फिर से भेजिए, या जवाब लिख दीजिए।',
        "mr": 'व्हॉइस नोट नीट ऐकू आली नाही. पुन्हा पाठवा, किंवा उत्तर लिहा.',
        "gu": 'વૉઇસ નોટ બરાબર સંભળાઈ નહીં. ફરી મોકલો, અથવા જવાબ લખો.',
    },
}  # fmt: skip
WHEN: dict[str, dict[str, str]] = {
    "today": {"en": " today", "hi_latn": "aaj ", "hi": "आज ", "mr": "आज ", "gu": "આજે "},
    "tomorrow": {"en": " tomorrow", "hi_latn": "kal ", "hi": "कल ", "mr": "उद्या ", "gu": "કાલે "},
    "day_after": {"en": " the day after tomorrow", "hi_latn": "parson ", "hi": "परसों ", "mr": "परवा ",
                  "gu": "પરમ દિવસે "},
}  # fmt: skip
for _k, _t in ECHO.items():
    regional.extend(_t, "voice_reply", _k)
for _k, _t in WHEN.items():
    regional.extend(_t, "voice_reply", "when", _k)


def say(key: str, lang: str, **kw: Any) -> str:
    t = ECHO[key]
    return (t.get(lang) or t["en"]).format(**kw)


def when_words(when: str | None, lang: str) -> str:
    return (WHEN[when].get(lang) or WHEN[when]["en"]) if when in WHEN else ""


# ---------------------------------------------------------------------- the owner's pending confirmation
PENDING = """
CREATE TABLE IF NOT EXISTS voice_pending (phone TEXT PRIMARY KEY, alert INTEGER, intent TEXT, when_ TEXT,
  heard TEXT, asked REAL, asks INTEGER);
"""


def _digits(phone: str) -> str:
    return "".join(c for c in str(phone) if c.isdigit())


class VoiceReplies:
    """Voice-note answers to an owner's open alert. Holds one pending question per phone."""

    def __init__(self, alerts: OwnerAlerts) -> None:
        self.a = alerts
        self.db = alerts.notifier.db
        self.db.executescript(PENDING)
        self.db.commit()

    def pending(self, phone: str, alert_id: int) -> dict[str, Any] | None:
        r = self.db.execute("SELECT * FROM voice_pending WHERE phone=?", (_digits(phone),)).fetchone()
        if r is None or r["alert"] != alert_id or self.a.notifier.clock() - r["asked"] > PENDING_S:
            return None
        return dict(r)

    def _ask(
        self, phone: str, a: dict[str, Any], intent: str, when: str | None, heard: str, asks: int
    ) -> None:
        self.db.execute("INSERT OR REPLACE INTO voice_pending VALUES (?,?,?,?,?,?,?)",
                        (_digits(phone), a["id"], intent, when, heard, self.a.notifier.clock(), asks))  # fmt: skip
        self.db.commit()

    def _clear(self, phone: str) -> None:
        self.db.execute("DELETE FROM voice_pending WHERE phone=?", (_digits(phone),))
        self.db.commit()

    def _name(self, mid: str, lang: str) -> str:
        m = self.a.live.c.machines.get(mid) or {}
        return str(
            m.get("name_local") if lang in ("hi", "mr") and m.get("name_local") else m.get("name", mid)
        )

    def _send(self, a: dict[str, Any], keys: list[str], kw: dict[str, Any], kind: str) -> dict[str, Any]:
        lang = a["lang"]
        if kw.get("typed"):  # the owner sees their own typed words: no "I heard", and no voice note
            body = " ".join(say(k, lang, **kw) for k in keys if k != "heard")
            return self.a.notifier.send(machine=a["machine"], factory=a["factory"], severity=a["severity"],
                                        to=a["to_phone"], lang=lang, body=body, kind=kind, parent=a["id"])  # fmt: skip
        body = " ".join(say(k, lang, **kw) for k in keys)
        spoken_lang = "hi" if lang == "hi_latn" else lang
        spoken_kw = {**kw, "machine": self._name(a["machine"], spoken_lang),
                     "when": when_words(kw.get("_when"), spoken_lang)}  # fmt: skip
        spoken = " ".join(say(k, spoken_lang, **spoken_kw) for k in keys)
        vm = self.a.voice_media(f"voice_reply_{'_'.join(keys)}", a["machine"], spoken_lang, spoken)
        return self.a.notifier.send(machine=a["machine"], factory=a["factory"], severity=a["severity"], to=a["to_phone"],
                                    lang=lang, body=body, kind=kind, parent=a["id"], media=vm)  # fmt: skip

    def handle(
        self,
        phone: str,
        a: dict[str, Any],
        text: str,
        heard: str,
        stt: dict[str, Any],
        second_opinion: Any = None,
    ) -> dict[str, Any] | None:
        """The owner's voice note `text` (or, engine "typed", their own typed words) on open alert `a`. Returns None when it is not an answer (a question or
        a sound description: the caller takes its usual path)."""
        from .ask.chat import asks, may_ask

        lang = a["lang"]
        u = understand(text, lang, heard)
        if u["intent"] == "unclear" and second_opinion is not None:  # cloud STT, if the operator opted in
            again = second_opinion()
            if again and again.get("text"):
                u2 = understand(again["text"], lang, again.get("heard"))
                if u2["intent"] not in ("unclear", "none"):
                    text, stt, u = again["text"], again, u2
        if u["intent"] in ("unclear", "none"):
            g = granite_intent(text, lang)
            if g and g["intent"] not in ("unclear", "question", "sound"):
                u = {**u, "intent": g["intent"], "when": u["when"] or g["when"], "source": "granite"}
        u.setdefault("source", "rules")
        if u["intent"] in ("question", "sound"):
            return None
        mid, sev = a["machine"], a["severity"]
        typed = stt.get("engine") == "typed"
        tag = "" if typed else "[voice] "
        kw = {"heard": text.strip()[:200], "machine": self._name(mid, lang), "typed": typed}
        pend = self.pending(phone, a["id"])
        # "should I really call him?" is no confirmation, nor is "all is well there, no?"
        tagged = may_ask(text, lang)
        question = asks(text, lang) or tagged
        intent, when = u["intent"], u["when"] or (pend or {}).get("when_")
        if intent == "later" and tagged and not pend:  # "it will rain tomorrow, no?" turns no mechanic away
            intent = "unclear"
        act: str | None = (
            None  # what Dhadkan did: booked | later | asked_book | asked_later | asked_again | ...
        )

        if intent == "stop":
            self._stop(phone, a, text)
            sent = self._send(a, ["heard", "stop"], kw, "voice_reply")
            act = "explained_stop"
        elif pend and pend["intent"] == "book" and intent == "book" and not question:
            act = "booked"
        elif pend and pend["intent"] == "later" and intent == "later":
            act = "later"
        elif pend and pend["intent"] == "later" and intent == "book" and u["call"] and not question:
            act = "booked"  # "haan, bulao" in answer to "sure you do not want a mechanic?"
        elif intent == "book":
            self._ask(phone, a, "book", when, text, 1)
            sent = self._send(a, ["heard", "ask_book"], {**kw, "when": when_words(when, lang), "_when": when},
                              "voice_confirm")  # fmt: skip
            act = "asked_book"
        elif intent == "later" and pend and pend["intent"] == "book":
            act = "later"  # "nahi" to "shall I call the mechanic?"
        elif intent == "later" and sev in SEVERE:
            self._ask(phone, a, "later", when, text, 1)
            sent = self._send(a, ["heard", "ask_later"], kw, "voice_confirm")
            act = "asked_later"
        elif intent == "later":
            act = "later"
        elif intent in ("details", "claim"):
            self._clear(phone)
            got = self.a.on_reply(phone, "3" if intent == "details" else "4")
            act = intent
            sent = {"id": (got or {}).get("alert")}
        else:  # unclear
            asks = (pend or {}).get("asks", 0) + 1
            if pend:
                self._ask(phone, a, pend["intent"], pend["when_"], pend["heard"], asks)
            sent = self._send(a, ["heard", "unclear"], kw, "voice_confirm")
            act = "asked_again"

        if act in ("booked", "later"):
            self._clear(phone)
            label = f"{tag}{text.strip()[:160]}" + (" (confirmed)" if pend else "")
            got = self.a.on_reply(phone, label, choice="book" if act == "booked" else "later",
                                  extra={"voice": not typed, "when": when, "heard_by": stt.get("engine"),
                                         "intent_source": u["source"]})  # fmt: skip
            if got is None:
                return {"alert": a["id"], "voice_reply": act, "error": "alert already answered"}
            sent = self._send(a, ["booked" if act == "booked" else "later_done"], kw, "voice_reply")
        self.a.notifier.db.execute(
            "UPDATE alerts SET last_reply=? WHERE id=?", (f"{tag}{text[:200]}", a["id"])
        )
        self.a.notifier.db.commit()
        self.a.live.event("owner_voice_reply", machine=mid, text=text, intent=intent, when=when, did=act,
                          heard_by=stt.get("engine"), intent_source=u["source"], words=u["words"])  # fmt: skip
        return {"alert": a["id"], "machine": mid, "text": text, "intent": intent, "when": when, "voice_reply": act,
                "heard_by": stt.get("engine"), "intent_source": u["source"], "words": u["words"],
                "reply_alert": (sent or {}).get("id"),
                "reply": (sent or {}).get("body")}  # fmt: skip

    # ---------------------------------------------------------------- a coded follow-up question ("1 Q4B7")
    def module_answer(self, phone: str, text: str, heard: str, stt: dict[str, Any]) -> dict[str, Any] | None:
        """A voice note while exactly one coded module question (order the part? allow?) waits for this phone and
        nothing else does: the same rules, the same echo. A yes is asked back once ("Did you mean: order it?"),
        then answered as the typed "1 Q4B7" would be; a no is answered at once (nothing is spent). None: not
        for a module question (the other paths take it)."""
        brain = getattr(self.a.live, "brain", None)
        reps = getattr(getattr(brain, "modules", None), "replies", None)
        if reps is None or not text.strip():
            return None
        factories = reps.factories_of(phone)
        mine = [q for q in reps.open_for(phone) if q["factory"] in factories] if factories else []
        if len(mine) != 1 or reps.other_open(phone, factories):
            return None
        q = mine[0]
        lang = q["lang"]
        u = understand(text, lang, heard)
        if u["intent"] in ("question", "sound", "stop", "details", "claim"):
            return None
        by = {o.get("means"): o for o in q["options"]}
        yes, no = by.get("approve"), by.get("decline")
        how = " / ".join(f"{o['n']} {q['ref']}" for o in q["options"])
        r = self.db.execute("SELECT * FROM voice_pending WHERE phone=?", (_digits(phone),)).fetchone()
        pend = (r is not None and r["intent"] == f"mod:{q['ref']}"
                and self.a.notifier.clock() - r["asked"] <= PENDING_S)  # fmt: skip
        kw = {"heard": text.strip()[:200]}
        did, chose = "asked_again", None
        if u["intent"] == "later" and no:
            chose, did = no, "declined"
        elif u["intent"] == "book" and yes and pend:
            chose, did = yes, "approved"
        elif u["intent"] == "book" and yes:
            self.db.execute("INSERT OR REPLACE INTO voice_pending VALUES (?,?,?,?,?,?,?)",
                            (_digits(phone), 0, f"mod:{q['ref']}", None, text, self.a.notifier.clock(), 1))  # fmt: skip
            self.db.commit()
            body = " ".join([say("heard", lang, **kw), say("ask_option", lang, label=yes["label"], how=how)])
            did = "asked_option"
        else:
            body = " ".join([say("heard", lang, **kw), say("unclear_option", lang, how=how)])
        if chose is not None:
            self._clear(phone)
            got = reps._answer(phone, q, int(chose["n"]), None)  # the typed "n CODE" path: logged approval
        else:
            self._note(phone, q["factory"], lang, body, f"voice_reply_{did}")
            got = {}
        self.a.live.event("owner_voice_reply", machine="-", text=text, intent=u["intent"], when=u["when"], did=did,
                          heard_by=stt.get("engine"), intent_source="rules", words=u["words"], question=q["ref"])  # fmt: skip
        return {"module_question": q["ref"], "text": text, "intent": u["intent"], "voice_reply": did,
                "heard_by": stt.get("engine"), "answer": got}  # fmt: skip

    def _note(self, phone: str, factory: str, lang: str, body: str, template: str) -> dict[str, Any]:
        """A reply that belongs to no alert (a coded question, nothing heard), in text and a voice note."""
        spoken_lang = "hi" if lang == "hi_latn" else lang
        vm = self.a.voice_media(template, "-", spoken_lang, body) if lang != "hi_latn" else []
        return self.a.notifier.send(machine="-", factory=factory, severity="info", to=phone, lang=lang, body=body,
                                    kind="voice_reply", media=vm)  # fmt: skip

    def noted_sound(self, phone: str, a: dict[str, Any], text: str) -> dict[str, Any]:
        """A voice note kept as the owner's description of the machine's sound: said back, with how to book."""
        lang = a["lang"]
        body = " ".join([say("heard", lang, heard=text.strip()[:200]),
                         say("noted_sound", lang, machine=self._name(a["machine"], lang))])  # fmt: skip
        return self._note(phone, a["factory"], lang, body, "voice_reply_noted_sound")

    def tell(self, phone: str, factory: str, lang: str, key: str, **kw: Any) -> dict[str, Any]:
        """One of the echo lines on its own (nothing heard; a sound noted), so a voice note never meets silence."""
        return self._note(phone, factory, lang, say(key, lang, **kw), f"voice_reply_{key}")

    def _stop(self, phone: str, a: dict[str, Any], text: str) -> None:
        """No tool, no action: an explanation and a log line. Nothing here can stop a machine."""
        brain = getattr(self.a.live, "brain", None)
        if brain is not None:
            case = next(
                (c["id"] for c in brain.store.cases(open_only=True) if c["machine"] == a["machine"]), None
            )
            brain.store.log("owner", "stop_requested_by_owner", case, factory=a["factory"], text=text[:200],
                            note="voice note; explained that only the owner can stop a machine; no action taken")  # fmt: skip


def coverage() -> list[dict[str, Any]]:
    """For every owner language: which recognisers hear it, how complete its word lists are, and whether the
    echo back is written in it or borrowed from its fallback language (docs/VOICE_REPLIES.md)."""
    from . import stt
    from .diagnosis import LANGS

    lex, own = lexicon(), regional.own("voice_reply")
    rows = []
    for lang in LANGS:
        echo = "own" if lang in regional.BASE or lang in own else f"from {_echo_src(lang)}"
        rows.append({"lang": lang, "stt": stt.engines(lang), "indian_model": stt.spoken(lang) in stt.INDIC,
                     "words": lex[lang]["review"], "echo": echo})  # fmt: skip
    return rows


def _echo_src(lang: str) -> str:
    own = regional.own("voice_reply")
    return next(c for c in regional.chain(lang) if c in regional.BASE or c in own)


DOES = {  # what Dhadkan would do with each intent, for the site's "try a voice reply" box (English: a screen label)
    "book": "asks back, then books the mechanic only on the owner's yes",
    "later": "no mechanic; says so (a Stop-now / Replace alert is asked once more)",
    "stop": "explains only the owner can stop a machine; logs it; nothing else",
    "details": "sends the details card (as a typed 3)",
    "claim": "sends the warranty / insurance claim steps (as a typed 4)",
    "question": "the owner agent answers in text and a voice note",
    "sound": "noted as the owner's description of the machine's sound (a weak label)",
    "unclear": "asks again: say yes, call, or no; or send 1 or 2. Never guesses",
    "none": "asks again: nothing was heard",
}


def preview(u: dict[str, Any], lang: str, machine: str = "Loom 1") -> dict[str, Any]:
    """What Dhadkan would send back for this understood reply, without sending anything."""
    intent = u["intent"] if u["intent"] in DOES else "unclear"
    kw = {"heard": (u.get("text") or "").strip()[:200], "machine": machine}
    keys = {"book": ["heard", "ask_book"], "later": ["heard", "later_done"], "stop": ["heard", "stop"],
            "unclear": ["heard", "unclear"], "none": ["unclear"]}.get(intent)  # fmt: skip
    says = " ".join(say(k, lang, **kw, when=when_words(u.get("when"), lang)) for k in keys) if keys else None
    return {"does": DOES[intent], "says": says}
