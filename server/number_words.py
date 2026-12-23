"""Numbers as words in the owner's language, for the voice (server/number_words.yaml): 2300 -> "બે હજાર ત્રણસો".

Hindi, its neighbours and English have their own tables in server/voice.py.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

SAME = {"tcy": "kn"}  # Tulu notes are read by the Kannada voice, and prices are said in Kannada
LIMIT = 10_000_000  # one crore: a larger number is read digit by digit


@lru_cache(maxsize=1)
def load() -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load(Path(__file__).with_suffix(".yaml").read_text(encoding="utf-8"))
    for w in raw.values():
        w["ones"] = [x.strip() for x in w["ones"].split("|")]
        w["hundreds"] = w["hundreds"].split("|")
        more = w["hundreds_and"].split("|") if "hundreds_and" in w else []
        w["hundreds_and"] = more + w["hundreds"][len(more) :]
    return raw


def known(lang: str) -> bool:
    return SAME.get(lang, lang) in load()


def point(lang: str) -> str:
    return load()[SAME.get(lang, lang)]["point"]


def digits(n: str, lang: str) -> str:
    """A part number as it is read off the part: 6205 -> six two zero five."""
    ones = load()[SAME.get(lang, lang)]["ones"]
    return " ".join(ones[int(d)] for d in n)


def _many(w: dict[str, Any], n: int, unit: str, more: bool) -> str:
    """n thousands or lakhs; `more`: something follows, and in some languages the ending changes then."""
    odd = w.get(f"{unit}s_and", w.get(f"{unit}s", {})) if more else w.get(f"{unit}s", {})
    if n in odd:
        return odd[n]
    count = w["one"] if n == 1 and "one" in w else w["ones"][n]
    form = w.get(f"{unit}_and", w[unit]) if more else w[unit]
    if form.startswith("{n}") and form[3] != " ":  # Tamil and Malayalam write it as one word
        count = count.removesuffix(w["drop"])
    return form.replace("{n}", count)


def say(n: int, lang: str) -> str:
    """1,56,960 -> one lakh, fifty six thousand, nine hundred, sixty in the words of this language."""
    w = load()[SAME.get(lang, lang)]
    if n >= LIMIT:
        return digits(str(n), lang)
    if n == 0:
        return w["ones"][0]
    out = []
    lakhs, rest = divmod(n, 100_000)
    if lakhs:
        out.append(_many(w, lakhs, "lakh", bool(rest)))
    thousands, rest = divmod(rest, 1000)
    if thousands:
        out.append(_many(w, thousands, "thousand", bool(rest)))
    hundreds, rest = divmod(rest, 100)
    if hundreds:
        out.append(w["hundreds_and" if rest else "hundreds"][hundreds - 1])
    if rest:
        out.append(w["ones"][rest])
    return " ".join(out)
