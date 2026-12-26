"""The repair loop: the owner's "1" to an alert hands the whole repair to the maintenance agent, end to end.

    owner replies 1 to an alert (WhatsApp, the built-in link, the owner screen)
      -> start(): a case whose booking approval IS that reply (maint/agent.adopt, logged with the alert as ref)
      -> the agent: recall -> find a mechanic -> parts -> cost -> book (the job goes to the mechanic's WhatsApp,
         server/wa_loops.MechanicDesk: 1 / 2 / 3, "raste mein", photo + "ho gaya")
      -> ask_parts: the part, the dealer (MOCK) and the typical price (faults.yaml); only the owner's own
         "1 <code>" orders it (a purchase approval bound to that exact part and dealer)
      -> follow_up(): a mechanic who has not answered is reminded once; no answer at all re-plans
      -> choosing again (server/modules/replan.py): the mechanic says no, or the dealer has run out of the part
      -> verify: the readings after the repair against the machine's own normal (Demo mode: the healthy start of
         the same NASA IMS run, labelled), the signed record, and a line in the machine's khata
      -> the owner is told the result in their language; "khata" on WhatsApp shows the history.

Nothing here can stop, start or control a machine. Every rupee figure comes from faults.yaml (cost_range) and every
part and dealer from the MOCK dealer list (data/sim/parts_mock.json); orders go to no real dealer.
"""

import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException

from server.maint.agent import payload_sha
from server.maint.tools import OWNER_WORD, cost_range
from server.notify import env

from . import replan, say
from .base import Intent, Module, Said

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_repair_khata (
  id INTEGER PRIMARY KEY, created REAL, day TEXT, machine TEXT, factory TEXT, case_id TEXT, technician TEXT,
  work TEXT, fault TEXT, part TEXT, order_ref TEXT, cost_low INTEGER, cost_high INTEGER, cost_source TEXT,
  outcome TEXT, record_sha256 TEXT, label TEXT);
CREATE TABLE IF NOT EXISTS mod_repair_orders (
  id INTEGER PRIMARY KEY, created REAL, case_id TEXT, machine TEXT, part TEXT, dealer TEXT, low_inr INTEGER,
  high_inr INTEGER, approval TEXT, label TEXT);
CREATE TABLE IF NOT EXISTS mod_repair_nudges (case_id TEXT, technician TEXT, day TEXT, at REAL,
  PRIMARY KEY (case_id, technician, day));
""" + replan.SCHEMA
KHATA_WORDS = re.compile(
    r"^\s*(khata|khaata|khatha|खाता|हिसाब|hisab|hisaab|ledger|repair history)\s*[?!.]*\s*$", re.I
)
OUTCOME = {"fixed": "verified_fixed", "partly": "verified_partly", "failed": "verified_failed"}


def _nudge_after_s() -> float:
    """Half of the mechanic's reply window (DHADKAN_MECHANIC_REPLY_HOURS, default 4 h): one reminder."""
    try:
        hours = float(env.get("DHADKAN_MECHANIC_REPLY_HOURS") or 4.0)
    except ValueError:
        hours = 4.0
    return hours * 3600 / 2


