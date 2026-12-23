"""Put right what speech-to-text gets wrong about the few words a workshop turns on.

A recogniser knows a language, not this shed: "Loom 4" comes back as "लूमचार", "लूंग चाल" or "லூம் நாளுக்கு" ("loom, for a
day") and "bearing" as "ஸ்பேரிங்". `mend` puts the word back only where the place or the sound leaves little doubt: a
machine's name needs a number beside it, that number must sound almost like the one put in its place, and a part's name
must be a word nobody knows. "लूम दाल" (loom, lentils) stays as heard, and the owner is asked. Only spoken messages pass
here. The answer names its machine, so a wrong guess shows.
"""

import re
import unicodedata
from collections.abc import Iterable
from functools import cache

from . import langs, words
from .reader import _Reader, _starts

PARTS = ("bearing", "grease", "belt", "motor", "mechanic", "warranty")
SIGNS = {"sound", "shake", "hot", "smell", "slip", "rising", "sure"}  # what an owner notices about a machine
ALIKE = 0.84  # of the sound, 0 to 1, for a part's name: "spering" and "pering" are at 0.86
SAME = 0.88  # for a short word such as a number: "cal" and "car" are at 0.9, "nan" and "nal" at 0.87
FEW, FEW_SHORT = 0.65, 0.75  # when only the owner's own machines can be meant; the second for "ek" and "do"
ONLY = 0.6  # when there is one machine of this kind: a wrong guess is the same machine
BOTH = 0.7  # for a name and its number together, when neither is written as it should be
# what is left of a machine's name when it is heard badly
_NAME = {
    "loom": re.compile(r"[ln]+[uo]+[nm]+[gbk]*a?"),
    "pump": re.compile(r"[pbf]+[aou]+[nm]+a?[pbfk]+a?"),
    "blower": re.compile(r"[bg]i?l+[ou]+[wy]?[aeiou]*ra?"),  # "ग्लोर", "ब्लुवर"
}
_GLUED = re.compile(r"l[uo]ma?")  # what the end of the word before says when the loom's name runs into it
# "blower one" in English
_GLOW = re.compile(
    r"\b(?:glow(?:er)?|blow|flower|lower|below a) (?=(?:[1-9]|one|two|three|four)\b)", re.IGNORECASE
)
# "Loom four": English numbers are said in every language and written in its letters (फोर, ஃபோர்)
_ENGLISH = {"wan": 1, "tu": 2, "tri": 3, "por": 4, "for": 4, "paiw": 5, "faiw": 5, "siks": 6, "sewan": 7, "et": 8, "nain": 9, "ten": 10}  # fmt: skip
# letters that ears take for one another, and how far apart they are (0 to 1)
_NEAR = [("nm", 0.3), ("lrd", 0.3), ("ln", 0.4), ("kg", 0.2), ("td", 0.2), ("pbfw", 0.3), ("cjs", 0.3), ("cdt", 0.5), ("ou", 0.2), ("ei", 0.2)]  # fmt: skip
_VOWELS = "aeiou"
_NASAL = "".join(chr(b + k) for b in range(0x0900, 0x0D80, 0x80) for k in (1, 2))  # ँ and ं of each script
# what follows "चाल" where it means "runs" (Rajasthani "चाल रियो है"), not "चार"
_RUNS = re.compile(r"r[aeiy]|lag[aeiou]?$|sak|na|ni|h(ai?n?|e|o|u)$|ch|t[aeiou]$")
_SOUTH = ("ta", "te", "kn", "ml", "tcy")  # elsewhere the numbers of Hindi are also said


def _sound(word: str) -> str:
    """Rough English letters with what ears mix up made one: long and short, l and its retroflex kin, aspirates."""
    r = word.lower() if word.isascii() else langs.latin(word)
    r = re.sub(r"(?<=[kgcjtdpb])h", "", r).translate(str.maketrans("vz", "wj"))
    return re.sub(r"(.)\1+", r"\1", r)


def _long_a(word: str) -> bool:
    """A long "a" is written in it: "चाल" may be "चार" (four), but "चल" is "runs"."""
    return any(c in "اآᱟꯥ" or (0x0900 <= ord(c) < 0x0D80 and (ord(c) & 0x7F) == 0x3E) for c in word)


def _step(a: str, b: str) -> float:
    if a == b:
        return 0.0
    both = 0.5 if a in _VOWELS and b in _VOWELS else 1.0
    return min([both, *(c for group, c in _NEAR if a in group and b in group)])


def _drop(a: str) -> float:
    return 0.4 if a in _VOWELS + "hyw" else 1.0


