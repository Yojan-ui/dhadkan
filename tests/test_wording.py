"""Docs and screens say "time to the maintenance threshold" as a range, with a severity band: never a failure
date ("days to failure", "likely 2-5 days", "days to fault level"). History files and run records keep their
old words (they record what was said then); data keys such as days_to_failure in run records are not text."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANNED = re.compile(
    r"days[ -]to[ -](failure|fault level)|likely 2[–-]5 days|fault level in \d", re.IGNORECASE
)
HISTORY = {
    "docs/AUDIT.md",
    "docs/AGENTIC_PLAN.md",
    "tests/test_wording.py",
}  # what was said before, and this test


def tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True
    )
    return [f for f in out.stdout.splitlines() if not f.startswith("docs/runs/")]


def test_no_failure_date_wording_in_docs_screens_or_messages():
    bad = []
    for f in tracked():
        if f in HISTORY or Path(f).suffix not in {".md", ".py", ".ts", ".tsx", ".yaml", ".json", ".html"}:
            continue
        p = ROOT / f
        if not p.is_file():
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if BANNED.search(line):
                bad.append(f"{f}:{n}: {line.strip()[:100]}")
    assert not bad, "say 'time to the maintenance threshold' with a range:\n" + "\n".join(bad)