class RepairModule(Module):
    name, label = "repair", "LIVE"  # the loop runs on real replies; dealer orders are MOCK (labelled on each)

    def __init__(self, registry: Any) -> None:
        self.r = registry
        self.b = registry.brain
        ag = self.b.agent
        ag.parts_hook = self.parts
        ag.replay_hook = self.replay
        ag.owner_text = self.owner_text
        signed = ag.on_verified

        def on_verified(c: dict[str, Any], res: dict[str, Any], repair_id: int, after: list[float]) -> Any:
            rec = signed(c, res, repair_id, after) if signed is not None else None
            self.write_khata(c, res, rec)
            demo = self.b.live.demo
            if demo.get("hold") and demo.get("machine") == c["machine"]:
                demo["phase"] = "repair finished"
            return rec

        ag.on_verified = on_verified
        self.replans = replan.Replans(self)

    def schema(self) -> str:
        return SCHEMA

    # ------------------------------------------------------------------ the owner's yes
    def is_alert_case(self, c: dict[str, Any] | None) -> bool:
        return bool(c) and c["context"].get("source") == "alert"  # type: ignore[index]

    def start(self, alert: dict[str, Any], channel: str = "whatsapp") -> dict[str, Any]:
        """The owner said 1 to this alert. Returns the case. The alert's own reply was logged by the caller."""
        live, mid = self.b.live, alert["machine"]
        card = live.alerts.card(mid, "en") or {}
        fault = card.get("fault") if card.get("fault") in say_faults() else None
        replay = mid in self.b.c.ims or self.b.base.model(mid, 1) is None
        ctx = {"alert": alert.get("id"), "verify": "replay" if replay else "readings", "phone": alert.get("to_phone"),
               "lang": alert.get("lang")}  # fmt: skip
        with self.r.lock:
            case = self.b.agent.adopt(mid, fault=fault, by="owner", channel=channel, ref=f"alert:{alert.get('id')}",
                                      context=ctx)  # fmt: skip
            if (
                mid in self.b.c.ims
            ):  # Demo mode: the replay holds still while the repair happens (its clock is fast)
                live.demo["hold"] = True
            self.b.agent.tick()
            self.b.version += 1
            live.version += 1
        return self.b.store.case(case["id"])

    # ------------------------------------------------------------------ hooks into the agent
    def _lang(self, c: dict[str, Any]) -> str:
        from server import diagnosis

        lang = c["context"].get("lang") or self.b.live.alerts.owner_lang(c["machine"])
        return lang if lang in diagnosis.LANGS else "en"

    def _name(self, c: dict[str, Any]) -> str:
        return str(self.b.c.machines[c["machine"]]["name"])

    def _when(self, day: str, lang: str) -> str:
        today = datetime.fromtimestamp(self.b.clock()).date()
        try:
            n = (date.fromisoformat(day) - today).days
        except ValueError:
            return day
        if n <= 0:
            return say.render("repair", "when_0", lang)
        if n == 1:
            return say.render("repair", "when_1", lang)
        return say.render("repair", "when_n", lang, n=n)

    def owner_text(self, c: dict[str, Any], purpose: str, text: str) -> str | None:
        """The fixed plan's owner messages, in the owner's language, for cases this loop runs. None: English."""
        c = self.b.store.case(c["id"])
        if not self.is_alert_case(c):
            return None
        lang, name = self._lang(c), self._name(c)
        src: list[Any] = [{"machine": name}]
        if purpose.startswith("booked:"):
            _, tid, day = purpose.split(":", 2)
            tech = self.b.agent.t.technicians.get(tid)
            when = self._when(day, lang)
            return self.r.say("repair", "booked", lang, [*src, tech, {"when": when, "day": day}],
                              tech=tech["name"], machine=name, when=when)  # fmt: skip
        if purpose.startswith("replan:"):
            tech = self.b.agent.t.technicians.get(purpose.split(":", 1)[1])
            return self.r.say("repair", "replan", lang, [*src, tech], tech=tech["name"], machine=name)
        if purpose.startswith("no_technician"):
            return self.r.say("repair", "no_mechanic", lang, src, machine=name)
        if purpose.startswith("part_none"):
            return self.r.say("repair", "part_none", lang, src, machine=name)
        if purpose == "verified":
            outcome = (c["context"].get("verification") or {}).get("outcome")
            if outcome not in OUTCOME:
                return None
            body = self.r.say("repair", OUTCOME[outcome], lang, src, machine=name)
            row = self.khata_rows(machine=c["machine"], limit=1)
            note = say.render("repair", "khata_saved", lang) if row and row[0]["case_id"] == c["id"] else ""
            return f"{body} {note}".strip()
        return None

    def parts(self, c: dict[str, Any]) -> dict[str, Any]:
        """ask_parts: the part the named fault needs, from the MOCK dealer list, with the typical price from
        faults.yaml. Asked once; the owner's own coded reply orders it."""
        fault = c["context"].get("fault")
        if not fault:
            return {"skipped": "no fault named yet: the mechanic's inspection decides the part"}
        m = self.b.store.machine(c["machine"])
        cost = cost_range(fault, m["hp"])
        row = pick_part(self.b.agent.t.parts, OWNER_WORD.get(fault, fault), m["mtype"], cost["part"])
        if row is None:
            return {"skipped": f"no dealer listed for {fault} on a {m['mtype']}", "part": cost["part"]}
        q = self.ask_part(c, row)
        if q.get("error"):
            return {"asked": False, "why": q["error"], "approval": q["approval"]}
        return {"asked": True, "ref": q["ref"], "approval": q["approval"], "part": row["part"], "dealer": row["dealer"],
                "low_inr": cost["low_inr"], "high_inr": cost["high_inr"], "label": "MOCK"}  # fmt: skip

    def ask_part(self, c: dict[str, Any], row: dict[str, Any], gone: dict[str, str] | None = None,
                 cancelled: bool = False) -> dict[str, Any]:  # fmt: skip
        """One question to the owner for one part from one dealer, with its own approval bound to exactly that.
        gone: the part and dealer it replaces, said first (and that their MOCK order is cancelled, if there was one).
        """
        m = self.b.store.machine(c["machine"])
        cost = cost_range(c["context"]["fault"], m["hp"])
        payload = {"machine": c["machine"], "part": row["part"], "dealer": row["dealer"],
                   "low_inr": cost["low_inr"], "high_inr": cost["high_inr"], "label": "MOCK"}  # fmt: skip
        aid = f"{c['id']}:purchase:{payload_sha('order_part', payload)[:8]}"
        summary = f"Order {row['part']} from {row['dealer']} for {self._name(c)} (MOCK dealer)"
        self.b.store.request_approval(aid, c["id"], "purchase", summary, (cost["low_inr"], cost["high_inr"]),
                                      payload_sha=payload_sha("order_part", payload))  # fmt: skip
        lang, name = self._lang(c), self._name(c)
        lead = int(row.get("lead_days") or 0)
        stock_w = say.render("repair", "in_stock" if row["in_stock"] else "lead_1" if lead == 1 else "lead", lang, n=lead)  # fmt: skip
        text = say.render("repair", "part_q", lang, machine=name, part=row["part"], dealer=row["dealer"],
                          lo=cost["low_inr"], hi=cost["high_inr"], stock=stock_w)  # fmt: skip
        if gone:
            first = [say.render("repair", "part_gone", lang, **gone)]
            first += [say.render("repair", "order_cancelled", lang)] if cancelled else []
            text = " ".join([*first, text])
        # a mechanic found later than this must not come before the part does
        arrives = (datetime.fromtimestamp(self.b.clock()).date() + timedelta(days=lead)).isoformat()
        cur = self.b.store.case(c["id"])
        self.b.store.update_case(c["id"], cur["version"], context=cur["context"] | {"part_day": arrives})
        f = self.b.c.machines[c["machine"]]["factory"]
        q = self.r.replies.ask(module="repair", factory=f, key=f"part:{c['id']}", text=text,
                               options=[{"label": say.render("repair", "opt_order", lang), "means": "approve"},
                                        {"label": say.render("repair", "opt_skip", lang), "means": "decline"}],
                               payload=payload, sources=[cost, row, {"machine": name, "lead": lead}, gone or {}],
                               case_id=c["id"], approval=aid, phone=c["context"].get("phone"), lang=lang)  # fmt: skip
        return {**q, "approval": aid}

    def answered(self, question: dict[str, Any], option: dict[str, Any]) -> str | None:
        """The owner answered the parts question. Yes: order through the gate (the approval is for this payload)."""
        p, lang = question["payload"], question["lang"]
        cid = _case_of(question)
        if option["means"] != "approve":
            with self.r.lock:  # no part to wait for: the visit may be on any day again
                cur = self.b.store.case(cid)
                self.b.store.update_case(cid, cur["version"], context=cur["context"] | {"part_day": None})
            return say.render("repair", "part_no", lang)
        try:
            with self.r.lock:
                res = self.b.agent.act(
                    cid, "order_part", f"{p['dealer']}:{payload_sha('order_part', p)[:8]}", p
                )
        except Exception as e:  # the yes is recorded; the order did not go: say so, plainly
            self.b.store.log("system", "order_failed", cid, error=type(e).__name__)
            return say.render("repair", "order_failed", lang)
        return self.r.say("repair", "ordered", lang, [p, res], part=p["part"], dealer=p["dealer"])

    def place_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The transport's order_part (after the gate): MOCK. No real dealer exists yet, so it is recorded here."""
        cur = self.b.store.db.execute(
            "INSERT INTO mod_repair_orders (created, case_id, machine, part, dealer, low_inr, high_inr, approval, label)"
            " VALUES (?,?,?,?,?,?,?,?,'MOCK')",
            (time.time(), str(payload.get("idem", "")).split(":order_part:")[0], payload.get("machine"),
             payload.get("part"), payload.get("dealer"), payload.get("low_inr"), payload.get("high_inr"),
             payload.get("approval")),
        )  # fmt: skip
        self.b.store.db.commit()
        return {"id": f"mock-order:{cur.lastrowid}", "label": "MOCK", "dealer": payload.get("dealer"),
                "note": "MOCK dealer: recorded, not sent to anyone"}  # fmt: skip

    def replay(self, c: dict[str, Any]) -> tuple[list[float], list[float], str]:
        """Demo mode: before = the alarm's last readings; after = the healthy start of the same NASA IMS run."""
        from server import prove

        live, mid = self.b.live, c["machine"]
        hist = live.c.history(mid)
        at = [h for h in hist if h["risk"] >= 1.0]
        before = [float(h["risk"]) for h in (at[-3:] if at else hist[-3:])]
        after, note = prove.demo_after_readings(live, mid)
        return before, after, f"DEMO: {note}"

    # ------------------------------------------------------------------ the khata (repair ledger)
    def write_khata(self, c: dict[str, Any], res: dict[str, Any], rec: dict[str, Any] | None) -> None:
        mid = c["machine"]
        ctx = self.b.store.case(c["id"])["context"]
        rep = ctx.get("repair") or {}
        m = self.b.store.machine(mid)
        fault = ctx.get("fault")
        cost = cost_range(fault, m["hp"]) if fault else None
        order = self.replans.order(c["id"])  # not one that was cancelled because the dealer ran out
        sim = ctx.get("verify") == "replay" or mid in self.b.c.ims
        self.b.store.db.execute(
            "INSERT INTO mod_repair_khata (created, day, machine, factory, case_id, technician, work, fault, part, order_ref,"
            " cost_low, cost_high, cost_source, outcome, record_sha256, label) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), date.today().isoformat(), mid, m["factory"], c["id"], rep.get("technician"), rep.get("work"),
             fault, order["part"] if order else (cost or {}).get("part"), f"mock-order:{order['id']}" if order else None,
             (cost or {}).get("low_inr"), (cost or {}).get("high_inr"), "faults.yaml typical range" if cost else None,
             res["outcome"], (rec or {}).get("sha256"), "DEMO" if sim else "LIVE"),
        )  # fmt: skip
        self.b.store.db.commit()
        self.b.store.log("module:repair", "khata_entry", c["id"], outcome=res["outcome"])

    def khata_rows(
        self, machine: str | None = None, factory: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        q, args = "SELECT * FROM mod_repair_khata WHERE 1=1", []
        if machine:
            q, args = q + " AND machine=?", [*args, machine]
        if factory:
            q, args = q + " AND factory=?", [*args, factory]
        return [dict(r) for r in self.b.store.db.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit))]

    def khata_text(self, s: Said) -> str | None:
        rows = [r for f in s.factories for r in self.khata_rows(factory=f, limit=5)]
        if not rows:
            return say.render("repair", "khata_empty", s.lang)
        lines = [say.render("repair", "khata_head", s.lang)]
        for r in rows[:5]:
            name = self.b.c.machines.get(r["machine"], {}).get("name", r["machine"])
            out = (
                say.render("repair", f"word_{r['outcome']}", s.lang)
                if r["outcome"] in OUTCOME
                else r["outcome"]
            )
            tech = self.b.agent.t.technicians.get(r["technician"])["name"] if r["technician"] else "-"
            money = (say.render("repair", "khata_money", s.lang, lo=r["cost_low"], hi=r["cost_high"])
                     if r["cost_low"] is not None else "")  # fmt: skip
            line = say.render("repair", "khata_row", s.lang, day=r["day"], machine=name, tech=tech, part=r["part"] or "-",
                              outcome=out, money=money, label=r["label"])  # fmt: skip
            lines.append(
                self.r.say("repair", "khata_row", s.lang, [r, {"machine": name}, {"tech": tech}], text=line)
            )
        return "\n".join(lines)

    def intents(self) -> list[Intent]:
        return [Intent("repair_khata", lambda t: {} if KHATA_WORDS.match(t) else None, self.khata_text)]

    # ------------------------------------------------------------------ follow-ups
    def follow_up(self) -> list[str]:
        """Once a minute (OwnerAlerts.tick): remind a mechanic who has not answered the job, once; at the end of the
        reply window the desk records no answer and the agent re-plans with the next mechanic."""
        out = []
        now = time.time()
        with self.r.lock:
            for j in self.b.desk.jobs(open_only=True):
                c = self.b.store.case(j["case_id"])
                if (
                    not self.is_alert_case(c)
                    or j["status"] != "sent"
                    or now - (j["sent"] or now) < _nudge_after_s()
                ):
                    continue
                cur = self.b.store.db.execute(
                    "INSERT OR IGNORE INTO mod_repair_nudges VALUES (?,?,?,?)", (j["case_id"], j["technician"], j["day"], now)
                )  # fmt: skip
                self.b.store.db.commit()
                if cur.rowcount != 1:
                    continue
                lang = j["lang"] or "hi_latn"
                self.b.desk._text_to(j["phone"], j["machine"], j["factory"], lang,
                                     say.render("repair", "nudge", lang, machine=self._name(c)), "mechanic")  # fmt: skip
                self.b.store.log(
                    "module:repair", "mechanic_reminded", j["case_id"], technician=j["technician"]
                )
                out.append(j["case_id"])
            before = {j["case_id"] for j in self.b.desk.jobs() if j["status"] == "no_reply"}
            self.b.desk.tick()
            if {j["case_id"] for j in self.b.desk.jobs() if j["status"] == "no_reply"} - before:
                if not self.b.planner.llm_on:
                    self.b.bus.drain()
                self.b.agent.tick()
        return out

    # ------------------------------------------------------------------ what the screens read
    def timeline(self, cid: str) -> dict[str, Any]:
        st = self.b.store
        try:
            c = st.case(cid)
        except (KeyError, TypeError) as e:
            raise HTTPException(404, "unknown case") from e
        return {"case": {k: c[k] for k in ("id", "machine", "state", "outcome", "urgency")},
                "steps": [{"name": s["name"], "status": s["status"], "error": s["error"]} for s in st.steps(cid)],
                "audit": [{"ts": a["ts"], "actor": a["actor"], "event": a["event"], "detail": a["detail"]}
                          for a in st.audit(cid)],
                "jobs": self.b.desk.jobs(cid),
                "orders": [dict(r) for r in st.db.execute(
                    "SELECT o.*, x.why AS cancelled FROM mod_repair_orders o LEFT JOIN mod_repair_cancelled x"
                    " ON x.order_id=o.id WHERE o.case_id=? ORDER BY o.id", (cid,))],
                "khata": [r for r in self.khata_rows(machine=c["machine"]) if r["case_id"] == cid]}  # fmt: skip

    def router(self) -> Any:
        r = APIRouter(prefix="/api/repair-loop", tags=["repair"])

        @r.get("/khata")
        def khata(machine: str | None = None, factory: str | None = None) -> dict[str, Any]:
            return {
                "rows": self.khata_rows(machine, factory),
                "note": "DEMO rows were verified on replayed readings",
            }

        @r.get("/plan")
        def plan(machine: str) -> dict[str, Any]:
            """Who comes, which part, and every time the plan changed, with the reason and who chose."""
            with self.r.lock:
                return self.replans.plan(machine)

        @r.get("/cases")
        def cases() -> list[dict[str, Any]]:
            with self.r.lock:
                return [{"id": c["id"], "machine": c["machine"], "state": c["state"], "outcome": c["outcome"]}
                        for c in self.b.store.cases() if self.is_alert_case(c)]  # fmt: skip

        @r.get("/cases/{cid:path}")
        def case(cid: str) -> dict[str, Any]:
            with self.r.lock:
                return self.timeline(cid)

        return r


def pick_part(parts: Any, word: str, mtype: str, kb_part: str) -> dict[str, Any] | None:
    """The MOCK dealer row for the part the alert and the mechanic's job already name (faults.yaml): a row with the
    same part number first (any machine type), then this machine type's row, in stock first."""
    rows = [{k: v for k, v in p.items() if k != "price_inr"} | {"source": "MOCK dealer stock (demo)"}
            for p in parts.data["parts"] if p["fault"] == word]  # fmt: skip
    numbers = set(re.findall(r"\d{3,}", kb_part))
    same = [r for r in rows if numbers & set(re.findall(r"\d{3,}", r["part"]))]
    pool = same or [r for r in rows if r["type"] == mtype]
    return sorted(pool, key=lambda r: not r["in_stock"])[0] if pool else None


def _case_of(question: dict[str, Any]) -> str:
    """The case a parts question is about: its approval id is <case>:purchase:<sha>."""
    return str(question["approval"]).rsplit(":purchase:", 1)[0]


def say_faults() -> set[str]:
    from server import diagnosis

    return set(diagnosis.load()["faults"])
