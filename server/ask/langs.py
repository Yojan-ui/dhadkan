"""The 31 owner languages of "Ask Dhadkan": what each one says, and the words people use to ask.

kb/ask/langs/<lang>.yaml holds one language: `say` (the sentences live.py fills with figures), `buttons`, `words`
(concept of kb/ask/lexicon.yaml -> how people say it) and `grammar` (small words, days, numbers, kinds of machine).
kb/ask/cards/<lang>.yaml holds the general answers of kb/ask/cards.yaml in nine of them.
English, Hindi, Hinglish and Marathi stay in say.yaml, suggest.yaml and lexicon.yaml; the rest are DRAFTS that no
native speaker has read yet.

A sentence that a language does not have is never mixed in from another one: say() raises Missing, and the engine
gives the whole answer in the nearest language that has all of it, after one line that says so (`borrowed`).
"""

import re
import unicodedata
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import yaml

from server import diagnosis, regional
from server.config import ROOT

DIR = ROOT / "kb" / "ask" / "langs"
CARDS = ROOT / "kb" / "ask" / "cards"
BASE = ("en", "hi", "hi_latn", "mr")  # complete, and what the classifier was trained on
ALL = tuple(diagnosis.LANGS)
ENGLISH_NEXT = frozenset(("mni", "kha", "lus"))
DEVANAGARI = frozenset(("hi", "mr", "ne", "sa", "kok", "mai", "doi", "brx", "bho", "raj", "hne", "bgc"))
# whose words are also understood, nearest first; the common lexicon (Hindi, Marathi, English and more) comes last
KIN = {"as": ("bn",), "ks": ("ur",), "sd": ("ur",), "tcy": ("kn",), "mni": ("bn",)}
SCRIPTS = {  # letters -> the languages written in them, the most common first
    "deva": (0x0900, 0x097F, ("hi", "mr", "ne", "sa", "kok", "mai", "doi", "brx", "bho", "raj", "hne", "bgc")),
    "beng": (0x0980, 0x09FF, ("bn", "as", "mni")),
    "guru": (0x0A00, 0x0A7F, ("pa",)),
    "gujr": (0x0A80, 0x0AFF, ("gu",)),
    "orya": (0x0B00, 0x0B7F, ("or",)),
    "taml": (0x0B80, 0x0BFF, ("ta",)),
    "telu": (0x0C00, 0x0C7F, ("te",)),
    "knda": (0x0C80, 0x0CFF, ("kn", "tcy")),
    "mlym": (0x0D00, 0x0D7F, ("ml",)),
    "arab": (0x0600, 0x06FF, ("ur", "ks", "sd")),
    "olck": (0x1C50, 0x1C7F, ("sat",)),
    "mtei": (0xABC0, 0xABFF, ("mni",)),
}  # fmt: skip
NAMES = {"en": "English", "hi": "हिन्दी", "hi_latn": "Hinglish", "mr": "मराठी", "bn": "বাংলা", "ur": "اردو", "kn": "ಕನ್ನಡ"}  # the languages an answer may be borrowed from  # fmt: skip
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # ten times faster where libyaml is there


def read_yaml(path: Any) -> Any:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_LOADER)


class Missing(KeyError):
    """This language has no such sentence."""


@cache
def file(lang: str) -> dict[str, Any]:
    p = DIR / f"{lang}.yaml"
    return read_yaml(p) if p.exists() else {}


@cache
def cards(lang: str) -> dict[str, str]:
    """The general answers written in this language, or {}: only nine languages have them."""
    p = CARDS / f"{lang}.yaml"
    return read_yaml(p) if p.exists() else {}


def nearest(lang: str) -> list[str]:
    """The languages an answer may come in, the asked one first."""
    if lang in BASE:
        return [lang] if lang == "en" else [lang, "en"]
    out = [lang, *regional.chain(lang)] if lang in regional.codes() else [lang]
    return [*out, "en"] if out[-1] != "en" else out


