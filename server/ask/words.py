"""Turn a question into units of meaning that can be compared across languages and spellings.

    parse("लूम 4 ठीक कराने में कितना खर्च आएगा?")
    parse("loom 4 thik karane me kitna kharcha ayega")       both give: machine slot, {repair}, {howmuch}, {cost}

A unit is one of
    concept   a word or phrase in kb/ask/lexicon.yaml ("kharcha", "how much does it cost" -> cost)
    word      any other English word; compared by its transformer vector (vectors.py)
    unknown   a word neither the lexicon nor the English vocabulary knows ("bitcoin", a name): it can never match
              a note, so a question that hangs on it is declined instead of answered with something generic
    machine   "Loom 4", "पंप 1", "A-G1"
    day       "Friday", "kal", "3 din": when, for "can I run it till ..."
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache

from server.config import ROOT

from . import langs, vectors

LEXICON = ROOT / "kb" / "ask" / "lexicon.yaml"
# a letter of any script, and the vowel signs and other marks that belong to it (never a danda, a comma or a digit)
_MARK = "".join(f"{chr(a)}-{chr(b)}" for a, b in ((0x0610, 0x061A), (0x064B, 0x065F), (0x0670, 0x0670), (0x06D6, 0x06DC), (0x06DF, 0x06E8),
                (0x06EA, 0x06ED), (0x0900, 0x0963), (0x0970, 0x09E3), (0x09F0, 0x09FF), (0x0A00, 0x0A65), (0x0A70, 0x0AE3), (0x0B00, 0x0B63), (0x0B71, 0x0BE5),
                (0x0C00, 0x0C63), (0x0C80, 0x0CE3), (0x0D00, 0x0D63), (0x0D7A, 0x0D7F), (0x1C5A, 0x1C7D), (0xABC0, 0xABEA), (0xABEC, 0xABED)))  # fmt: skip
TOKEN = re.compile(rf"[a-z]+-[a-z]+-?\d*|[a-z]-[a-z]\d|\d+(?:[.,]\d+)*|(?:[^\W\d_]|[{_MARK}])+", re.UNICODE)
_LATIN = re.compile(r"^[a-z-]+$")

STOP = frozenset("""a an the of in on at to for from by with and or but if then than so as is are was were be been being am
do does did done has have had having will would shall should can could may might must my mine our we us i me it its this
that these those there here he she his her they them their please tell give show say let know want need needs get got
gets just also very really now right today some any about into out up down off over under again more most much many
what how ok sir bhai ji madam hey make makes made making put take takes keep keeps use used using go going goes come
one two thing things kind type like get see look im ive dont doesnt didnt isnt arent wasnt cant wont whats thats lets
per each every all both only same other another own new old first next yes no not without within between during after before
while because since still yet ever never always often sometimes happen happens happening mean means means called exactly
hai hain ho hoga hogi honge hota hoti hote tha thi the hu hun hoon ka ki ke ko se me mein mai main par pe ne aur ya
kya kyaa kuch koi ek do teen yeh ye yah woh wo voh vo is us iska iski iske isko ise usko uska uski uske usse isse mera meri mere
mujhe hame humko hamara hamari hamare apna apni apne aap aapka aapki tum tumhara to toh bhi hi na nahi nahin mat abhi ab aaj
batao bataiye bata dijiye karo kar karna karne kare karein karta karti karte kiya raha rahi rahe jab tab agar lekin magar wala wali
wale bahut bohot kaafi thik se ekdum baat baatein karte karti ho hu
dalna dalni dale dalo dalu dalein daalna daalni daale daalu daalein jaisi jaisa jaise aisa aisi aise aati aate aata aana aaye lagana lagao lagaye lega legi lenge deta deti dete dunga dungi jata jaati jaate jate jati jaise hua hui hue bol raha rahi bhai yaar please zara thoda bharna bharni bhare milta milti milega milegi rakhna rakhe rakhein rakhu bolo batado samjhao
sakta sakti sakte sakoon sakte paunga dega degi denge lena dena diya gaya gayi gaye jayega jayegi jaye padega chahiye
karana karane karaya karwana karwane karwaya karwa karai kara karaun karaoon karenge karunga lagte lagta lagti honi hone hona raho rahega
aahe ahe aahet kay kaay mi mala amhi tumhi majha majhi maze aani ani kiva pan nako karun karu
है हैं हो होगा होगी होंगे होता होती होते था थी थे हूँ हूं का की के को से में पर ने और या क्या कुछ कोई एक यह ये वह वो इस उस इसका इसकी
इसके इसको इसे उसको उसका उसकी उसके उससे इससे मेरा मेरी मेरे मुझे हमें हमारा हमारी हमारे अपना अपनी अपने आप आपका आपकी आपके तो भी ही
ना न नहीं मत अभी अब आज बताओ बताइए बताएं बताएँ दो दीजिए करो कर करना करने करे करें करता करती करते किया रहा रही रहे जब तब अगर
लेकिन मगर वाला वाली वाले सकता सकती सकते जाए जाएगा जाएगी पड़ेगा चाहिए मैं हम आएगा आएगी लगेगा लगेगी
डालना डालनी डालें डाले जैसी जैसा जैसे ऐसा ऐसी ऐसे आता आती आते आना आए मिलता मिलती मिलेगा मिलेगी लगाना रखना रखें समझाओ भरना भरनी
कराना कराने कराया करवाना करवाने करवाया कराई कराऊं कराऊँ करवाऊं करेंगे करूंगा लगता लगती लगते होनी होने होना रहो रहेगा रहेगी जाना जाने
आहे आहेत काय मी मला आम्ही तुम्ही माझा माझी माझे माझ्या आणि किंवा पण नको करू करून करा होईल होते होता ते ती तो हे ही हा त्या या
लेगा लेगी लेंगे लेता लेती लेते देगा देगी देंगे देता देती देते दूं दूँ दे ले लो लूं लूँ लेना देना जाता जाती जाते गया गई गए होकर बाद पहले साथ वाली बिल्कुल
सिर्फ बस फिर वहां यहां कहां इतना इतनी उतना ऐसा वैसा जो जिस जिसका दिया दी दिए लिया ली लिए करते रखा रखी बताइये बोलो समझाइए मालूम पता
येईल येतो येते येतील येणार गेला गेली गेले झाला झाली झाले झालं झाल्याची झाल्यावर झाल्याने करायला करायची करायचे करावे करावी असतो असते असेल असेल असं अशी असा म्हणजे सांगा द्या घ्या घेणार घेईल
देईल होतो होती जर तर मग आता आज इथे तिथे कोणता कोणती कोणते माझं तुमचा तुमची तुमचे आमचा आमची आमचे लागेल लागतो लागते हवा हवी हवे पाहिजे शकतो शकते शकता का
याला तिला त्याला साठी मध्ये वर ची चा चे च्या ला ना""".split())  # noqa: SIM905  # fmt: skip
REFERS = frozenset("""it its this that isko iska iski iske ise yeh ye usko uska uski uske use इसे इसको इसका इसकी इसके यह ये उसे उसको
उसका उसकी उसके हिला हिचा हिची तिला तिचा तिची तिचे ही ती याला mashin machine machines मशीन""".split())  # noqa: SIM905  # fmt: skip
NEG = frozenset({"not", "dont", "don't", "no", "nahi", "nahin", "nai", "na", "mat", "नहीं", "नही", "मत", "न", "नाही", "नको", "never", "without", "bina", "बिना"})  # fmt: skip
QUESTION = frozenset("howmuch why when howlong where who which howto whatis since".split())  # noqa: SIM905
LIGHT = {"machine": 0.25, "you": 0.3, "whatis": 0.35, "howto": 0.55, "which": 0.4, "where": 0.8, "who": 0.8, "howmuch": 0.8,
         "why": 0.9, "do": 0.7, "ok": 0.8, "work": 0.5, "time": 0.5, "status": 0.8}  # fmt: skip

NEAR = 0.66  # cosine from which two English words count as the same thing, in part
# Words with opposite meanings turn up in the same places, so their vectors are close: "sell" is 0.78 to "buy".
OPPOSITE = [({"buy", "buying", "purchase"}, {"sell", "selling", "sale", "sold"}), ({"cheap", "cheaper"}, {"expensive", "costly"}),
            ({"increase", "raise", "more"}, {"decrease", "reduce", "lower", "less"}), ({"open", "opened"}, {"close", "closed", "shut"}),
            ({"safe"}, {"unsafe", "dangerous"}), ({"add", "adding"}, {"remove", "delete"})]  # fmt: skip

KINDS = {  # words for a kind of machine -> what machine.type / shape / name may be
    "loom": ("loom", "looms", "powerloom", "lum", "लूम", "करघा", "પાવરલૂમ", "લૂમ", "லூம்", "లూమ్", "ಲೂಮ್"),
    "pump": (
        "pump",
        "pumps",
        "pamp",
        "पंप",
        "पम्प",
        "પંપ",
        "பம்ப்",
        "పంప్",
        "ಪಂಪ್",
        "পাম্প",
        "പമ്പ്",
        "ਪੰਪ",
        "پمپ",
    ),
    "blower": (
        "blower",
        "blowers",
        "bloar",
        "ब्लोअर",
        "ब्लोवर",
        "ब्लोर",
        "બ્લોઅર",
        "fan",
        "pankha",
        "पंखा",
        "पंखे",
    ),
    "mill": ("mill", "chakki", "चक्की", "गिरणी", "ઘંટી"),
}
ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "cheh": 6, "saat": 7, "das": 10,
        "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "दस": 10, "दोन": 2, "पाच": 5, "दहा": 10}  # fmt: skip
WEEKDAY = {0: "monday mon somvaar somvar somwar सोमवार", 1: "tuesday tue mangalvaar mangalvar mangalwar मंगलवार मंगळवार",
           2: "wednesday wed budhvaar budhvar budhwar बुधवार", 3: "thursday thu guruvaar guruvar guruwar गुरुवार",
           4: "friday fri shukravaar shukravar shukrawar shukrvar शुक्रवार", 5: "saturday sat shanivaar shanivar shaniwar शनिवार",
           6: "sunday sun ravivaar ravivar raviwar itvaar itwar रविवार इतवार"}  # fmt: skip
_WD = {w: d for d, ws in WEEKDAY.items() for w in ws.split()}
_REL = {
    "tomorrow": 1,
    "kal": 1,
    "कल": 1,
    "उद्या": 1,
    "parso": 2,
    "parson": 2,
    "परसों": 2,
    "परसो": 2,
    "परवा": 2,
}
_UNIT = {"day": 1, "days": 1, "din": 1, "दिन": 1, "दिवस": 1, "week": 7, "weeks": 7, "hafta": 7, "hafte": 7, "हफ्ता": 7,
         "हफ्ते": 7, "आठवडा": 7, "आठवडे": 7, "month": 30, "months": 30, "mahina": 30, "mahine": 30, "महीना": 30, "महीने": 30,
         "महिना": 30, "महिने": 30}  # fmt: skip


@dataclass(frozen=True)
class Unit:
    kind: str  # concept | word | unknown | machine | day
    surface: str
    concepts: frozenset[str] = frozenset()

    @property
    def key(self) -> str:
        return min(self.concepts) if self.concepts else self.surface


@dataclass
class Parsed:
    text: str
    units: list[Unit] = field(default_factory=list)
    refers: bool = False  # "it", "this machine", "isko"
    kinds: list[tuple[str, int | None, str]] = field(
        default_factory=list
    )  # (loom, 4, "loom 4"); number may be None
    mids: list[str] = field(default_factory=list)  # "a-g1" typed as an id
    day: tuple[str, int] | None = None  # ("weekday", 4) or ("days", 3)
    lang: str = ""  # set by reader.py for the 27 languages read through their own word lists
    factory: str | None = None  # "Gupta": the factory the question names

    @property
    def concepts(self) -> set[str]:
        return {c for u in self.units for c in u.concepts}

    @property
    def unknown(self) -> list[str]:
        return [u.surface for u in self.units if u.kind == "unknown"]


_HINGLISH = re.compile(r"\b(hai|hain|kya|kyun|kyon|kyu|kab|kaise|kaisi|kaisa|kitna|kitne|kitni|kaun|kaunsi|konsi|nahi|karo|karna|karu|karun|mein|ka|ki|ke|ko|se|tak|raha|rahi|batao|chahiye|hoga|hogi|aayega|ayega|sakta|sakte|sakti|mera|meri|theek|thik|kharab|awaaz|awaz|mistri|kharcha|band|chalu|chala|chalau|chalana|kal|abhi|mujhe|agar|kuch|sab|yeh|woh|wala|wali|gaya|gayi|hua|hui|lu|lun|doon|dena|lena|paisa|paise|konsa|kaunsa|bhai|aur|kahan|kidhar|kisne|kisko)\b")  # fmt: skip


def hinglish(text: str) -> bool:
    """Hindi in English letters: two of its small words, or one in a short question."""
    low = text.lower()
    n = len(_HINGLISH.findall(low))
    return n >= 2 or (n == 1 and len(re.findall(r"[a-z]+", low)) <= 4)


def norm(text: str) -> str:
    """Lower case; one form for letters typed two ways (ख़ / ख, ँ / ं); Indian digits to 0-9."""
    from server.planner import grounding

    t = unicodedata.normalize("NFD", grounding.norm(text).lower())
    t = t.replace("\u093c", "").replace("\u0901", "\u0902").replace("\u200d", "").replace("\u200c", "")
    t = re.sub(r"[\u0300-\u036f]", "", t).replace("’", "'").replace("n't", "nt").replace("'s ", " ")
    return langs.fold(unicodedata.normalize("NFC", langs.fold(t)))


_OFF = re.compile(r"\b(switch|turn|shut|put)\s+((?:\w+\s+){1,4}?)(off|on|down)\b")


def tokens(text: str) -> list[str]:
    return [t.strip("-") for t in TOKEN.findall(norm(text).replace("'", ""))]


def sound(w: str) -> str:
    """One key for the ways a Hindi word is spelled in English letters: kharcha, khrcha, kharchaa -> krc."""
    for a, b in (("chh", "c"), ("ch", "c"), ("ph", "f"), ("sh", "s"), ("w", "v"), ("z", "j"), ("q", "k"), ("ck", "k"), ("x", "ks")):  # fmt: skip
        w = w.replace(a, b)
    w = re.sub(r"(?<=[kgjtdpb])h", "", w)
    w = re.sub(r"(.)\1+", r"\1", w)
    return w[:1] + re.sub(r"[aeiouyh]", "", w[1:])


def forms(w: str) -> list[str]:
    """The word and its likely base forms: repairing, repaired, repairs -> repair; stopped -> stop."""
    out = [w]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        out += (
            [w[:-1]] + ([w[:-2]] if w.endswith("es") else []) + ([w[:-3] + "y"] if w.endswith("ies") else [])
        )
    for suf in ("ing", "ed"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            b = w[: -len(suf)]
            out += [b, b + "e"] + ([b[:-1]] if len(b) > 2 and b[-1] == b[-2] else [])
    return out


@cache
def lexicon() -> tuple[dict[str, frozenset[str]], list[tuple[str, frozenset[str]]], dict[str, frozenset[str]], dict[tuple[str, ...], frozenset[str]]]:  # fmt: skip
    """(roman word -> concepts, [(script prefix, concepts)] longest first, sound key -> concepts, phrase -> concepts)"""
    raw = langs.read_yaml(LEXICON)
    roman: dict[str, set[str]] = {}
    script: dict[str, set[str]] = {}
    phrase: dict[tuple[str, ...], set[str]] = {}
    for concept, entries in raw.items():
        for e in entries:
            ts = tokens(str(e))
            if len(ts) > 1:
                phrase.setdefault(tuple(ts), set()).add(concept)
            elif ts and _LATIN.match(ts[0]):
                roman.setdefault(ts[0], set()).add(concept)
            elif ts:
                script.setdefault(ts[0] if ts[0] < "\u0980" else langs.stem(ts[0]), set()).add(concept)
    keys: dict[str, set[str]] = {}
    for w, cs in roman.items():
        if len(w) >= 4 and not vectors.known(w):  # Hindi written in English letters
            keys.setdefault(sound(w), set()).update(cs)
    fz = lambda d: {k: frozenset(v) for k, v in d.items()}  # noqa: E731
    pre = sorted(fz(script).items(), key=lambda kv: -len(kv[0]))
    return fz(roman), pre, fz(keys), fz(phrase)


def near(a: str, b: str) -> bool:
    """One letter missing, extra, wrong or swapped."""
    if abs(len(a) - len(b)) > 1 or a[0] != b[0]:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])  # fmt: skip
    s, long = sorted((a, b), key=len)
    return any(long[:i] + long[i + 1 :] == s for i in range(len(long)))


@cache
def lookup(w: str) -> frozenset[str]:
    """Concepts of one word, or an empty set."""
    roman, script, keys, _ = lexicon()
    if not _LATIN.match(w):
        for p, cs in script:
            if w == p or (len(p) >= 2 and w.startswith(p)):
                return cs
        return frozenset()
    for f in forms(w):
        if f in roman:
            return roman[f]
    if vectors.known(w) or w in STOP:
        return frozenset()
    if len(w) >= 4 and len(k := sound(w)) >= 3 and k in keys:
        return keys[k]
    if len(w) >= 5:  # a typing mistake in a known word: "beraing", "warrenty"
        for r, cs in roman.items():
            if len(r) >= 5 and near(w, r):
                return cs
    return frozenset()


def _kind(t: str) -> str | None:
    for kind, ws in KINDS.items():
        if t in ws or (not t.isascii() and any(not w.isascii() and t.startswith(w) for w in ws)):
            return kind
    return None


def _num(t: str) -> int | None:
    return int(t) if t.isdigit() and len(t) < 4 else ONES.get(t)


# "ek" and "do" are also "a" and "give": right after a machine's name they are its number, but not in "लूम दो दिन",
# "loom ek baar" or "what does the loom do"
_ONE_TWO = frozenset(("ek", "do", "एक", "दो"))
_AFTER = frozenset("me mein main mai ka ki ke ko par pe se kab kyu kyun kyon kaisa kaisi theek thik kharab kitna kitne kitni".split())  # noqa: SIM905  # fmt: skip
_COUNTS = ("बार", "साथ", "और", "ही", "घंट", "घण्ट", "मिनट", "मिनिट", "तास", "महीन", "महिन", "हफ्त", "हफ़्त", "साल", "आठवड")  # fmt: skip
_CASE = re.compile(r"(मध्ये|मधे|मधला|मधील|साठी|वरती|वर|च्या|चा|ची|चे|चं|ला|ने)$")


def machine_no(ts: list[str], j: int, unit: dict[str, int]) -> int | None:
    """The number said right after a machine's name, also as a word: "लूम दो का", Marathi "लूम चारमध्ये"."""
    t, nxt = ts[j], ts[j + 1] if j + 1 < len(ts) else ""
    if t in _ONE_TWO and (
        nxt not in _AFTER and (t, nxt) != ("ek", "")
        if t.isascii()
        else nxt in unit or nxt.startswith(_COUNTS)
    ):
        return None
    return _num(t) if t.isascii() or t in ONES else ONES.get(_CASE.sub("", t))


