"""Changed work or a fault? One question to the owner before a machine that is mostly louder raises an alarm.

A machine that is given more work sounds louder, one that is given less sounds softer, and the rest of its sound
hardly changes. A fault can sound like that too (edge/confirm.py, Policy.mostly_loudness), so Dhadkan asks first:

    "The sound of Loom 1 is louder or softer than its normal. The rest of its sound has hardly changed. Did its work
     change?"   1 = Yes, its work changed   2 = No, same work

  no answer yet   the machine is on watch and no alarm is raised, for at most HOLD_H hours of its own clock;
  1               no alarm, and the visit that was being planned is dropped. After detectors.MIN_ROWS such readings the
                  sound at the new work is learned as a second normal next to the old one (edge/baseline.py, CHANGED
                  WORK; the approval is this answer). A change that is more than loudness raises the alarm as
                  always, also while the new normal is being learned;
  2, or silence   the alarm goes ahead (brain._emit_health).

An owner without a number cannot be asked: the alarm goes ahead at once.
"""

import json
import time
from typing import Any

import numpy as np

from edge.baseline import OWNER_LOAD
from edge.confirm import CHOSEN
from edge.detectors import MIN_ROWS
from edge.summary import S

from . import say
from .base import Module

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_load_checks (machine TEXT PRIMARY KEY, question TEXT, state TEXT, since REAL,
  asked REAL, answered REAL, version INTEGER);