@cache
def alike(a: str, b: str) -> float:
    """How much two sounds are the same, 0 to 1: an edit distance where l for r costs less than k for r."""
    row = [0.0]
    for y in b:
        row.append(row[-1] + _drop(y))
    for x in a:
        now = [row[0] + _drop(x)]
        for j, y in enumerate(b):
            now.append(min(row[j] + _step(x, y), row[j + 1] + _drop(x), now[j] + _drop(y)))
        row = now
    return 1 - row[-1] / max(len(a), len(b), 1)


@cache
def _parts(lang: str) -> tuple[tuple[str, str], ...]:
    """(sound, spelling) of the parts' names in this language, in its own script."""
    own = [(w, cs) for f in langs.family(lang) for w, cs in f.exact.items()]
    if lang in langs.BASE:
        own = [(w, cs) for w, cs in words.lexicon()[1] if langs.script(w) == "deva"]
    names = [w for w, cs in own if cs & set(PARTS)]
    names += [
        w for f in langs.family(lang) for w, k in f.kinds if k == "blower" and langs.loan(w) == "blower"
    ]
    names += [w for w in langs.vocabulary(lang) if langs.loan(w) in PARTS]
    return tuple((s, w) for w in names if not w.isascii() and len(s := _sound(w)) >= 5)


@cache
def _homophones(lang: str) -> dict[str, str]:
    """sound -> the word for a machine's trouble that is written with another letter of the same sound: "சட்டம்" (law) for
    "சத்தம்" (noise). Only these: "மழை" (rain) must not become "மாலை" (evening)."""
    out: dict[str, set[str]] = {}
    for f in langs.family(lang)[:1]:
        for w, cs in f.exact.items():
            if not w.isascii() and cs & SIGNS and len(s := _sound(w)) >= 4:
                out.setdefault(s, set()).add(w)
    return {
        s: min(ws)
        for s, ws in out.items()
        if len({f.exact[w] for w in ws for f in langs.family(lang)[:1]}) == 1
    }


@cache
def _numbers(lang: str, least: int = 3) -> tuple[tuple[str, int], ...]:
    """(sound, number) of one to ten, longest first."""
    said = (
        {}
        if lang in _SOUTH
        else {w: n for w, n in words.ONES.items() if lang in langs.BASE or not w.isascii()}
    )
    for f in reversed(langs.family(lang)):
        said |= f.numbers
    return tuple(
        sorted(
            {(_sound(w), n) for w, n in said.items() if len(_sound(w)) >= least},
            key=lambda x: (-len(x[0]), x),
        )
    )


@cache
def _spellings(lang: str, kind: str) -> tuple[str, ...]:
    own = tuple(w for f in langs.family(lang) for w, k in f.kinds if k == kind)
    return own or tuple(w for w in words.KINDS[kind] if not w.isascii())


def _said_as(r: str, lang: str, among: frozenset[int] | None) -> dict[int, float]:
    """How much a sound is like each number, 0 to 1, also when an ending is glued to it: "malukku" is "நாலுக்கு"."""
    best: dict[int, float] = {}
    for s, n in _numbers(lang, 2 if among else 3):
        if among and n not in among:
            continue
        long = len(r) > len(s) + 1 and (len(s) >= 4 or among) and (r[0] in _VOWELS) == (s[0] in _VOWELS)
        best[n] = max(best.get(n, 0.0), alike(r, s), alike(r[: len(s)], s) if long else 0.0)
    return best


def _count(
    r: str, lang: str, word: str, nxt: str, among: frozenset[int] | None = None
) -> tuple[int, float] | None:
    """The number a sound stands for, and how sure that is: as it is said here or in English, with an ending, or nearly so.
    `among`: the numbers that the owner's machines of this kind have; with so few to choose from less will do.
    """
    if n := _ENGLISH.get(r):
        return n, 1.0
    sure = [n for s, n in _numbers(lang, 3) if r == s or (len(r) >= 4 and r.startswith(s))]
    if sure and (not among or sure[0] in among):
        return sure[0], 1.0
    if len(r) < (2 if among else 3) or (
        r[:2] == "ca" and (not _long_a(word) or _RUNS.match(langs.latin(nxt)))
    ):
        return None
    best = _said_as(r, lang, among)
    top = sorted(best, key=lambda n: -best[n])[:2]
    if not top:
        return None
    gap = best[top[0]] - best[top[1]] if len(top) > 1 else 1.0
    least = SAME if not among else ONLY if len(among) == 1 else FEW_SHORT if len(r) <= 3 else FEW
    if best[top[0]] < least or gap < (0.15 if among else 0.05):
        return None
    return top[0], best[top[0]]


