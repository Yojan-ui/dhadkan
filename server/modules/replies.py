"""Module questions on WhatsApp, and which question a reply answers.

Every inbound path (Meta, Twilio, the built-in link, the simulated phones) asks route() first. It answers a
module question only when there is no doubt:
  * "1 K7Q2": the question with that code, sent to this phone, whose owner number this still is;
  * "1" alone: only when this is the one thing waiting for this phone's answer. With an alert, a booking, a
    planner question or a mechanic's job also open, a bare number keeps its meaning and never lands here;
  * several module questions: nothing is decided, the owner gets the list with the codes.
A reply with a code never reaches the other parsers, so it cannot book a mechanic. Typed words ("haan", "yes") never
answer a module question. A voice note can, only when this is the one open question for the phone, and only after
Dhadkan has said back what it heard and the owner confirmed (server/voice_reply.VoiceReplies.module_answer).
"""

import json
import re
import time
from typing import Any

from server.planner import grounding

from . import codes, say
from .base import Said
from .codes import CODE, code

__all__ = ["CODE", "Replies", "code"]
HOURS = 48.0  # an unanswered module question closes after this (assumption)
SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_questions (
  id TEXT PRIMARY KEY, ref TEXT, module TEXT, factory TEXT, key TEXT, phone TEXT, lang TEXT, text TEXT, options TEXT,
  payload TEXT, approval TEXT, status TEXT, asked REAL, expires REAL, answered REAL, choice INTEGER);
