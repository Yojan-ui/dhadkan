"""More owner languages (Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi, Odia) from server/regional_langs.yaml.

Each language is one block in that file, so a native speaker can review it in one place. This module adds
the blocks to the same tables the first five owner languages live in: the fault knowledge base and the
presets (at load, before their schema checks), and the alert, reply, onboarding and warranty templates
(at import, in the modules that own them). Nothing here invents text: every string is in the YAML file.
"""

from functools import cache
from typing import Any

import yaml

from .config import ROOT

FILE = ROOT / "server" / "regional_langs.yaml"
FAULT_FIELDS = ("name", "what", "part", "technician", "if_ignored")


@cache
def load() -> dict[str, dict[str, Any]]:
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))


def codes() -> tuple[str, ...]:
    return tuple(load())


def pick(*path: str) -> dict[str, Any]:
    """{lang: value} for one entry of every language block, e.g. pick("alert", "template")."""
    out = {}
    for lang, block in load().items():
        v: Any = block
        for p in path:
            v = v[p]
        out[lang] = v
    return out


def extend(table: dict[str, Any], *path: str) -> dict[str, Any]:
    """Add every regional language's entry at `path` to an existing {lang: value} table; returns the table."""
    table.update(pick(*path))
    return table


def merge_faults(kb: dict[str, Any]) -> dict[str, Any]:
    """Add the regional owner text to server/faults.yaml as loaded (in place, before validate())."""
    for lang, block in load().items():
        f = block["faults"]
        kb["disclaimer"][lang] = f["disclaimer"]
        for lvl, label in f["severity"].items():
            kb["severity"]["labels"][lvl][lang] = label
        for key, fault in kb["faults"].items():
            t = f[key]
            fault["name"][lang], fault["what"][lang] = t["name"], t["what"]
            fault["fix"]["part"][lang], fault["fix"]["technician"][lang] = t["part"], t["technician"]
            fault["if_ignored"]["what"][lang] = t["if_ignored"]
    return kb


def merge_presets(p: dict[str, Any]) -> dict[str, Any]:
    """Add the regional factory and machine names (and their everyday part names) to data/presets.yaml."""
    for lang, block in load().items():
        for key, preset in p["presets"].items():
            t = block["presets"][key]
            preset["name"][lang] = t["name"]
            for m in preset["machines"]:
                m["name"][lang], m["parts"][lang] = t[m["kind"]]
    return p
