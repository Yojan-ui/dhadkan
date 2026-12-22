"""How often "Ask Dhadkan" is right, wrong or silent, on questions with known right answers.

    python -m server.ask.evaluate            all sets: dev, seen and seen2 to seen4 (each held out once) and test (held out)
    python -m server.ask.evaluate test -v    the held-out ones, with every miss printed
    python -m server.ask.evaluate langs_test the 27 languages with their own word lists (langs_dev: the ones they were tuned on)
    LIVE=1 python -m server.ask.evaluate     the same with Granite, when Ollama is running

The world is the demo factory at the moment Loom 4 goes on alert. A question counts as
    right    the topic is one of those listed, and the reply has the figures it must have
    silent   "I don't know" to a question it should have answered: annoying, not harmful
             (offered: of these, how often the right question was among its "Did you mean ...?" buttons)
    wrong    any other answer: the one that matters
"""

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

from server.config import ROOT

DIR = ROOT / "kb" / "ask"
SETS = ("dev", "seen", "seen2", "seen3", "seen4", "test")
LANG_SETS = (
    "langs_dev",
    "langs_test",
    "langs_new",
    "langs_last",
)  # language -> topic (a|b: either is right) -> questions
READINGS = (
    60  # the demo bearing's life in this many readings: the same end state as the full run, in a few seconds
)


def world(d: Path) -> Any:
    """The demo factory with Loom 4 on alert, in a temporary folder. Nothing is sent: no keys, dry run."""
    for k in (
        "WA_TOKEN",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_SID",
        "TWILIO_TOKEN",
        "LYZR_API_KEY",
    ):
        os.environ[k] = ""
    os.environ["DHADKAN_DRY_RUN"] = "1"
    if os.environ.get("LIVE") != "1":
        os.environ["DHADKAN_LLM"] = "0"
    from edge import data
    from server import app as app_mod
    from server import imsdemo

    if not (data.RAW / "dcase2020").exists():
        data.RAW = ROOT / "data" / "demo_clips"  # the recordings in the repo, as on the public site
    was, imsdemo.READINGS = imsdemo.READINGS, READINGS
    try:
        live = app_mod.create_app(d / "node.db", d / "registry.db", stream=False).state.live
        asyncio.run(live.run_ims_demo(None, None, tick_s=0))
    finally:
        imsdemo.READINGS = was
    return live


def questions(name: str) -> list[dict[str, Any]]:
    raw = yaml.safe_load((DIR / f"eval_{name}.yaml").read_text(encoding="utf-8"))
    if name in LANG_SETS:
        return [
            {"q": q, "want": want.split("|"), "group": lang}
            for lang, topics in raw.items()
            for want, qs in topics.items()
            for q in qs
        ]
    return [{**q, "group": g} for g, qs in raw.items() for q in qs]


def grade(q: dict[str, Any], out: dict[str, Any]) -> str:
    """right | silent | wrong"""
    ids = {t["topic"] for t in out["trace"]} | {out["topic"]}
    text = out["reply"].lower()
    good = bool(ids & set(q["want"])) and all(x.lower() in text for x in q.get("has") or [])
    good = good and not any(x.lower() in text for x in q.get("hasnt") or [])
    return "right" if good else "silent" if out["topic"] == "none" else "wrong"


def run(live: Any, name: str) -> list[dict[str, Any]]:
    from .engine import answer

    rows = []
    for q in questions(name):
        t = time.perf_counter()
        out = answer(live, q["q"], context={"machine": q["at"]} if q.get("at") else None)
        rows.append({**q, "grade": grade(q, out), "out": out, "ms": 1000 * (time.perf_counter() - t)})
    return rows


def summary(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    s: dict[str, dict[str, int]] = {}
    for r in rows:
        for g in (r["group"], "all"):
            row = s.setdefault(g, {"n": 0, "right": 0, "silent": 0, "offered": 0, "wrong": 0})
            row["n"] += 1
            row["offered"] += r["grade"] == "silent" and bool(
                {x["id"] for x in r["out"]["suggestions"]} & set(r["want"])
            )
            row[r["grade"]] += 1
    return s


def main() -> None:
    names = [a for a in sys.argv[1:] if a in SETS + LANG_SETS] or list(SETS + LANG_SETS)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        live = world(Path(d))
        for name in names:
            rows = run(live, name)
            print(
                f"\n{name}: {len(rows)} questions, median {sorted(r['ms'] for r in rows)[len(rows) // 2]:.0f} ms"
            )
            print(f"{'group':8}{'n':>5}{'right':>8}{'silent':>8}{'offered':>9}{'wrong':>8}")
            for g, s in summary(rows).items():
                print(f"{g:8}{s['n']:5}{s['right']:8}{s['silent']:8}{s['offered']:9}{s['wrong']:8}")
            if name in LANG_SETS:
                same = sum(r["out"]["lang"] == r["group"] for r in rows)
                print(f"answered in the language of the question, with no other hint: {same} of {len(rows)}")
            if "-v" in sys.argv:
                for r in rows:
                    if r["grade"] != "right":
                        o = r["out"]
                        print(f"\n{r['grade'].upper()} [{o['topic']}, want {'/'.join(r['want'])}] {r['q']}\n   {o['reply']}\n   {o['trace']}")  # fmt: skip


if __name__ == "__main__":
    main()
