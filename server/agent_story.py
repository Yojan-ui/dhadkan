"""The agent's story, for the Digital Twin's dock: the six steps the owner agent already works in (observe,
diagnose, plan, ask owner, act, verify) for the machine that matters most right now, each line built from a
tool result the app already holds: the risk ranking, the diagnosis card, the alert log, the owner's reply, the
maintenance record and the signed repair records. No sentence here comes from a model, and every rupee is
the card's."""

from __future__ import annotations

import time
from typing import Any

STEPS = ("observe", "diagnose", "plan", "ask owner", "act", "verify")
SUSPECT = ("alarm", "early_match", "watch")
ALERT_WORDS = {
    "sent": "sent to the owner on WhatsApp",
    "dry_run": "written and logged (dry run: no WhatsApp keys, nothing left the laptop)",
    "no_contact": "written and logged (no owner number on file)",
    "queued": "queued until the shed is back online",
    "failed": "WhatsApp send failed, logged",
}
CHOICE_WORDS = {
    "book": "owner replied 1: call the mechanic",
    "later": "owner replied 2: later",
    "details": "owner asked for the full picture (3)",
    "claim": "owner asked for help with the claim (4)",
}


def inr(v: float | None) -> str:
    """₹ with Indian grouping: ₹1,56,960."""
    if v is None:
        return "–"
    n = round(v)
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ("-" if n < 0 else "") + ",".join([*groups, tail])


def _risk_word(r: float | None) -> str:
    if r is None:
        return "–"
    return f"{r:.0f}×" if r >= 10 else f"{r:.2f}×"


def focus_machine(live: Any) -> dict[str, Any] | None:
    """The row the story follows: the riskiest machine at alarm, else at watch, else none."""
    rows = [r for r in live.ranking() if r.get("status") in SUSPECT]
    if not rows:
        return None
    order = {"alarm": 0, "early_match": 1, "watch": 2}
    rows.sort(key=lambda r: (order.get(r["status"], 9), -(r.get("risk") or 0)))
    return rows[0]


def _onset(history: list[dict[str, Any]]) -> str | None:
    """Clock of the first reading of the current stretch at or above the alarm level (risk 1 = alarm)."""
    i = len(history)
    while i > 0 and (history[i - 1].get("risk") or 0) >= 1.0:
        i -= 1
    return history[i]["ts"] if i < len(history) else None


