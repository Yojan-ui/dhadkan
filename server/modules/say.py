"""Owner text for modules: one YAML file per module (server/modules/text/), every key in every owner language, and
the check every module message passes before it is sent.

validate(text, sources, options) extends the planner's grounding check (server/planner/grounding.py):
  dates     a date must be a whole date of the sources: 08-11-2027 is not 11-08-2027;
  rupees    an amount after ₹ / Rs must be a rupee amount of the sources, not just the same digits;
  words     an amount in words ("paanch hazaar", "two thousand") is refused unless a source has those words;
  options   "n =" may only be a reply that was offered.
Everything else (numbers, part numbers) is checked as the planner's messages are.
"""

import re
import string
from collections.abc import Iterable
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from server import regional
from server.planner import grounding

TEXT = Path(__file__).with_name("text")
SCREEN_KEYS = ("screen_modules", "screen_permissions", "screen_none", "screen_end")


@cache
def table(module: str) -> dict[str, Any]:
    """Every key in every owner language: a regional language without its own text takes its fallback's."""
    p = TEXT / f"{module}.yaml"
    out = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    for langs in out.values():
        if isinstance(langs, dict) and "en" in langs:
            regional.fill(langs)
    return out


def all_tables() -> dict[str, dict[str, Any]]:
    return {p.stem: table(p.stem) for p in sorted(TEXT.glob("*.yaml"))}


def render(module: str, key: str, lang: str, **values: Any) -> str:
    langs = table(module)[key]
    return string.Formatter().vformat(langs.get(lang) or langs["en"], (), values)


# ---------------------------------------------------------------- dates
_MON = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_DMY = re.compile(r"(?<![\d.])(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?!\d)")
_WORD = re.compile(
    r"(?<!\d)(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:,? (\d{4}))?", re.I
)


def _dates(text: str) -> tuple[list[tuple[int | None, int, int]], str]:
    """(year or None, month, day) of every date written in the text, and the text without them."""
    out: list[tuple[int | None, int, int]] = []

    def take(y: int | None, m: int, d: int) -> str:
        out.append((y, m, d))
        return " "

    text = _ISO.sub(lambda x: take(int(x[1]), int(x[2]), int(x[3])), text)
    text = _DMY.sub(lambda x: take(int(x[3]), int(x[2]), int(x[1])), text)
    text = _WORD.sub(lambda x: take(int(x[3]) if x[3] else None, _MON[x[2].lower()], int(x[1])), text)
    return out, text


def _real(d: tuple[int | None, int, int]) -> bool:
    try:
        date(d[0] or 2024, d[1], d[2])
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------- rupees
_RS = r"(?:₹|\bRs\.?|\bINR|रु\.?|રૂ\.?)"
_N = r"\d+(?:,\d+)*(?:\.\d+)?"
_AMOUNT = re.compile(rf"{_RS}\s*({_N})(?:\s*[-–]\s*(?:{_RS}\s*)?({_N}))?", re.I)
_AFTER = re.compile(rf"({_N})\s*(?:rupees|rupaye|rupaiye|rupee|रुपये|रुपए|रुपयां|રૂપિયા)", re.I)
_RUPEE_KEY = re.compile(r"inr|rupee|amount|price|cost|deductible|max_claim", re.I)


def _amounts(text: str) -> list[str]:
    got = [g.replace(",", "") for m in _AMOUNT.finditer(text) for g in m.groups() if g]
    return got + [m.group(1).replace(",", "") for m in _AFTER.finditer(text)]


def _rupee_sources(v: Any, rupee: bool = False) -> set[str]:
    out: set[str] = set()
    if isinstance(v, dict):
        for k, x in v.items():
            out |= _rupee_sources(x, rupee or bool(_RUPEE_KEY.search(str(k))))
    elif isinstance(v, (list, tuple)):
        for x in v:
            out |= _rupee_sources(x, rupee)
    elif isinstance(v, str):
        out |= set(_amounts(grounding.norm(v)))
    elif rupee and isinstance(v, (int, float)) and not isinstance(v, bool):
        out |= grounding.allowed_numbers([str(v)])
    return out


