"""Owner languages beyond the first five, from server/regional_langs.yaml: all 22 languages of the Eighth Schedule
(with Hindi, Marathi and Gujarati) and more regional languages (Bhojpuri, Rajasthani, Chhattisgarhi, Haryanvi,
Tulu, Khasi, Mizo).

Each language is one block in that file, so a native speaker can review it in one place. This module adds
the blocks to the same tables the first five owner languages live in: the fault knowledge base and the
presets (at load, before their schema checks), and the alert, reply, onboarding and warranty templates
(at import, in the modules that own them). Nothing here invents text: every string is in the YAML file.

A block may leave entries out. Each missing entry comes from the block's `fallback` language (another block,
or one of the first five), the language its owners most often also read: Assamese -> Bengali,
Konkani -> Marathi, Bhojpuri -> Hindi, Kashmiri -> Urdu, and English at the end of every chain.
"""

from functools import cache
from typing import Any

import yaml

from .config import ROOT

FILE = ROOT / "server" / "regional_langs.yaml"
BASE = ("en", "hi", "mr", "hi_latn", "gu")  # the first five: complete in every table
FAULT_FIELDS = ("name", "what", "part", "technician", "if_ignored")
_MISSING = object()


@cache
def load() -> dict[str, dict[str, Any]]:
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))


def codes() -> tuple[str, ...]:
    return tuple(load())


def chain(lang: str) -> list[str]:
    """The languages a missing entry is taken from, nearest first, ending in a base language."""
    out, cur = [], lang
    while cur not in BASE:
        cur = load()[cur].get("fallback") or "en"
        if cur in out or cur == lang:
            raise ValueError(f"fallback loop at {lang}")
        out.append(cur)
    return out


def _own(lang: str, path: tuple[str, ...]) -> Any:
    v: Any = load()[lang]
    for p in path:
        if not isinstance(v, dict) or p not in v:
            return _MISSING
        v = v[p]
    return v


def _get(lang: str, path: tuple[str, ...]) -> tuple[Any, str]:
    """(value, the language it came from); the value is _MISSING when the chain reaches a base language."""
    for src in (lang, *chain(lang)):
        if src in BASE:
            return _MISSING, src
        v = _own(src, path)
        if v is not _MISSING:
            return v, src
    return _MISSING, "en"  # unreachable: a chain ends in a base language


def pick(*path: str) -> dict[str, Any]:
    """{lang: value} for one entry, for every language whose block (or a block it falls back to) has it."""
    out = {}
    for lang in codes():
        v, _ = _get(lang, path)
        if v is not _MISSING:
            out[lang] = v
    return out


def own(*path: str) -> dict[str, Any]:
    """{lang: value} only for the blocks that have this entry themselves (no fallback)."""
    return {lang: v for lang in codes() if (v := _own(lang, path)) is not _MISSING}


def extend(table: dict[str, Any], *path: str) -> dict[str, Any]:
    """Add every regional language's entry at `path` to an existing {lang: value} table (a missing entry takes the
    fallback language's value from the table itself); returns the table."""
    for lang in codes():
        v, src = _get(lang, path)
        table[lang] = table[src] if v is _MISSING else v
    return table


def fill(table: dict[str, Any]) -> dict[str, Any]:
    """Give every regional language a value in a {lang: value} table that has the base languages, from its own
    entry if the table has one, else along its fallback chain."""
    for lang in codes():
        if lang not in table:
            table[lang] = next(table[src] for src in (*chain(lang), "en") if src in table)
    return table


def merge_faults(kb: dict[str, Any]) -> dict[str, Any]:
    """Add the regional owner text to server/faults.yaml as loaded (in place, before validate())."""

    def put(table: dict[str, Any], lang: str, *path: str) -> None:
        v, src = _get(lang, ("faults", *path))
        table[lang] = table[src] if v is _MISSING else v

    for lang in codes():
        put(kb["disclaimer"], lang, "disclaimer")
        for lvl, labels in kb["severity"]["labels"].items():
            put(labels, lang, "severity", lvl)
        for key, fault in kb["faults"].items():
            put(fault["name"], lang, key, "name")
            put(fault["what"], lang, key, "what")
            put(fault["fix"]["part"], lang, key, "part")
            put(fault["fix"]["technician"], lang, key, "technician")
            put(fault["if_ignored"]["what"], lang, key, "if_ignored")
    return kb


def merge_presets(p: dict[str, Any]) -> dict[str, Any]:
    """Add the regional factory and machine names (and their everyday part names) to data/presets.yaml."""
    for lang in codes():
        for key, preset in p["presets"].items():
            v, src = _get(lang, ("presets", key, "name"))
            preset["name"][lang] = preset["name"][src] if v is _MISSING else v
            for m in preset["machines"]:
                v, src = _get(lang, ("presets", key, m["kind"]))
                m["name"][lang], m["parts"][lang] = (m["name"][src], m["parts"][src]) if v is _MISSING else v
    return p