def _epoch_iso(t: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M", time.localtime(t)) if t else None


def story(live: Any, lang: str | None = None) -> dict[str, Any]:
    from . import prove

    c = live.c
    rank = focus_machine(live)
    feed = getattr(getattr(live, "brain", None), "feed", None)
    counts = {"total": len(c.machines), "learning": 0, "ok": 0}
    for r in live.ranking():
        if r.get("status") == "learning":
            counts["learning"] += 1
        elif r.get("status") == "ok":
            counts["ok"] += 1
    base = {
        "label": "DEMO",
        "clock": c.now().isoformat(timespec="minutes") if c.tick_no() >= 0 else None,
        "watched": counts,
        "demo": {"on": bool(live.demo.get("on")), "phase": live.demo.get("phase")},
    }
    if rank is None:
        return {
            **base,
            "machine": None,
            "steps": [{"step": s, "state": "todo", "at": None, "line": None} for s in STEPS],
            "now": (
                f"Listening to {counts['total']} machines; {counts['ok']} sound like their normal self"
                + (f", {counts['learning']} still learning what normal is" if counts["learning"] else "")
            ),
        }

    mid = rank["machine_id"]
    m = c.machines[mid]
    lang = lang or c.factories[m["factory"]]["language"]
    status = rank.get("status")
    is_live = bool(feed is not None and feed.is_live(mid))
    hist = [{"ts": h["ts"], "risk": h["risk"]} for h in c.history(mid)]
    card = live.alerts.card(mid, lang) if status in ("alarm", "early_match") else None
    alerts = [a for a in live.alerts.notifier.recent(50) if a.get("machine") == mid]
    alert = max(alerts, key=lambda a: a.get("created") or 0) if alerts else None
    maint = live._maintenance(mid)
    records = prove.records(live, mid)

    steps: list[dict[str, Any]] = []
    onset = _onset(hist) if status != "watch" else (hist[-1]["ts"] if hist else None)
    steps.append({
        "step": "observe",
        "state": "done",
        "at": onset,
        "line": (
            f"{m['name']} at {_risk_word(rank.get('risk'))} its own alarm level"
            + (f", rising {rank['days_rising']} days" if rank.get("days_rising") else "")
            + (" · at watch, not yet an alarm" if status == "watch" else "")
        ),
    })  # fmt: skip

    fix = (card or {}).get("fix") or {}
    money = (card or {}).get("money") or {}
    cover = (card or {}).get("coverage") or {}
    if card:
        steps.append({
            "step": "diagnose",
            "state": "done",
            "at": onset,
            "line": f"{card['name']['en']}: {card['what']['en']} Named by the {card.get('named_by', 'rules')}.",
        })  # fmt: skip
        lo, hi = fix.get("total_inr") or (None, None)
        plan = f"{fix['part']['en']}, {fix['technician']['en']}, {'-'.join(str(h) for h in fix.get('labour_hours', []))} h"
        if lo is not None:
            plan += f" · fix now {inr(money.get('fix_now_inr', [lo])[0])}-{inr(money.get('fix_now_inr', [lo, hi])[-1])}"
        if money.get("breakdown_inr"):
            plan += f" vs {inr(money['breakdown_inr'])} if it breaks"
        if cover.get("verdict") == "claimable" and cover.get("saves_inr"):
            plan += f" · warranty claimable, saves {inr(cover['saves_inr'][0])}-{inr(cover['saves_inr'][1])}"
        steps.append({"step": "plan", "state": "done", "at": onset, "line": plan})
    else:
        steps.append({
            "step": "diagnose",
            "state": "now" if status == "watch" else "todo",
            "at": None,
            "line": "at watch: more readings before a fault is named" if status == "watch" else None,
        })  # fmt: skip
        steps.append({"step": "plan", "state": "todo", "at": None, "line": None})

    if alert:
        first = (alert.get("body") or "").split("\n", 1)[0]
        steps.append({
            "step": "ask owner",
            "state": "done",
            # the factory clock when the alert went out (quiet hours hold it); the wall clock is another world
            "at": _epoch_iso(alert.get("send_after")),
            "line": f"{ALERT_WORDS.get(alert.get('status'), alert.get('status'))}: “{first[:140]}”",
            "alert": {"status": alert.get("status"), "severity": alert.get("severity"), "lang": alert.get("lang")},
        })  # fmt: skip
    else:
        steps.append({
            "step": "ask owner",
            "state": "now" if card else "todo",
            "at": None,
            "line": "writing the owner's WhatsApp from the card" if card else None,
        })  # fmt: skip

    choice = (alert or {}).get("choice")
    booked = bool(maint.get("job_booked"))
    if booked or choice == "book":
        line = CHOICE_WORDS["book"]
        if maint.get("job_status"):
            line += f" · job {str(maint['job_status']).replace('_', ' ')}"
        steps.append({"step": "act", "state": "done", "at": None, "line": line})
    elif choice:
        steps.append({
            "step": "act",
            "state": "waiting",
            "at": None,
            "line": CHOICE_WORDS.get(choice, f"owner replied {choice}") + " · nothing is booked without a 1",
        })  # fmt: skip
    elif alert:
        steps.append({
            "step": "act",
            "state": "waiting",
            "at": None,
            "line": "waiting for the owner's reply: 1 = call the mechanic, 2 = later · Dhadkan never stops a machine",
        })  # fmt: skip
    else:
        steps.append({"step": "act", "state": "todo", "at": None, "line": None})

    if records:
        r = records[-1]
        steps.append({
            "step": "verify",
            "state": "done",
            "at": None,
            "line": f"signed repair record {r['id']} · sha256 {r['sha256'][:12]}…",
        })  # fmt: skip
    elif booked or choice == "book":
        steps.append({
            "step": "verify",
            "state": "waiting",
            "at": None,
            "line": "after the repair: three readings compared with before, then a signed record",
        })  # fmt: skip
    else:
        steps.append({"step": "verify", "state": "todo", "at": None, "line": None})

    now = next((s for s in steps if s["state"] in ("now", "waiting")), None)
    return {
        **base,
        "label": "LIVE" if is_live else "DEMO",
        "machine": {
            "id": mid,
            "name": m["name"],
            "name_local": m.get("name_local"),
            "factory": m["factory"],
            "status": status,
            "risk": rank.get("risk"),
            "rupees_at_risk": rank.get("rupees_at_risk"),
            "severity": (alert or {}).get("severity") or ((card or {}).get("severity") or {}).get("level"),
        },
        "steps": steps,
        "now": now["line"] if now else "every step done for this machine",
        "lang": lang,
    }