def _split(ws: Iterable[str]) -> frozenset[str]:
    return frozenset(tokens(" ".join(ws)))


@cache
def stops() -> frozenset[str]:
    return _split(STOP)


@cache
def day_words() -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """(weekday -> 0 to 6, "tomorrow" -> days from now, "week" -> days)"""
    a, b, c = ({t: d for w, d in table.items() for t in tokens(w)} for table in (_WD, _REL, _UNIT))
    return a, b, c


@cache
def _little() -> tuple[frozenset[str], frozenset[str]]:
    return _split(REFERS), _split(NEG)


@cache
def _longest() -> int:
    return max(map(len, lexicon()[3]))


def parse(text: str) -> Parsed:
    ts, p = tokens(_OFF.sub(r"\1 \3 \2", norm(text))), Parsed(
        text
    )  # "switch loom 4 off" -> "switch off loom 4"
    (refers, negs), (wd, rel, unit) = _little(), day_words()
    _, _, _, phrases = lexicon()
    longest = _longest()
    neg = [i for i, t in enumerate(ts) if t in negs]
    i = 0
    while i < len(ts):
        t = ts[i]
        nxt = ts[i + 1] if i + 1 < len(ts) else ""
        if re.fullmatch(r"[a-z]-[a-z]\d", t):  # a machine id
            p.mids.append(t.upper())
            p.units.append(Unit("machine", t))
            i += 1
            continue
        kind = _kind(t)
        j = i + 1
        if kind and nxt in ("no", "number", "nambar", "नंबर") and j + 1 < len(ts):
            j += 1
        if kind and j < len(ts):
            n = machine_no(ts, j, unit)
            if n is not None and ts[j + 1 : j + 2] not in (["hp"], ["days"], ["din"]):
                p.kinds.append((kind, n, " ".join(ts[i : j + 1])))
                p.units.append(Unit("machine", " ".join(ts[i : j + 1])))
                i = j + 1
                continue
        if t in wd or t in rel:
            p.day = ("weekday", wd[t]) if t in wd else ("days", rel[t])
            p.units.append(Unit("day", t))
            i += 1
            continue
        more = 1 if nxt in ("more", "aur", "और", "आणखी", "अजून") else 0  # "5 more days"
        if (n := _num(t)) is not None and i + 1 + more < len(ts) and ts[i + 1 + more] in unit:
            p.day = ("days", n * unit[ts[i + 1 + more]])
            p.units.append(Unit("day", " ".join(ts[i : i + 2 + more])))
            i += 2 + more
            continue
        hit = None
        for n in range(min(longest, len(ts) - i), 1, -1):
            seq = tuple(ts[i : i + n])
            if any(
                _kind(x) and i + k + 1 < len(ts) and _num(ts[i + k + 1]) is not None
                for k, x in enumerate(seq)
                if k
            ):
                continue  # "stop loom" must not swallow the loom of "stop loom 4"
            hit = phrases.get(seq) or (phrases.get(tuple(forms(x)[-1] if x.isascii() else x for x in seq)))
            if hit:
                p.units.append(Unit("concept", " ".join(seq), hit))
                kinds = [
                    (k, x)
                    for x in seq
                    if not hit & {"belt"} and (k := _kind(x)) and k not in [had for had, _, _ in p.kinds]
                ]
                p.kinds += [(k, None, x) for k, x in kinds[:1]]  # "flour mill"
                p.refers |= any(x in refers for x in seq)
                i += n
                break
        if hit:
            continue
        if t in refers:
            p.refers = True
        cs = lookup(t)
        if kind:
            p.kinds.append((kind, None, t))
        if cs and not (t in stops() and t in ("do", "work")):
            if "repair" in cs and any(0 < abs(i - k) <= 2 for k in neg):
                cs = frozenset({"wait"})  # "ठीक नहीं कराया तो", "if I do not fix"
            p.units.append(Unit("concept", t, cs))
        elif t in stops() or t.replace(".", "").replace(",", "").isdigit() or (len(t) < 3 and t.isascii()):
            pass
        elif t.isascii() and any(vectors.known(f) for f in forms(t)):
            p.units.append(Unit("word", next(f for f in forms(t) if vectors.known(f))))
        else:
            p.units.append(Unit("unknown", t))
        i += 1
    return p


def similar(a: Unit, b: Unit) -> float:
    """0 to 1: do two units mean the same thing?"""
    if a.kind == "machine" or b.kind == "machine":
        return float(a.kind == b.kind or "machine" in a.concepts | b.concepts)
    if a.kind == "day" or b.kind == "day":
        return float(a.kind == b.kind)
    if "unknown" in (a.kind, b.kind):
        return float(a.surface == b.surface)
    if a.concepts and b.concepts:
        return float(bool(a.concepts & b.concepts))
    if a.surface == b.surface:
        return 1.0
    if any({a.surface, b.surface} & x and {a.surface, b.surface} & y for x, y in OPPOSITE):
        return 0.0
    c = vectors.cosine(a.surface, b.surface)
    return c if c >= NEAR else 0.0


def best(u: Unit, others: Iterable[Unit]) -> float:
    return max((similar(u, o) for o in others), default=0.0)