# ------------------------------------------------------------------ one spelling for letters typed two ways
_CHILLU = {"ൺ": "ണ്", "ൻ": "ന്", "ർ": "ര്", "ൽ": "ല്", "ൾ": "ള്", "ൿ": "ക്"}
_ARABIC = {"ي": "ی", "ى": "ی", "ۍ": "ی", "ې": "ی", "ێ": "ی", "ے": "ی", "ك": "ک", "ڪ": "ک", "ه": "ہ", "ة": "ہ", "ھ": "ہ", "ە": "ہ", "ۄ": "و", "ۆ": "و",
           "ٲ": "ا", "ٱ": "ا", "ۓ": "ی", "ۂ": "ہ"}  # fmt: skip
_FOLD = str.maketrans({**_CHILLU, **_ARABIC, "\u0a3c": None, "\u0640": None})
_MARKS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_DIGIT = re.compile(r"[\u0660-\u0669\u06f0-\u06f9\u1c50-\u1c59\uabf0-\uabf9]")


def fold(text: str) -> str:
    """Decomposed text in, the same text without the choices a phone keyboard makes for its owner."""
    if text.isascii():
        return text
    text = _MARKS.sub("", text.translate(_FOLD))
    return _DIGIT.sub(lambda m: str(unicodedata.digit(m.group())), text)


# ------------------------------------------------------------------ English words in any script
_AR = dict(zip("اآبپتٹجچحخدڈذرڑزژسشصضطظعغفقکگلمنںوہیءئؤ", "a a b p t t j ch h kh d d z r r z z s sh s z t z a g f k k g l m n n o h e  e o".split(" "), strict=True))  # noqa: SIM905  # fmt: skip
_AR |= dict(
    zip(
        "ٻڀٺٽٿڄڃڇڌڏڊڍڦڳڱڻڙ",
        ["b", "bh", "th", "t", "th", "j", "n", "chh", "dh", "d", "d", "dh", "ph", "g", "ng", "n", "r"],
        strict=True,
    )
)
_OL = dict(zip("ᱚᱛᱜᱝᱞᱟᱠᱡᱢᱣᱤᱥᱦᱧᱨᱩᱪᱫᱬᱭᱮᱯᱰᱱᱲᱳᱴᱵᱶᱷ", "o t g ng l a k j m w i s h n r u ch d n y e p d n r o t b v h".split(), strict=True))  # noqa: SIM905  # fmt: skip
_MT = dict(zip("ꯀꯁꯂꯃꯄꯅꯆꯇꯈꯉꯊꯋꯌꯍꯎꯏꯐꯑꯒꯓꯔꯕꯖꯗꯘꯙꯚꯛꯜꯝꯞꯟꯠꯡꯢꯣꯤꯥꯦꯧꯨꯩꯪ", "k s l m p n ch t kh ng th w y h u i ph a g jh r b j d gh dh bh k l m p n t ng i o i a e ou u ei ng".split(), strict=True))  # noqa: SIM905  # fmt: skip
_OTHER = _AR | _OL | _MT


# the nine northern and southern scripts share one layout, 128 characters apart: offsets in the Devanagari block
_CONS = dict(zip("कखगघङचछजझञटठडढणतथदधनऩपफबभमयरऱलळऴवशषसह", "k kh g gh ng ch chh j jh n t th d dh n t th d dh n n p ph b bh m y r r l l l v sh sh s h".split(), strict=True))  # noqa: SIM905  # fmt: skip
_VOWEL = dict(zip("अआइईउऊऎएऐऒओऔऑऍऋ", "a a i i u u e e ai o o au o e ri".split(), strict=True))  # noqa: SIM905
_SIGN = dict(zip("ािीुूॆेैॊोौृॉॅ", "a i i u u e e ai o o au ri o e".split(), strict=True))  # noqa: SIM905
_ODD = {"ੰ": "n", "ৰ": "r", "ৱ": "v", "ৎ": "t", "ୟ": "y", "ୱ": "v"}