"""


def digits(phone: str | None) -> str:
    return "".join(c for c in str(phone or "") if c.isdigit())


class Replies:
    def __init__(self, registry: Any) -> None:
        self.r = registry
        self.db = registry.store.db
        self.db.executescript(SCHEMA)

    # ------------------------------------------------------------------ asking
    def ask(self, *, module: str, factory: str, key: str, text: str, options: list[dict[str, Any]],
            kind: str | None = None, payload: dict[str, Any] | None = None, sources: list[Any] | None = None,
            hours: float = HOURS, cooldown_days: float = 0.0, case_id: str | None = None,
            approval: str | None = None, phone: str | None = None, lang: str | None = None) -> dict[str, Any]:  # fmt: skip
        """Send a numbered question to the factory's owner. The same key is not asked again while it is open, nor
        within cooldown_days of a no. kind: the approval it decides ("approve" / "decline" options); approval: an
        approval already requested (bound to its payload) that this question decides instead. phone / lang: the
        number an alert went to (Demo mode's number for its machine) and its language."""
        from server.wa_loops import owner_phone

        now = time.time()
        with self.r.lock:
            self._expire(now)
            row = self.db.execute("SELECT * FROM mod_questions WHERE module=? AND factory=? AND key=? ORDER BY asked DESC LIMIT 1",
                                  (module, factory, key)).fetchone()  # fmt: skip
            if row and (row["status"] == "open" or (row["status"] == "declined" and now - row["answered"] < cooldown_days * 86400)):  # fmt: skip
                return self._row(row)
            opts = [{"n": i, **o} for i, o in enumerate(options, 1)]
            lang = lang or self.r.lang(factory)
            n = self.db.execute("SELECT COUNT(*) FROM mod_questions").fetchone()[0]
            qid = f"{module}:{factory}:{key}:{n + 1}"
            ref = self._free_code(qid)
            how = " / ".join(f"{o['n']} {ref}" for o in opts)
            body = "\n".join([text, *(f"{o['n']} = {o['label']}" for o in opts), say.render("replies", "how", lang, how=how)])  # fmt: skip
            v = say.validate(body, [payload or {}, *(sources or [])], [o["n"] for o in opts])
            if not v["ok"]:
                self.r.store.log("system", "module_text_refused", None, module=module, key=key,
                                 found=len(v["problems"]), kinds=sorted({p["kind"] for p in v["problems"]}))  # fmt: skip
                return {
                    "error": "the question has a figure that is not in its sources",
                    "problems": v["problems"],
                }
            aid = approval
            if kind and aid is None:
                aid = self.r.gate.request(
                    module, factory, self.r.action_of_gate(kind), payload or {}, text[:300], case_id
                )
            phone = phone or owner_phone(self.r.alerts, factory)
            self.db.execute(
                "INSERT INTO mod_questions (id, ref, module, factory, key, phone, lang, text, options, payload, approval,"
                " status, asked, expires) VALUES (?,?,?,?,?,?,?,?,?,?,?,'open',?,?)",
                (qid, ref, module, factory, key, phone, lang, text, json.dumps(opts, ensure_ascii=False),
                 json.dumps(payload or {}, ensure_ascii=False), aid, now, now + hours * 3600),
            )  # fmt: skip
            self.db.commit()
            self.r.store.log(f"module:{module}", "question_asked", case_id, ref=ref, key=key, factory=factory)
            self.r.alerts.notifier.send(machine="-", factory=factory, severity="info", to=phone, lang=lang, body=body,
                                        kind="module")  # fmt: skip
            return self.get(qid)

    def _free_code(self, qid: str) -> str:
        used = {r["ref"] for r in self.db.execute("SELECT ref FROM mod_questions WHERE status='open'")}
        return next(c for i in range(1000) if (c := code(f"{qid}:{i}")) not in used)

    def _expire(self, now: float) -> None:
        for r in self.db.execute("SELECT id, approval FROM mod_questions WHERE status='open' AND expires<?", (now,)).fetchall():  # fmt: skip
            self.db.execute("UPDATE mod_questions SET status='expired' WHERE id=?", (r["id"],))
            if r["approval"]:
                self.db.execute("UPDATE approvals SET status='expired', note='no answer' WHERE id=? AND status='requested'",
                                (r["approval"],))  # fmt: skip
        self.db.commit()

    def withdraw(self, module: str, key: str, why: str) -> bool:
        """Take back an open question that no longer makes sense (its dealer ran out): a late answer to its code
        decides nothing, and its approval can no longer be given."""
        with self.r.lock:
            rows = self.db.execute("SELECT id, ref, approval FROM mod_questions WHERE module=? AND key=? AND status='open'",
                                   (module, key)).fetchall()  # fmt: skip
            for r in rows:
                self.db.execute("UPDATE mod_questions SET status='withdrawn' WHERE id=?", (r["id"],))
                if r["approval"]:
                    self.db.execute("UPDATE approvals SET status='expired', note=? WHERE id=? AND status='requested'",
                                    (why, r["approval"]))  # fmt: skip
                self.r.store.log(
                    f"module:{module}", "question_withdrawn", None, ref=r["ref"], key=key, why=why
                )
            self.db.commit()
        return bool(rows)

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        return {**dict(r), "options": json.loads(r["options"]), "payload": json.loads(r["payload"])}

    def get(self, qid: str) -> dict[str, Any]:
        return self._row(self.db.execute("SELECT * FROM mod_questions WHERE id=?", (qid,)).fetchone())

    def open_for(self, phone: str) -> list[dict[str, Any]]:
        with self.r.lock:
            self._expire(time.time())
            rows = self.db.execute(
                "SELECT * FROM mod_questions WHERE status='open' ORDER BY asked, id"
            ).fetchall()
        return [self._row(r) for r in rows if digits(r["phone"]) and digits(r["phone"]) == digits(phone)]

    # ------------------------------------------------------------------ who is asking
    def factories_of(self, phone: str) -> tuple[str, ...]:
        """Every factory whose owner number this is, now (DHADKAN_PHONE_<f>, or a demo number in a dry run)."""
        from server.wa_loops import owner_phone

        d = digits(phone)
        own = [f for f in self.r.brain.c.factories if d and digits(owner_phone(self.r.alerts, f)) == d]
        # Demo mode: the number typed on the Demo form is the owner's number for its machine (and only that one)
        machines = self.r.brain.c.machines
        demo = [machines[m]["factory"] for m, ph in getattr(self.r.alerts, "contact_override", {}).items()
                if d and digits(ph) == d and m in machines]  # fmt: skip
        return tuple(dict.fromkeys([*own, *demo]))

    def other_open(self, phone: str, factories: tuple[str, ...]) -> bool:
        """Something that is not a module question is waiting for this phone's "1" or "2"."""
        b, d = self.r.brain, digits(phone)
        rows = self.r.alerts.notifier.db.execute(
            "SELECT to_phone FROM alerts WHERE kind IN ('alert','escalation') AND reply IS NULL"
        )
        if any(digits(r["to_phone"]) == d for r in rows):
            return True
        if any(b.store.questions(factory=f, open_only=True) or b.open_investigation(f) or b.open_approval(f) for f in factories):  # fmt: skip
            return True
        if b.live.flow.latest_open(phone) is not None or b.wa.pending_ask(phone, None) is not None:
            return True
        job = b.desk.job_for(phone)
        return bool(job and job["status"] in ("sent", "accepted", "on_the_way"))

    # ------------------------------------------------------------------ an incoming text
    def route(self, phone: str, text: str | None, send: Any = None) -> dict[str, Any] | None:
        """None: not for a module, the other paths handle it. Otherwise it was handled here."""
        t = grounding.norm(text or "").strip()
        if not t:
            return None
        factories = self.factories_of(phone)
        for i in self.r.intents() if factories else []:
            details = i.match(t)
            if details is not None:
                lang = self.r.lang(factories[0])
                reply = i.run(Said(factories, lang, t, details))
                if reply:
                    self._reply(phone, factories[0], reply, send)
                return {"module_intent": i.name}
        ref, words = codes.find(t), t.split()
        bare = re.fullmatch(r"(\d+)\s*[.)]?", t)
        if ref and len(words) <= 3:
            return self._coded(phone, factories, ref, words, send)
        if not bare or not factories:
            return None
        mine = [q for q in self.open_for(phone) if q["factory"] in factories]
        if not mine or self.other_open(phone, factories):
            return None
        if len(mine) > 1:
            lines = [f"{q['ref']}: {q['text'].splitlines()[0][:80]}" for q in mine]
            head = say.render(
                "replies", "which", self.r.lang(factories[0]), eg=f"{bare.group(1)} {mine[0]['ref']}"
            )
            self._reply(phone, factories[0], "\n".join([head, *lines]), send)
            return {"module_question": None, "open": [q["ref"] for q in mine]}
        if self.r.brain.live.alerts.notifier.answered_on_screen(phone, t):
            return self._answer(phone, mine[0], 0, send)  # maybe a late yes to the alert: ask for the code
        return self._answer(phone, mine[0], int(bare.group(1)), send)

    def _coded(
        self, phone: str, factories: tuple[str, ...], ref: str, words: list[str], send: Any
    ) -> dict[str, Any]:
        if not factories:  # not an owner's number: nothing is decided, and it is nobody else's reply either
            return {"module_question": None, "why": "not an owner's number"}
        nums = [int(m.group(1)) for w in words if (m := re.fullmatch(r"(\d)[.)]?", w))]
        q = next((x for x in self.open_for(phone) if x["ref"] == ref and x["factory"] in factories), None)
        if q is None:
            self._reply(
                phone, factories[0], say.render("replies", "closed", self.r.lang(factories[0]), ref=ref), send
            )
            return {"module_question": None, "why": "not open"}
        return self._answer(phone, q, nums[0] if len(nums) == 1 else 0, send)

    def _answer(self, phone: str, q: dict[str, Any], n: int, send: Any) -> dict[str, Any]:
        opt = next((o for o in q["options"] if o["n"] == n), None)
        if opt is None:
            how = " / ".join(f"{o['n']} {q['ref']}" for o in q["options"])
            self._reply(phone, q["factory"], say.render("replies", "how", q["lang"], how=how), send)
            return {"module_question": q["ref"], "understood": False}
        yes = opt["means"] != "decline"
        with self.r.lock:
            cur = self.db.execute("UPDATE mod_questions SET status=?, answered=?, choice=? WHERE id=? AND status='open'",
                                  ("answered" if yes else "declined", time.time(), n, q["id"]))  # fmt: skip
            self.db.commit()
            if cur.rowcount != 1:  # answered in the meantime
                return {"module_question": q["ref"], "why": "already answered"}
            if q["approval"] and opt["means"] in ("approve", "decline"):
                self.r.brain.agent.decide(q["approval"], "approved" if yes else "rejected", by="owner", channel="whatsapp",
                                          ref=f"code:{q['ref']}")  # fmt: skip
            self.r.store.log(
                "owner", "question_answered", None, ref=q["ref"], module=q["module"], means=opt["means"]
            )
        reply = None
        m = self.r.modules.get(q["module"])
        try:
            reply = m.answered(q, opt) if m else None
        except (
            Exception
        ) as e:  # the answer is recorded; the module's own step failed and says so in the audit
            self.r.store.log(
                "system", "module_failed", None, module=q["module"], at="answered", error=type(e).__name__
            )
        self._reply(
            phone,
            q["factory"],
            reply or say.render("replies", "yes_done" if yes else "no_done", q["lang"]),
            send,
        )
        self.r.brain.live.version += 1  # the screens show the answer now, not with the next reading
        return {"module_question": q["ref"], "chose": n, "means": opt["means"]}

    def _reply(self, phone: str, factory: str, text: str, send: Any) -> None:
        if send is not None:
            send(text)
            return
        self.r.alerts.notifier.send(machine="-", factory=factory, severity="info", to=phone, lang=self.r.lang(factory),
                                    body=text, kind="module")  # fmt: skip