"""  # state: asked | same_work | new_work | learned; since, asked: the machine's own clock
HOLD_H = 8.0  # an alarm waits this long for the owner's answer, at most: one shift (assumption)
LOUDER_LOG10 = 0.1  # 2 dB: the loudness did change (assumption)
ALARM = ("inspect", "maintenance", "urgent_owner_attention")


class LoadModule(Module):
    name = "load"

    def __init__(self, registry: Any) -> None:
        self.r = registry
        self.b = registry.brain
        self.db = registry.store.db

    def schema(self) -> str:
        return SCHEMA

    def row(self, mid: str) -> dict[str, Any] | None:
        r = self.db.execute("SELECT * FROM mod_load_checks WHERE machine=?", (mid,)).fetchone()
        return dict(r) if r else None

    def _set(self, mid: str, **kw: Any) -> None:
        self.db.execute(
            f"UPDATE mod_load_checks SET {', '.join(f'{k}=?' for k in kw)} WHERE machine=?",
            (*kw.values(), mid),
        )
        self.db.commit()

    def _forget(self, mid: str) -> None:
        self.db.execute("DELETE FROM mod_load_checks WHERE machine=?", (mid,))
        self.db.commit()

    def _now(self, mid: str) -> float:
        return time.time() if self.b.feed.is_live(mid) else self.b.c.now().timestamp()

    # ------------------------------------------------------------------ after every assessment
    def review(self, mid: str, h: dict[str, Any], hist: list[dict[str, Any]]) -> dict[str, Any]:
        """The machine's health `h` (server/health.py), with an alarm that rests on loudness held back
        while the owner is asked about it."""
        with self.r.lock:
            row = self.row(mid)
            if not h.get("mostly_loudness"):
                if row and h["urgency"] == "none" and row["state"] != "new_work":
                    self._forget(mid)  # back to its normal: the next time is a new question
                return h
            if row and row["state"] == "new_work":
                self._learn(mid, row, hist)
                row = self.row(mid)
            if row and row["state"] == "learned":
                if any(x["version"] != row["version"] for x in self._loud(hist)):
                    return self._quiet(h)  # these readings were scored before the new normal was learned
                self._forget(mid)  # changed again, away from both normals
                row = None
            if row and row["state"] == "new_work":
                n = min(len(self._usable(hist, row["since"])), MIN_ROWS)
                return self._quiet(h, f"Learning its new normal: {n} of {MIN_ROWS} readings.")
            if h["urgency"] not in ALARM:
                return h
            if row is None:
                row = self._ask(mid, hist)
            if row is None or row["state"] == "same_work":
                return h
            if self._now(mid) - row["asked"] >= HOLD_H * 3600:
                return h
            return h | {
                "status": "watch",
                "urgency": "measure_again",
                "waiting_for": "load",
                "evidence": [
                    *h["evidence"],
                    "Mostly its loudness changed: the owner was asked if its work changed. No alarm before the answer.",
                ],
            }

    @staticmethod
    def _quiet(h: dict[str, Any], more: str = "") -> dict[str, Any]:
        said = "Mostly its loudness changed, and the owner says its work changed."
        return h | {
            "status": "normal",
            "urgency": "none",
            "severity": "none",
            "evidence": [f"{said} {more}".strip()],
        }

    def _loud(self, hist: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The readings the alarm rests on: the last ones in a row at or above the policy's threshold."""
        out: list[dict[str, Any]] = []
        for x in reversed([x for x in hist if x["risk"] is not None][-CHOSEN.streak :]):
            if x["risk"] < CHOSEN.threshold:
                break
            out.append(x)
        return out[::-1]

    # ------------------------------------------------------------------ the question
    def _ask(self, mid: str, hist: list[dict[str, Any]]) -> dict[str, Any] | None:
        from server.wa_loops import owner_phone

        alerts = getattr(self.b.live, "alerts", None)
        m = self.b.c.machines[mid]
        phone = owner_phone(alerts, m["factory"], mid) if alerts is not None else None
        if not phone:
            return None
        lang = alerts.owner_lang(mid)
        loud = self._loud(hist)
        now = np.median(self.b.base.vectors([x["id"] for x in loud])[:, S.log_rms])
        normal = self.b.base.model(mid, self.b.base.nearest(mid, loud[-1]["id"])).loud[0][0]
        if abs(now - normal) < LOUDER_LOG10:  # another detector, not loudness: the question would not be true
            return None
        q = self.r.replies.ask(
            module="load", factory=m["factory"], key=mid, phone=phone, lang=lang,
            payload={"machine": mid, "name": m["name"]},
            text=say.render("load", "ask", lang, machine=m["name"]),
            options=[{"label": say.render("load", "changed", lang), "means": "changed"},
                     {"label": say.render("load", "same", lang), "means": "decline"}],
        )  # fmt: skip
        if "error" in q:
            return None
        self.db.execute("INSERT OR REPLACE INTO mod_load_checks (machine, question, state, since, asked)"
                        " VALUES (?,?,'asked',?,?)", (mid, q["id"], loud[0]["ts"], self._now(mid)))  # fmt: skip
        self.db.commit()
        return self.row(mid)

    def answered(self, question: dict[str, Any], option: dict[str, Any]) -> str | None:
        mid, lang = question["payload"]["machine"], question["lang"]
        changed = option["means"] == "changed"
        with self.r.lock:
            row = self.row(mid)
            if row is None or row["question"] != question["id"]:
                return None  # the machine went back to its normal in the meantime
            self._set(mid, state="new_work" if changed else "same_work", answered=time.time())
            case = self.b.store.open_case(mid)
            if changed and case and not case["context"].get("booked") and "repair" not in case["context"]:
                self.b.agent._close(case["id"], "resolved_without_action", why="the owner changed its work")
            self.b.recheck(mid, ref=f"load:{question['ref']}")
        return self.r.say("load", "will_learn" if changed else "will_alarm", lang, [question["payload"]],
                          machine=question["payload"]["name"])  # fmt: skip

    # ------------------------------------------------------------------ the new normal
    def _usable(self, hist: list[dict[str, Any]], since: float) -> list[int]:
        """The readings the new normal may be learned from: usable, and changed in little more than loudness."""
        return [x["id"] for x in hist if x["ts"] >= since and x["risk"] is not None and x["running"]
                and json.loads(x["quality"])["ok"] and (x["agree"] or 0) <= 2]  # fmt: skip

    def _learn(self, mid: str, row: dict[str, Any], hist: list[dict[str, Any]]) -> None:
        ids = self._usable(hist, row["since"])
        if len(ids) < MIN_ROWS:
            return
        v = self.b.base.propose(mid, ids, OWNER_LOAD, now=self._now(mid))
        self.b.base.approve(mid, v, "owner", row["question"])
        self._set(mid, state="learned", version=v)
        self.r.store.log("agent", "load_learned", None, machine=mid, version=v, readings=len(ids),
                         question=row["question"])  # fmt: skip
        self.b.activity.record("memory", "learn the changed work as a second normal", "completed", machine=mid,
                               reasoning=f"baseline v{v}: the owner said its work changed",
                               tools=["baseline.propose", "baseline.approve"])  # fmt: skip