def latin(word: str) -> str:
    """Any of the 13 scripts in rough English letters: ಬೇರಿಂಗ್, بیئرنگ and ᱵᱮᱭᱟᱨᱤᱝ all come out close to "bering"."""
    if any(c in _OTHER for c in word):
        return "".join(_OTHER.get(c, "") for c in word)
    word = unicodedata.normalize("NFC", word).replace("റ്റ", "ട്ട").replace("റ്റ", "ട്ട")
    base = [chr(0x0900 + (ord(c) - 0x0900) % 0x80) if 0x0980 <= ord(c) < 0x0D80 else c for c in word]
    out: list[str] = []
    for i, (raw, c) in enumerate(zip(word, base, strict=True)):
        nxt = base[i + 1] if i + 1 < len(base) else ""
        if raw in _ODD or c in _CONS:
            out.append(_ODD.get(raw) or _CONS[c])
            if raw != "ੰ" and nxt and nxt not in _SIGN and nxt != "्":
                out.append("a")
        elif c in _VOWEL or c in _SIGN:
            out.append(_VOWEL.get(c) or _SIGN[c])
        elif c in "ंँ":
            out.append("m" if nxt and nxt in "पफबभम" else "n")
        elif c.isascii():
            out.append(c)
    return "".join(out)


_LOAN = [(c, re.compile(rx)) for c, rx in {
    "bearing": r"[bp]a?[ei][aeiy]*r+i*y?[nm]", "belt": r"[bp]a?[ei]+l+a?[td]", "bolt": r"[bp][ou]+l+[td]|baltu", "motor": r"m[ou]+[td]+[aeio]*r|matar$",
    "pump": r"[pb][aou]*m+[pb]", "warranty": r"[wvob][aeouy]*r+[aeiy]*n+[tdr]+[iey]|g[aeiy]+r+[aeiy]*n+[tdr]+[iey]", "mechanic": r"m[aeiy]*k+[aeiy]*n+[iey]*k|mi?st+[aei]*r+[iey]",
    "grease": r"[gk][aeiu]*r+[iey]+[sjz]+u?$", "align": r"[ka]+[bp]+l+i+n+|[ae]l+ain", "voltage": r"[wvbo]h?[oa]*l+t+[aei]*[jcs]", "alert": r"[ae][lyae]*l+[aeu]*r+a?[mt]|al+a+ra*n",
    "status": r"[ei]*st+e?[aei]*t+[aeo]+s", "repair": r"r[iey]+p+[aeiy]+r|s[aeo]*r+[wvbp][iey]+s", "machine": r"m[aeiy]*(?:s+h?|ch)[iey]+n|mi+shan",
    "insurance": r"[iae]+n+[cs]+h?[uoy]*r+[aeiyou]*n+s|p[oa]+l+[ai]+[sc]+[iey]", "claim": r"k+l+[aeiy]+m|k+l+e+i?n$", "loom": r"l+[uo]+(?:m|n$)",
    "blower": r"[bp][aeu]*l+[ou]+[wvbyu]*[aeiy]*r", "sensor": r"[sc]h?[aeiy]+n+[sc]+h?[ae]*r", "factory": r"ph?[aeiy]*k+[aeiy]*t+[aeiou]*r", "temperature": r"[td][ae]+m+[bp][aeiy]*r+[aeiy]*c",
}.items()]  # fmt: skip


# Dhadkan's own name as owners may write it
_DHADKAN = ("தட்கன", "தடக்கன", "ధడ్కన", "ధడకన", "ধড়কন", "ধড়কন", "ধৰকন", "ಧಡ್ಕನ", "ಧಡಕನ", "ധഡ്കന", "ധഡ്കൻ", "ਧੜਕਨ", "ଧଡ଼କନ", "ଧଡକନ", "ધડકન", "ધડ્કન", "دھڑکن", "ڌڙڪن",
            "ᱫᱷᱟᱲᱠᱟᱱ", "ꯙꯗꯀꯟ")  # fmt: skip


@cache
def loan(word: str) -> str | None:
    """The concept of an English word written in an Indian script, or None: பேரிங் -> bearing, ਵਾਰੰਟੀ -> warranty."""
    if fold(word).startswith(tuple(fold(n) for n in _DHADKAN)):
        return "dhadkan"
    r = latin(word)
    if len(r) < 3:
        return None
    hits = [c for c, rx in _LOAN if rx.match(r)]
    if "warranty" in hits and not (
        "bearing" in hits and re.match("[bp][ei]", r)
    ):  # "varanti" also starts like a bearing
        return "warranty"
    return hits[0] if hits else None


def skeleton(word: str) -> str:
    """A name by its consonants, whatever the script: Gupta, गुप्ता, குப்தா -> kpt."""
    r = word.lower() if word.isascii() else latin(word)
    r = re.sub(r"(?<=[kgcjtdpb])h", "", r).translate(str.maketrans("gdbjzwqs", "ktpccvkc"))
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouyh]", "", r))


