"""Read a question in any of the 31 languages into the units of words.py.

    read("லூம் 4 சரி செய்ய எவ்வளவு செலவாகும்?", "ta")   -> machine "லூம் 4", {repair}, {howmuch}, {cost}

English, Hindi, Hinglish and Marathi go to words.parse. For the other 27 each word is looked for in this order: the
language's own words (kb/ask/langs), those of its kin (Assamese also reads Bengali), the common lexicon, and last the
English words that every workshop uses in its own letters (langs.loan: "பேரிங்" is a bearing). A word none of them knows
stays "unknown", and the engine does not answer a question that hangs on it.
"""

import re

from . import langs, vectors, words
from .words import KINDS, Parsed, Unit

UNIT_FIRST = {
    "mni",
    "lus",
}  # "ni 3", "ꯅꯨꯃꯤꯠ 3": the day comes before its number, so "Loom 4 ni engzat" is Loom 4
AS_CONCEPT = {"loom": "loom", "pump": "pump", "blower": "fan", "mill": "mill"}
NUMBER = ("no", "number", "nambar", "nombar", "nombor", "nomor", "num", "नंबर", "नम्बर", "नम्बरको", "नंबरको", "क्रमांक", "নম্বর", "নাম্বার", "নং", "নম্বৰ", "ਨੰਬਰ", "નંબર", "ନମ୍ବର", "ନଂ", "நம்பர்", "எண்",
          "నంబర్", "నెంబర్", "నెం", "ನಂಬರ್", "ನಂ", "നമ്പർ", "നമ്പര്", "نمبر", "نمبرو", "ᱱᱚᱢᱵᱚᱨ", "ꯅꯝꯕꯔ")  # fmt: skip


def _scan(text: str) -> list[tuple[str, bool]]:
    """[(word, True when it is glued to the number before it: the "க்கு" of "4க்கு")]"""
    out, end, digit = [], -9, False
    t = words.norm(text).replace("'", "")
    for m in words.TOKEN.finditer(t):
        w = m.group().strip("-")
        out.append((w, digit and t[end : m.start()] in ("", "-", "‑", "–")))
        end, digit = m.end(), w[-1:].isdigit()
    return out


def _starts(word: str, entry: str, least: int = 3) -> bool:
    if entry.isascii():
        return word == entry
    word, entry = langs.short(word), langs.short(langs.stem(entry))
    return word == entry or (len(entry) >= least and word.startswith(entry))


def _alike(word: str, small: str) -> bool:
    """Two forms of one small word: करवाईं and करवाने. Four letters at least: بارش (rain) is no form of بارے (about)."""
    n = next(
        (i for i, (a, b) in enumerate(zip(word, small, strict=False)) if a != b), min(len(word), len(small))
    )
    return min(len(word), len(small)) >= 4 and n >= max(4, 0.6 * max(len(word), len(small)))