# ---------------------------------------------------------------- amounts in words
_TOKEN = re.compile(r"[\wऀ-ൿ]+")
MAGNITUDES = {
    *[
        "hundred",
        "hundreds",
        "thousand",
        "thousands",
        "lakh",
        "lakhs",
        "lac",
        "crore",
        "crores",
        "sau",
        "hazaar",
        "hazar",
        "hajar",
    ],
    *["सौ", "हज़ार", "हजार", "लाख", "करोड़", "करोड", "शंभर", "शे", "कोटी", "હજાર", "લાખ", "કરોડ", "સો"],
    *["நூறு", "ஆயிரம்", "லட்சம்", "கோடி", "వంద", "వందలు", "వేయి", "వేలు", "లక్ష", "లక్షలు", "కోటి", "కోట్లు"],
    *[
        "ನೂರು",
        "ಸಾವಿರ",
        "ಲಕ್ಷ",
        "ಕೋಟಿ",
        "നൂറ്",
        "ആയിരം",
        "ലക്ഷം",
        "കോടി",
        "শত",
        "হাজার",
        "লক্ষ",
        "লাখ",
        "কোটি",
    ],
    *["ਸੌ", "ਹਜ਼ਾਰ", "ਹਜਾਰ", "ਲੱਖ", "ਕਰੋੜ", "ଶହେ", "ହଜାର", "ଲକ୍ଷ", "କୋଟି"],
}


def _word_amounts(text: str) -> list[str]:
    """Magnitude words that do not follow digits ("1.57 lakh" is a number, checked as one)."""
    toks = list(_TOKEN.finditer(text.lower()))
    return [t.group(0) if not i else f"{toks[i - 1].group(0)} {t.group(0)}" for i, t in enumerate(toks)
            if t.group(0) in MAGNITUDES and not (i and toks[i - 1].group(0).isdigit())]  # fmt: skip


# ---------------------------------------------------------------- the check
_OPTION = re.compile(r"(?<![\w.])(\d{1,2}) ?=")


def validate(text: str, sources: list[Any], options: Iterable[int] = ()) -> dict[str, Any]:
    """{"ok", "problems": [{"kind", "found"}]}: every date, rupee amount, number and part number must be in `sources`."""
    opts = {str(n) for n in options}
    t = grounding.norm(text)
    problems: list[dict[str, str]] = []
    for m in _OPTION.finditer(t):
        if m.group(1) not in opts:
            problems.append({"kind": "option", "found": m.group(1)})
    t = _OPTION.sub(" = ", t)
    t = (
        re.sub(rf"(?<![\w.])({'|'.join(opts)})(?= [GHJKMNPQRTVWXYZ][2-9][A-HJ-NP-Z][2-9]\b)", " ", t)
        if opts
        else t
    )
    flat = grounding.norm(grounding._flat(sources))
    have, _ = _dates(flat)
    found, t = _dates(t)
    for d in found:
        if not _real(d) or not any(d == h or (d[0] is None and d[1:] == h[1:]) for h in have):
            problems.append({"kind": "date", "found": str(d)})
    rupees = _rupee_sources(sources)
    for a in _amounts(t):
        if a not in rupees and grounding._canon(float(a)) not in rupees:
            problems.append({"kind": "rupees", "found": a})
    low = flat.lower()
    problems += [{"kind": "words", "found": w} for w in _word_amounts(t) if w not in low]
    allowed = grounding.allowed_numbers(sources)
    for n in grounding.numbers(t):
        if n not in allowed and grounding._canon(float(n)) not in allowed:
            problems.append({"kind": "number", "found": n})
    g = grounding.check(t, sources)
    problems += [{"kind": "part", "found": p} for p in g["unknown_parts"]]
    return {"ok": not problems, "problems": problems}
