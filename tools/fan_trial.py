"""Write the fan trial's result: phone checks on a real table fan, healthy and with a coin taped to one blade.

    python -m tools.fan_trial [TRIAL_ID]          (.\\dev.ps1 fan-trial [TRIAL_ID]  /  make fan-trial T=...)

The checks are recorded on the phone at /record/trial (the guided page): 3 checks learn the fan's normal, then
5 healthy checks, then 5 with the coin. The server stores each check (server/phone.py, table phone_checks in
data/brain_maint.db). This reads them, counts

  * catch rate   = coin checks flagged (score at or above the fan's alarm level, 1.0) / coin checks
  * false alarms = healthy checks flagged / healthy checks

and writes docs/FAN_TRIAL.md plus the raw record docs/runs/fan_trial_<UTC>.json. Without TRIAL_ID the newest
trial is used. Nothing is estimated: a phase with no checks stays blank. With no checks at all, the file is
written with blanks (`python -m tools.fan_trial --blank`).
"""

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from edge.config import ROOT, RUNS
from server.phone import ACCEL_NOTE, BASELINE_CHECKS, summarise_trial

DB = ROOT / "data" / "brain_maint.db"
OUT = ROOT / "docs" / "FAN_TRIAL.md"
BLANK = "_not run yet_"


def load(db: Path, trial: str | None) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        if trial is None:
            r = con.execute(
                "SELECT trial FROM phone_checks WHERE trial IS NOT NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if r is None:
                return []
            trial = r[0]
        rows = [
            dict(x) for x in con.execute("SELECT * FROM phone_checks WHERE trial=? ORDER BY id", (trial,))
        ]
    finally:
        con.close()
    for d in rows:
        for k in ("window_risks", "quality", "motion"):
            d[k] = json.loads(d[k] or "null")
        d["flagged"], d["other_phone"] = bool(d["flagged"]), bool(d["other_phone"])
    return rows


def render(s: dict[str, Any] | None, note: str = "", when: str = "") -> str:
    def cell(v: Any) -> str:
        return BLANK if v in (None, "", []) else str(v)

    h = (s or {}).get("healthy") or {}
    c = (s or {}).get("coin") or {}
    risks = lambda xs: " ".join(f"{x:.2f}" for x in xs) if xs else None  # noqa: E731
    return f"""# Fan trial: the owner's phone as the sensor

A measured test of the phone check (`/record`, `server/phone.py`) on a real table fan: does a coin taped to one
blade make the phone's 10-second check go past the fan's alarm level, and do healthy checks stay below it?
Written by `tools/fan_trial.py` from the checks the server stored. **Blank until it is run on a real fan.**

## How to run it

1. Start Dhadkan (`.\\dev.ps1 serve`) and an HTTPS tunnel (`.\\dev.ps1 tunnel`); open `<tunnel>/record/trial`
   on the phone.
2. Pick or add the fan. Fan on at a fixed speed, phone on the fan's base, the same spot each time.
3. {BASELINE_CHECKS} checks learn its normal, then 5 healthy checks.
4. Switch the fan off, tape a coin to one blade, switch it on at the same speed, 5 more checks.
5. On the laptop: `.\\dev.ps1 fan-trial <trial id shown on the page>`.

## Result

| | |
|---|---|
| Trial | {cell((s or {}).get("trial"))} |
| When (UTC) | {cell(when)} |
| Machine | {cell((s or {}).get("machine"))} |
| Phone(s) | {cell(", ".join((s or {}).get("devices") or []))} |
| Accelerometer rate measured (Hz) | {cell(", ".join(str(x) for x in (s or {}).get("accel_rate_hz") or []))} |
| Normal learned from | {cell(f"{s['learn']} phone checks" if s and s.get("learn") else None)} |
| **Catch rate** (coin checks flagged) | **{cell((s or {}).get("catch_rate"))}** |
| **False alarms** (healthy checks flagged) | **{cell((s or {}).get("false_alarms"))}** |
| Told "sounds off" (flagged twice in a row: healthy / coin) | {cell(f"{s['said_off']['healthy']} / {s['said_off']['coin']}" if s and s.get("said_off") and (h.get("n") or c.get("n")) else None)} |
| Healthy scores (1.0 = alarm level) | {cell(risks(h.get("risks")))} |
| Coin scores (1.0 = alarm level) | {cell(risks(c.get("risks")))} |
| Notes | {cell(note)} |

## What this does and does not show

* One fan, one phone, one kind of fault, a handful of checks. It shows the phone path works end to end on a
  real machine; it is not a detection rate for factory machines.
* The score comes from the microphone. Note on the accelerometer: {ACCEL_NOTE}.
* A normal learned from {BASELINE_CHECKS} checks is a short learning period, labelled as such in the app.
* One flagged check is "not sure yet, check once more"; the owner hears "sounds off" only when the next check,
  phone lifted and put back, is flagged too. The catch rate above counts single checks.
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trial", nargs="?", help="trial id from /record/trial (default: the newest)")
    ap.add_argument("--db", type=Path, default=DB)
    ap.add_argument("--note", default="", help="e.g. 'table fan, speed 2, 5 rupee coin'")
    ap.add_argument("--blank", action="store_true", help="write the file with blanks (no checks read)")
    a = ap.parse_args()
    if a.blank:
        OUT.write_text(render(None), encoding="utf-8")
        print(f"wrote {OUT} (blank)")
        return 0
    if not a.db.exists():
        print(f"no database at {a.db}: start Dhadkan and record the trial at /record/trial first")
        return 1
    rows = load(a.db, a.trial)
    if not rows:
        print("no fan trial checks found: record them at /record/trial first")
        return 1
    s = summarise_trial(rows[0]["trial"], rows)
    when = time.strftime("%Y-%m-%d %H:%M", time.gmtime())
    OUT.write_text(render(s, a.note, when), encoding="utf-8")
    RUNS.mkdir(parents=True, exist_ok=True)
    run = RUNS / f"fan_trial_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    run.write_text(json.dumps({**s, "note": a.note}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"catch rate {s['catch_rate'] or 'n/a'}, false alarms {s['false_alarms'] or 'n/a'}")
    print(f"wrote {OUT} and {run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