class _Reader:
    def __init__(self, text: str, lang: str) -> None:
        self.scan = _scan(text)
        self.ts = [t for t, _ in self.scan]
        self.fam = langs.family(lang)
        self.p = Parsed(text, lang=lang)
        self.numbers = {w: n for f in reversed(self.fam) for w, n in f.numbers.items()}
        self.named = -1  # where the words after a machine's name begin
        self.numword = {t for w in NUMBER for t in words.tokens(w)}

    # -------------------------------------------------------------- pieces
    def at(self, i: int) -> str:
        return self.ts[i] if 0 <= i < len(self.ts) else ""

    def kind(self, t: str) -> str | None:
        for f in self.fam:
            for w, k in f.kinds:
                if _starts(t, w):
                    return k
        if k := words._kind(t):
            return k
        got = langs.loan(t) if t and not t.isascii() else None
        return got if got in KINDS else None

    def number(self, t: str) -> int | None:
        if t.isdigit():
            return int(t) if len(t) < 4 else None
        return self.numbers.get(t) or words.ONES.get(t)

    def unit(self, t: str) -> int | None:
        """Days in a day, a week, a month."""
        for f in self.fam:
            for w, n in f.units:
                if _starts(t, w):
                    return n
        return words.day_words()[2].get(t)

    def said(self, t: str) -> int | None:
        """The number of a machine as it is spoken, with the language's own ending: "லூம் நாலுக்கு", "लूम चारको"."""
        if (n := self.number(t)) is not None or t.isascii():
            return n
        return next((n for w, n in sorted(self.numbers.items(), key=lambda kv: -len(kv[0])) if len(w) >= 3 and _starts(t, w)), None)  # fmt: skip

    def daily(self, i: int) -> int:
        """ "Day by day", "दिनोदिन": how many words it takes from here, or 0. It gets worse; it is no number of days."""
        t = self.at(i)
        if t.isdigit() or self.unit(t) != 1:
            return 0
        if "rising" in (self.meaning(t) or ()):
            return 1
        return next(
            (k + 1 for k in (1, 2) if not self.at(i + k).isdigit() and self.unit(self.at(i + k)) == 1), 0
        )

    def small(self, t: str) -> bool:
        return any(t in f.small or t in f.neg for f in self.fam)

    # -------------------------------------------------------------- one step each; the number of words used, or 0
    def machine(self, i: int) -> int:
        t = self.at(i)
        if re.fullmatch(r"[a-z]-[a-z]\d", t):
            self.p.mids.append(t.upper())
            return self.add("machine", i, 1)
        if k := self.kind(t):
            j = i + 1 + (self.at(i + 1) in self.numword)
            n = self.said(self.at(j)) if self.at(j) else None
            day = (
                not self.daily(j + 1)
                and self.unit(self.at(j + 1)) is not None
                and self.p.lang not in UNIT_FIRST
            )
            if n is not None and not day and self.at(j + 1) != "hp":
                used = j + 1 - i
                self.p.kinds.append((k, n, " ".join(self.ts[i : i + used])))
                return self.add("machine", i, used)
        elif t.isdigit() and len(t) < 4:  # "4 नंबर लूम", "4ನೇ ಲೂಮ್"
            j = i + 1
            glued = j < len(self.scan) and self.scan[j][1] and self.unit(self.at(j)) is None
            if (self.at(j) in self.numword or glued) and (k := self.kind(self.at(j + 1))):
                self.p.kinds.append((k, int(t), f"{self.at(j + 1)} {t}"))
                return self.add("machine", i, 3)
        return 0

    def day(self, i: int) -> int:
        t = self.at(i)
        if n := self.daily(i):
            return self.add("concept", i, n, frozenset({"rising"}))
        wd, rel, _ = words.day_words()
        for f in self.fam:
            for ph, d in f.days:
                if all(_starts(self.at(i + k), w) for k, w in enumerate(ph)):
                    self.p.day = ("weekday", d)
                    return self.add("day", i, len(ph))
            if t in f.tomorrow:
                self.p.day = ("days", 1)
                return self.add("day", i, 1)
        if t in wd or t in rel:
            self.p.day = ("weekday", wd[t]) if t in wd else ("days", rel[t])
            return self.add("day", i, 1)
        if (n := self.number(t)) is not None and (u := self.unit(self.at(i + 1))):
            self.p.day = ("days", n * u)
            return self.add("day", i, 2)
        if self.p.lang in UNIT_FIRST and self.at(i + 1).isdigit() and (u := self.unit(t)):
            self.p.day = ("days", int(self.at(i + 1)) * u)
            return self.add("day", i, 2)
        return 0

    def phrase(self, i: int) -> int:
        left = len(self.ts) - i
        for f in self.fam:
            for ph, cs in f.phrases:
                if len(ph) <= left and all(_starts(self.at(i + k), w, 2) for k, w in enumerate(ph)):
                    return self.add("concept", i, len(ph), cs)
        phrases = words.lexicon()[3]
        for n in range(min(5, left), 1, -1):
            if cs := phrases.get(tuple(self.ts[i : i + n])):
                if any(self.kind(x) and self.number(self.at(i + k + 1)) is not None for k, x in enumerate(self.ts[i : i + n]) if k):  # fmt: skip
                    continue
                return self.add("concept", i, n, cs)
        return 0

    def meaning(self, t: str) -> frozenset[str] | None:
        """The concepts of one word; an empty set for a small word; None when nobody knows it."""
        cs = self._meaning(t)
        return self._meaning(langs.short(t)) if cs is None and not t.isascii() else cs

    def _meaning(self, t: str) -> frozenset[str] | None:
        for f in self.fam:
            if t in f.exact:
                return f.exact[t]
            if t in f.glued:
                return f.glued[t]
            if t in f.small or t in f.neg:
                return frozenset()
            for p, cs in f.prefix:
                if t.startswith(p) and (len(p) > 2 or len(t) <= len(p) + 3):  # "तकेतना" is no form of "तक"
                    return cs
        if t in words.stops():
            return frozenset()
        if cs := words.lookup(t):
            return cs
        if not t.isascii():
            if c := langs.loan(t):
                return frozenset({c})
            if len(t) >= 5:  # one letter off: a spelling or a slip of the finger
                for f in self.fam:
                    for w, cs in f.exact.items():
                        if len(w) >= 5 and words.near(t, w):
                            return cs
            if any(_alike(t, w) for f in self.fam for w in f.small):
                return frozenset()
            if t < "\u0980" and any(_alike(t, w) for w in words.stops()):
                return frozenset()
        elif len(t) >= 5:
            for f in self.fam:
                for w, cs in f.exact.items():
                    if w.isascii() and len(w) >= 5 and (t.startswith(w) or words.near(t, w)):
                        return cs
        return None

    def word(self, i: int) -> int:
        t, glued = self.scan[i]
        if t.replace(".", "").replace(",", "").isdigit():
            return 1
        if k := self.kind(t):
            self.p.kinds.append((k, None, t))
            return self.add("concept", i, 1, frozenset({AS_CONCEPT[k]}))
        cs = self.meaning(t)
        if (n := self.period(t)) is not None:
            if self.joined(n):
                return 1
        elif cs is None and self.doubled(i):  # "ચીં ચીં", "কিঁচকিঁচ": how a machine sounds
            belt = any("belt" in (self.meaning(x) or ()) for x in self.ts)  # a belt that squeaks is slipping
            return self.add(
                "concept", i, 1 + self.at(i + 1).startswith(t), frozenset({"slip" if belt else "sound"})
            )
        if cs:
            if "repair" in cs and any(self.at(i + d) in f.neg for f in self.fam for d in (-2, -1, 1, 2)):
                cs = frozenset({"wait"})  # "if I do not repair it"
            return self.add("concept", i, 1, cs)
        after = i > 0 and i == self.named and not t.isascii() and len(t) <= 5  # "லூம் 4 க்கு", "लूम 4 ला"
        if cs is None and not (glued or after) and len(t) > 2 and self.number(t) is None:
            base = next((f for f in words.forms(t) if vectors.known(f)), None) if t.isascii() else None
            self.p.units.append(Unit("word", base) if base else Unit("unknown", t))
        return 1

    def period(self, t: str) -> int | None:
        return None if t.isdigit() else self.unit(t)

    def joined(self, days: int) -> bool:
        """ "Which day" asks when, "how many months" asks how long: both are said in two words in most languages."""
        last = self.p.units[-1] if self.p.units else None
        new = {"which": "when", "howmuch": "howlong"}.get(min(last.concepts, default="")) if last else None
        if new and last:
            grease = any("grease" in (self.meaning(t) or ()) for t in self.ts)
            self.p.units[-1] = Unit(
                "concept", last.surface, frozenset({"often" if grease and new == "howlong" else new})
            )
        return new is not None

    def doubled(self, i: int) -> bool:
        t = self.at(i)
        half = len(t) // 2
        return len(t) >= 2 and (self.at(i + 1).startswith(t) or (half >= 2 and t[:half] == t[half:]))

    def add(self, kind: str, i: int, n: int, cs: frozenset[str] = frozenset()) -> int:
        self.p.units.append(Unit(kind, " ".join(self.ts[i : i + n]), cs))
        if kind == "machine":
            self.named = i + n
        return n

    def run(self) -> Parsed:
        i = 0
        while i < len(self.ts):
            i += self.machine(i) or self.day(i) or self.phrase(i) or self.word(i)
        return self.p


def read(text: str, lang: str) -> Parsed:
    return words.parse(text) if lang in langs.BASE else _Reader(text, lang).run()