class _Mender:
    def __init__(self, text: str, lang: str, have: dict[str, frozenset[int]] | None) -> None:
        self.q, self.lang, self.have = _Reader(text, lang), lang, have or {}
        self.unit = words.day_words()[2]

    def known(self, t: str) -> bool:
        """A word with a meaning, or a small word of the language."""
        if self.lang in langs.BASE:
            return bool(words.lookup(t)) or t in words.stops()
        return self.q.meaning(t) is not None

    def sure(self, t: str) -> bool:
        """Listed for this language letter by letter."""
        return any(t in f.exact or t in f.small for f in self.q.fam)

    def day(self, i: int) -> bool:
        t, (wd, rel, _) = self.q.at(i), words.day_words()
        if t in wd or t in rel or self.q.daily(i):
            return True
        return any(t in f.tomorrow or any(_starts(t, ph[0]) for ph, _ in f.days) for f in self.q.fam)

    def number(self, i: int, kind: str) -> tuple[int, float] | None:
        """The machine's number at this place, if that is what the word can be, and how sure that is."""
        t = self.q.at(i)
        if not t or self.day(i) or (t.isascii() and not t.isdigit()):
            return None
        after = self.q.unit(self.q.at(i + 1)) is not None  # "four days"
        if after and not self.q.daily(i + 1):
            return None
        n = words.machine_no(self.q.ts, i, self.unit) if self.lang in langs.BASE else self.q.said(t)
        if n is not None:
            return n, 1.0
        if t in words.ONES or self.known(t):
            return None
        return _count(_sound(t), self.lang, t, self.q.at(i + 1), self.have.get(kind))

    def lost(self, i: int, kind: str) -> bool:
        """The number of one of several machines was said here and is past guessing: the chat must ask which one."""
        t = self.q.at(i)
        return (
            len(self.have.get(kind, ())) > 1
            and not t.isascii()
            and 2 <= len(_sound(t)) <= 6
            and self.q.kind(t) is None
            and self.q.said(t) is None
            and t not in words.ONES
            and not (self.known(t) or self.day(i))
        )

    def spelt(self, t: str, kind: str) -> bool:
        """Written so that a question in this language is read right with it: "लूम", not "लुम" in Marathi."""
        return (words._kind(t) if self.lang in langs.BASE else self.q.kind(t)) == kind

    def like(self, r: str, kind: str) -> float:
        """How much a sound is like the name of this kind of machine."""
        own = [_sound(w) for w in _spellings(self.lang, kind)]
        return max((alike(r, s) for s in own if s[:1] in "lnpb"), default=0.0)

    def name(self, i: int) -> tuple[str, int, int] | None:
        """(kind, number, words used) of a machine's name that was heard badly and starts here."""
        t = self.q.at(i)
        if t.isascii():
            return None
        kind = self.q.kind(t)
        if kind:
            if got := self.number(i + 1, kind):
                return kind, got[0], 2
        elif self.known(t) or self.q.said(t) is not None:
            return None
        r = _sound(t)
        for k, rx in _NAME.items():
            if kind not in (None, k) or not (m := rx.match(r)):
                continue
            rest = r[m.end() :]
            if len(rest) <= 1 and kind is None and (got := self.number(i + 1, k)):  # "लूंग चार"
                return k, got[0], 2
            if len(rest) >= 3 and (got := _count(rest, self.lang, t, self.q.at(i + 1), self.have.get(k))):
                return k, got[0], 1  # "लूमचार"
        if (
            kind is None and self.have and len(r) >= 2
        ):  # "रूम चाल", "पं दुवय": neither is written as it should be
            for k in self.have:
                if (
                    (sure := self.like(r, k)) >= FEW
                    and (got := self.number(i + 1, k))
                    and (sure + got[1]) / 2 >= BOTH
                ):
                    return k, got[0], 2
        return None

    def bare(self, i: int) -> str | None:
        """The kind of a machine whose name stands here without a number that can be made out."""
        t = self.q.at(i)
        if not self.have or t.isascii() or t[-1] in _NASAL:  # "चला लूँ" (shall I run it) is no loom
            return None
        if kind := next((k for k in words.KINDS if self.spelt(t, k)), None):
            return kind
        if self.known(t) or self.q.said(t) is not None:
            return None
        r = _sound(t)
        for k, rx in _NAME.items():  # not "लोन" (a loan) for "लूम"
            if (
                k in self.have
                and (m := rx.match(r))
                and len(r) - m.end() <= 1
                and (k != "loom" or "m" in r or r == "lung")
            ):
                return k
        return None

    def repair(self, i: int) -> str | None:
        """ "இரண்டு ரிப்பேருக்கு" is heard as "இரண்டி பேருக்கு" ("for people"): after a machine's number it is the repair."""
        t = self.q.at(i)
        if (
            self.lang not in _SOUTH
            or not re.match(r"pe?i?r", _sound(t))
            or "repair" in (self.q.meaning(t) or ())
        ):
            return None
        own = [w for f in self.q.fam for w, cs in f.exact.items() if "repair" in cs and not w.isascii()]
        return next((w for w in own if re.match(r"re?i?pe?i?r", _sound(w))), None)

    def word(self, t: str) -> str | None:
        """The word meant by one that nobody knows: "ஸ்பேரிங்" is "பேரிங்", "ਐਨਾਰੌਲਾ" is two words."""
        if (
            t.isascii()
            or self.q.kind(t)
            or self.known(t)
            or self.q.said(t) is not None
            or len(r := _sound(t)) < 4
        ):
            return None
        if same := _homophones(self.lang).get(r):
            return same
        for i in range(len(t) - 3, 2, -1):
            if unicodedata.category(t[i])[0] == "L" and self.sure(t[:i]) and self.sure(t[i:]):
                return f"{t[:i]} {t[i:]}"
        if len(r) < 5:
            return None
        cuts = [r[: len(r) - k] for k in range(4) if len(r) - k >= 5]  # with an ending: "ஸ்பேரிங்ல"
        best = max(((alike(c, s), w) for s, w in _parts(self.lang) for c in cuts), default=(0.0, ""))
        return best[1] if best[0] >= ALIKE else None

    def split(self) -> bool:
        """The loom's name taken off the end of the word before it, where a number follows: "मिस्त्रिलुम चार". And a blower
        heard as two words is one: "بلو اور ایک"."""
        for i, t in enumerate(self.q.ts[:-1]):
            two = "" if t.isascii() or "blower" not in self.have else _sound(t) + _sound(self.q.at(i + 1))
            if two and _NAME["blower"].fullmatch(two) and self.number(i + 2, "blower"):
                self.q.ts[i : i + 2] = [_spellings(self.lang, "blower")[0]]
                return True
        for i, t in enumerate(self.q.ts):
            if t.isascii() or self.lang in _SOUTH or not self.number(i + 1, "loom"):
                continue
            for j in range(len(t) - 2, 1, -1):
                if unicodedata.category(t[j])[0] != "L" or not _GLUED.fullmatch(_sound(t[j:])):
                    continue
                if len(_sound(t[:j])) >= 4 and (
                    self.known(t[:j]) or not self.known(t)
                ):  # not "मालूम" (known)
                    self.q.ts[i : i + 1] = [t[:j], _spellings(self.lang, "loom")[0]]
                    return True
        return False

    def run(self) -> list[str] | None:
        out: list[str] = []
        i, hit = 0, self.split()
        while i < len(self.q.ts):
            if got := self.name(i):
                kind, n, used = got
                said = " ".join(self.q.ts[i : i + used])
                plain = used == 2 and self.spelt(self.q.at(i), kind)
                word = self.q.at(i) if plain else _spellings(self.lang, kind)[0]
                out += [word, str(n)]
                hit |= " ".join(out[-2:]) != said
                i += used
                if fix := self.repair(i):
                    out, i, hit = [*out, fix], i + 1, True
            elif kind := self.bare(i):
                out.append(self.q.at(i) if self.spelt(self.q.at(i), kind) else _spellings(self.lang, kind)[0])
                gone = self.lost(i + 1, kind)
                hit |= gone or out[-1] != self.q.at(i)
                i += 1 + gone
            elif word := self.word(self.q.at(i)):
                out, i, hit = [*out, word], i + 1, True
            else:
                out, i = [*out, self.q.at(i)], i + 1
        return out if hit else None


def numbered(names: Iterable[str]) -> dict[str, frozenset[int]]:
    """The numbers in use for each kind of machine: "Pump 1", "Pump 2", "Loom 4" -> {"pump": {1, 2}, "loom": {4}}."""
    out: dict[str, set[int]] = {}
    for name in names:
        for kind, n, _ in words.parse(name).kinds:
            if n is not None:
                out.setdefault(kind, set()).add(n)
    return {k: frozenset(v) for k, v in out.items()}


def mend(text: str, lang: str, have: dict[str, frozenset[int]] | None = None) -> str:
    """The transcript of a spoken message with the shed's own words put right, else unchanged. `have`: the numbers of the
    owner's machines by kind, {"loom": {4}, "pump": {1, 2}}: who has one loom means that one by "loom <something>".
    """
    if have and "blower" in have:
        text = _GLOW.sub("blower ", text)
    if langs.script(text) == "deva" and lang not in langs.DEVANAGARI:
        lang = "hi"  # Sindhi is written down in the letters of Hindi
    out = _Mender(text, lang, have).run()
    return " ".join(out) if out else text