# ------------------------------------------------------------------ the words of one language
@dataclass(frozen=True)
class Words:
    lang: str
    exact: dict[str, frozenset[str]] = field(default_factory=dict)
    prefix: tuple[tuple[str, frozenset[str]], ...] = ()  # longest first, native script only
    phrases: tuple[tuple[tuple[str, ...], frozenset[str]], ...] = ()  # longest first
    glued: dict[str, frozenset[str]] = field(default_factory=dict)  # a phrase written as one word: "କେତେଦିନ"
    small: frozenset[str] = frozenset()
    neg: frozenset[str] = frozenset()
    days: tuple[tuple[tuple[str, ...], int], ...] = ()
    numbers: dict[str, int] = field(default_factory=dict)
    tomorrow: frozenset[str] = frozenset()
    units: tuple[tuple[str, int], ...] = ()  # word or its beginning -> days
    kinds: tuple[tuple[str, str], ...] = ()


_VIRAMA = "्্੍્୍்్್്"


def stem(word: str) -> str:
    """A word as the beginning of its longer forms: ബെൽറ്റ് without its last mark also begins ബെൽറ്റിന്റെ."""
    cut = word.rstrip(_VIRAMA)
    return cut if len(cut) >= 3 else word


# long i and u -> short i and u, at the same place in each of the nine Indian script blocks
_SHORT = {block + long: block + long - 1 for block in range(0x0900, 0x0D80, 0x80) for long in (0x40, 0x42)}


def short(word: str) -> str:
    """ "कती" and "कति" are one word: the slip that ears and phone keyboards make most."""
    return word.translate(_SHORT)


@cache
def words_of(lang: str) -> Words | None:
    """One language's own words, ready to be matched; None for the four base languages (words.py has those)."""
    from .words import tokens

    f = file(lang)
    if not f.get("words"):
        return None
    single: dict[str, set[str]] = {}
    phrase: dict[tuple[str, ...], set[str]] = {}
    for concept, entries in f["words"].items():
        for e in entries:
            ts = tuple(tokens(str(e)))
            if len(ts) > 1:
                phrase.setdefault(ts, set()).add(concept)
            elif ts:
                single.setdefault(ts[0], set()).add(concept)
    g = f.get("grammar") or {}
    flat = lambda k: frozenset(t for e in g.get(k) or [] for t in tokens(str(e)))  # noqa: E731
    days = [(tuple(tokens(str(e))), d) for d, es in enumerate(g.get("weekdays") or []) for e in es]
    exact = {k: frozenset(v) for k, v in single.items()}
    return Words(
        lang,
        exact,
        tuple(sorted(((stem(k), v) for k, v in exact.items() if not k.isascii() and len(k) >= 2), key=lambda kv: -len(kv[0]))),
        tuple(sorted(((k, frozenset(v)) for k, v in phrase.items()), key=lambda kv: (-len(kv[0]), -len("".join(kv[0]))))),
        {j: frozenset(v) for k, v in phrase.items() if (j := "".join(k)) not in exact},
        flat("small"),
        flat("not"),
        tuple(sorted(((k, d) for k, d in days if k), key=lambda kv: -len(kv[0]))),
        {tokens(str(e))[0]: n for n, es in enumerate(g.get("numbers") or [], 1) for e in es if tokens(str(e))},
        flat("tomorrow"),
        tuple((t, n) for k, n in (("day", 1), ("week", 7), ("month", 30)) for t in flat(k)),
        tuple(sorted(((t, k) for k in ("loom", "pump", "blower", "mill") for t in flat(k)), key=lambda kv: -len(kv[0]))),
    )  # fmt: skip


def family(lang: str) -> list[Words]:
    """The language's own words, then those of its kin."""
    return [w for x in (lang, *KIN.get(lang, ())) if (w := words_of(x))]


