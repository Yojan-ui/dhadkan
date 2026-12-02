"""Permissions: the owner owns their data, and nothing about them is shared without a grant.

    consent.ask("A", "cloud_reading", "cloud_llm", ["paper"], days=365, what={lang: "..."})   # a numbered question
    consent.allow("A", "cloud_reading", "cloud_llm", ["paper"], "read_paper", sha=...)         # checked at every use

Denied by default. A grant is for one factory, purpose, recipient and set of fields, ends by itself, and the owner
ends it with "revoke <code>" ("permissions" lists them). Every grant, use, refusal and end is in the audit, with
ids and hashes only. `recipient` is an id ("cloud_llm", "buyer:3"), never a name or a number.
"""

import json
import threading
import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from server import auth

from . import codes, say
from .base import Intent, Module, Said

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_consent_grants (id INTEGER PRIMARY KEY, ref TEXT UNIQUE, factory TEXT, purpose TEXT,
  recipient TEXT, fields TEXT, granted REAL, expires REAL, revoked REAL, approval TEXT);
CREATE TABLE IF NOT EXISTS mod_consent_uses (id INTEGER PRIMARY KEY, grant_ref TEXT, factory TEXT, at REAL, action TEXT,
  sha256 TEXT);
"""


class Consent:
    def __init__(self, registry: Any) -> None:
        self.r = registry
        self.db = registry.store.db
        self.last_job: threading.Thread | None = None  # reading the papers that waited for a yes

    def ask(self, factory: str, purpose: str, recipient: str, fields: list[str], *, days: int,
            what: dict[str, str], cooldown_days: float = 0.0) -> dict[str, Any]:  # fmt: skip
        lang = self.r.lang(factory)
        payload = {"purpose": purpose, "recipient": recipient, "fields": sorted(fields), "days": days}
        return self.r.replies.ask(
            module="consent", factory=factory, key=f"{purpose}:{recipient}", kind="consent", payload=payload,
            text=say.render("consent", "ask", lang, what=what.get(lang) or what["en"], days=days),
            options=[{"label": say.render("consent", "allow", lang), "means": "approve"},
                     {"label": say.render("consent", "deny", lang), "means": "decline"}],
            cooldown_days=cooldown_days,
        )  # fmt: skip

    def grant(self, question: dict[str, Any]) -> str:
        """Called only for an answered question whose approval the owner gave."""
        a = self.r.store.approval(question["approval"])
        if a is None or a["status"] != "approved":
            raise PermissionError("no approved answer for this permission")
        p, now = question["payload"], time.time()
        with self.r.lock:
            used = {r["ref"] for r in self.db.execute("SELECT ref FROM mod_consent_grants")}
            ref = next(c for i in range(5000) if (c := codes.code(f"grant:{question['id']}:{i}")) not in used)
            self.db.execute("INSERT INTO mod_consent_grants (ref, factory, purpose, recipient, fields, granted, expires,"
                            " approval) VALUES (?,?,?,?,?,?,?,?)",
                            (ref, question["factory"], p["purpose"], p["recipient"], json.dumps(p["fields"]), now,
                             now + p["days"] * 86400, question["approval"]))  # fmt: skip
            self.db.commit()
            self.r.store.log("owner", "consent_granted", None, ref=ref, factory=question["factory"], **p)
        return ref

    def active(self, factory: str) -> list[dict[str, Any]]:
        with self.r.lock:
            rows = self.db.execute("SELECT * FROM mod_consent_grants WHERE factory=? AND revoked IS NULL AND expires>?"
                                   " ORDER BY granted", (factory, time.time())).fetchall()  # fmt: skip
        return [{**dict(r), "fields": json.loads(r["fields"])} for r in rows]

    def allow(self, factory: str, purpose: str, recipient: str, fields: list[str], action: str,
              sha: str | None = None) -> bool:  # fmt: skip
        with self.r.lock:
            g = next((g for g in self.active(factory) if g["purpose"] == purpose and g["recipient"] == recipient
                      and set(fields) <= set(g["fields"])), None)  # fmt: skip
            detail = {
                "factory": factory,
                "purpose": purpose,
                "recipient": recipient,
                "fields": sorted(fields),
                "action": action,
            }
            if g is None:
                self.r.store.log("system", "consent_denied", None, **detail)
                return False
            self.db.execute("INSERT INTO mod_consent_uses (grant_ref, factory, at, action, sha256) VALUES (?,?,?,?,?)",
                            (g["ref"], factory, time.time(), action, sha))  # fmt: skip
            self.db.commit()
            self.r.store.log("system", "consent_used", None, ref=g["ref"], sha256=sha, **detail)
        return True

    def uses(self, factory: str) -> list[dict[str, Any]]:
        with self.r.lock:
            return [
                dict(r)
                for r in self.db.execute(
                    "SELECT * FROM mod_consent_uses WHERE factory=? ORDER BY id", (factory,)
                )
            ]

    def revoke(self, factory: str, ref: str) -> bool:
        with self.r.lock:
            cur = self.db.execute("UPDATE mod_consent_grants SET revoked=? WHERE factory=? AND ref=? AND revoked IS NULL",
                                  (time.time(), factory, ref.upper()))  # fmt: skip
            self.db.commit()
            if cur.rowcount:
                self.r.store.log("owner", "consent_revoked", None, ref=ref.upper(), factory=factory)
        return bool(cur.rowcount)

    # ------------------------------------------------------------------ reading papers with a cloud model
    def cloud_reading(self, factory: str, sha: str) -> bool:
        """May this paper go to the cloud model? If nobody was asked yet, ask now (and not again for 30 days)."""
        if self.allow(factory, "cloud_reading", "cloud_llm", ["paper"], "read_paper", sha):
            return True
        self.ask(factory, "cloud_reading", "cloud_llm", ["paper"], days=365, what=say.table("consent")["what_cloud_reading"],
                 cooldown_days=30)  # fmt: skip
        return False

    def read_waiting(self, factory: str) -> None:
        """The papers that were stored unread while the owner had not answered; in the background (a network call)."""
        live = self.r.brain.live
        mids = [m for m, x in live.c.machines.items() if x["factory"] == factory]

        def job() -> None:
            for mid in mids:
                live.alerts.docs.reread(mid, live.c.machines[mid])

        self.last_job = threading.Thread(target=job, name="read-papers", daemon=True)
        self.last_job.start()


class ConsentModule(Module):
    name = "consent"

    def __init__(self, registry: Any) -> None:
        self.r = registry
        self.core = Consent(registry)

    def schema(self) -> str:
        return SCHEMA

    # ------------------------------------------------------------------ "permissions", "revoke K7Q2"
    def intents(self) -> list[Intent]:
        t = say.table("consent")
        lists = {w for words in t["words_list"].values() for w in words.lower().split(", ")}
        ends = {w for words in t["words_revoke"].values() for w in words.lower().split(", ")}

        def is_list(text: str) -> dict[str, Any] | None:
            return {} if text.lower().strip(" .?!।") in lists else None

        def is_revoke(text: str) -> dict[str, Any] | None:
            ref = codes.find(text)
            rest = text.lower().replace((ref or "").lower(), "").strip(" .:") if ref else ""
            return {"ref": ref} if ref and rest in ends else None

        return [
            Intent("consent_list", is_list, self._list),
            Intent("consent_revoke", is_revoke, self._revoke),
        ]

    def _list(self, said: Said) -> str:
        rows = [g for f in said.factories for g in self.core.active(f)]
        if not rows:
            return say.render("consent", "none", said.lang)
        lines = [f"{g['ref']}: {self._purpose(g['purpose'], said.lang)} ({datetime.fromtimestamp(g['expires']):%d-%m-%Y})"
                 for g in rows]  # fmt: skip
        head = say.render("consent", "list_head", said.lang, eg=f"revoke {rows[0]['ref']}")
        sources = [{"expires": datetime.fromtimestamp(g["expires"]).date().isoformat()} for g in rows]
        return self.r.say("consent", "list", said.lang, sources=sources, text="\n".join([head, *lines]))

    def _revoke(self, said: Said) -> str:
        done = any(self.core.revoke(f, said.details["ref"]) for f in said.factories)
        return say.render("consent", "revoked" if done else "not_found", said.lang, ref=said.details["ref"])

    @staticmethod
    def _purpose(purpose: str, lang: str) -> str:
        key = f"purpose_{purpose}"
        return say.render("consent", key, lang) if key in say.table("consent") else purpose.replace("_", " ")

    def answered(self, question: dict[str, Any], option: dict[str, Any]) -> str | None:
        if option["means"] != "approve":
            return None
        self.core.grant(question)
        if question["payload"]["purpose"] == "cloud_reading":
            self.core.read_waiting(question["factory"])
        return None

    # ------------------------------------------------------------------ the owner's screen
    def screens(self) -> list[dict[str, str]]:
        return [{"id": "modules", "view": "?view=modules"}]

    def router(self) -> Any:
        r = APIRouter(prefix="/api/modules/consent", dependencies=[Depends(auth.owner)])

        def factory_ok(factory: str) -> None:
            if factory not in self.r.brain.c.factories:
                raise HTTPException(404, "unknown factory")

        @r.get("/{factory}")
        def grants(factory: str) -> dict[str, Any]:
            factory_ok(factory)
            lang = self.r.lang(factory)
            rows = [{**g, "title": self._purpose(g["purpose"], lang)} for g in self.core.active(factory)]
            return {"factory": factory, "grants": rows, "uses": self.core.uses(factory)[-50:]}

        @r.post("/{factory}/{ref}/revoke")
        def revoke(factory: str, ref: str) -> dict[str, Any]:
            factory_ok(factory)
            if not self.core.revoke(factory, ref):
                raise HTTPException(404, "no such permission")
            return {"revoked": ref.upper()}

        return r