# ------------------------------------------------------------------ which language is this?
@cache
def vocabulary(lang: str) -> frozenset[str]:
    """Every word this repository knows in one language: its answers, buttons and question words."""
    from . import search
    from .live import SUGGEST, sentences
    from .words import tokens

    f = file(lang)
    bits = [*sentences(lang).values(), *(f.get("buttons") or {}).values()]
    if lang in BASE:
        bits += [c.get(lang) or "" for c in search.cards().values()] + [v[lang] for v in SUGGEST().values()]
    w = words_of(lang)
    own = set(w.exact) | w.small | w.neg | w.tomorrow | {t for p, _ in w.phrases for t in p} if w else set()
    text = re.sub(r"\{\w+(\.\w+)?\}", " ", "\n".join(map(str, bits)))
    native = {
        t
        for t in tokens(text)
        if not t[0].isdigit() and (not t.isascii() or lang in ("hi_latn", "kha", "lus"))
    }
    return frozenset(own | native)


def script(text: str) -> str:
    """The script most of the letters are in: one of SCRIPTS, or "latn"."""
    n = {k: sum(a <= ord(c) <= b for c in text) for k, (a, b, _) in SCRIPTS.items()}
    top = max(n, key=lambda k: n[k])
    return top if n[top] else "latn"


ROMAN = ("kha", "lus", "ta", "te", "kn", "ml", "bn", "gu", "pa", "or", "ur", "as", "bho", "mai", "raj", "hne", "bgc", "doi", "kok",
         "sa", "sd", "ks", "ne", "mni", "sat", "tcy", "brx")  # who may type their language in English letters  # fmt: skip


def _share(text: str, langs: tuple[str, ...]) -> dict[str, float]:
    """How much of the text only this language would say: a word that n of the languages share counts 1/n."""
    from .words import tokens

    seen = {t for t in tokens(text) if not t[0].isdigit()}
    score = dict.fromkeys(langs, 0.0)
    for t in seen:
        who = [x for x in langs if t in vocabulary(x)]
        for x in who:
            score[x] += 1 / len(who)
    return score


def native(text: str, hint: str | None = None) -> list[str]:
    """The languages a text in an Indian script may be in, best first; empty for a text in English letters. `hint` (the
    owner's or the screen's language) decides close calls."""
    s = script(text)
    if s == "latn":
        return []
    langs = SCRIPTS[s][2]
    if len(langs) == 1:
        return [langs[0]]
    score = _share(text, langs)
    lean = hint if hint in langs else langs[0]
    score[lean] += 1.0 if hint in langs else 0.34
    return [x for x in sorted(langs, key=lambda x: -score[x]) if score[x] > 0]


def clearly(text: str, one: str, other: str) -> bool:
    """Is a text in an Indian script much more likely in language `one` than in `other`, by its words alone?"""
    s = script(text)
    if s == "latn" or not {one, other} <= set(SCRIPTS[s][2]):
        return False
    score = _share(text, SCRIPTS[s][2])
    return score[one] >= 1.5 * score[other]


@cache
def _familiar(t: str) -> bool:
    """An English, Hinglish or romanised Marathi word: it says nothing about another language."""
    from . import vectors, words

    return (
        len(t) < 3
        or t in words.stops()
        or t in words.lexicon()[0]
        or any(vectors.known(f) for f in words.forms(t))
    )


def romanised(text: str, hint: str | None = None) -> str | None:
    """A language other than English or Hinglish typed in English letters ("loom 4 ku evvalavu selavu"), or None. Two words
    that only this language has are needed; one is enough in the owner's own language."""
    from .words import hinglish, lexicon, tokens

    said = {t for t in tokens(text) if t.isascii() and not t[0].isdigit()}
    ts = {t for t in said if not _familiar(t)}
    mine = {x: sum(t in vocabulary(x) for t in ts) for x in ROMAN}
    if hint in mine and (w := words_of(hint)):
        own = mine[hint] + sum(
            (t in w.exact or t in w.small) and len(t) > 4 and t not in lexicon()[0] for t in said - ts
        )
        if own >= 1 + hinglish(" ".join(t for t in tokens(text) if t not in vocabulary(hint))):
            return hint
    score = _share(" ".join(ts), ROMAN)
    best = max(ROMAN, key=lambda x: score[x])
    rest = " ".join(
        t for t in tokens(text) if t not in vocabulary(best)
    )  # "ka" is an article in Khasi, not Hindi
    return best if mine[best] >= 2 + hinglish(rest) else None
