"""Choosing again, live: a repair the owner approved is under way and its plan breaks.

    the mechanic says no, or never answers   -> who comes instead
    the dealer has run out of the part       -> the same part number from which dealer instead

Code does what is certain: it takes the lost option out, withdraws the open question or cancels the MOCK order, and
lists what is still possible, with a plain reason for each thing that is not. Then somebody chooses:

    one option left     nobody: there is nothing to choose, and the record says so
    Granite is running  it picks one of the listed options and names its reasons from a fixed list. Code checks every
                        reason against the same facts. A pick that is not listed, a pick with no true reason, or no
                        answer within DHADKAN_REPLAN_WAIT_S seconds (20) is not used
    otherwise           the fixed rules: the earliest, then who fixed this machine before, then the nearest

The choice then goes the ordinary way: the booking gate (the owner's yes to the visit still covers a mechanic who
costs no more) and, for a part, a NEW question to the owner, because a yes to one part from one dealer buys nothing
else. Every re-plan is a row (mod_repair_replans) with what broke, the options, who chose, why and how long it took;
plan() words it for the screens. Mechanics and dealers here are DEMO / MOCK data. Nothing here controls a machine.
"""

import json
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from server import provider
from server.maint.tools import OWNER_WORD, cost_range
from server.planner import llm

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_repair_replans (
  id INTEGER PRIMARY KEY, created REAL, case_id TEXT, machine TEXT, what TEXT, happened TEXT, before TEXT, after TEXT,
  options TEXT, ruled_out TEXT, pick TEXT, why TEXT, decided_by TEXT, model TEXT, seconds REAL, note TEXT, owner TEXT,
  question TEXT, status TEXT, label TEXT);
CREATE TABLE IF NOT EXISTS mod_repair_cancelled (order_id INTEGER PRIMARY KEY, at REAL, why TEXT);
"""
BROKEN = ("mechanic_reply", "mechanic_no_show", "part_out_of_stock")
SYSTEM = (
    "You are Dhadkan's maintenance agent for a small factory in India. The plan for a repair just broke and you choose "
    "what to do instead. Pick exactly one entry of `options` by its id, weighing the facts given for each: how soon, "
    "how far, and the rest. In `because`, name the one or two entries of `reasons` that decided it; each must be true "
    "of your pick when compared with the other options. Answer with JSON only."
)


def wait_s() -> float:
    return llm.setting("DHADKAN_REPLAN_WAIT_S", 20)


# ---------------------------------------------------------------------- reasons, and how code checks them
Best = Callable[[dict[str, Any], list[dict[str, Any]]], bool]


def _least(key: str) -> Best:
    return lambda o, all_: o.get(key) is not None and o[key] == min(x[key] for x in all_ if x.get(key) is not None)  # fmt: skip


def _most(key: str) -> Best:
    return lambda o, all_: o.get(key) is not None and o[key] == max(x[key] for x in all_ if x.get(key) is not None)  # fmt: skip


# code -> (what it means to the model, the check, the words on the screen)
REASONS: dict[str, dict[str, tuple[str, Best, str]]] = {
    "mechanic": {
        "soonest": ("can come on an earlier day than the others", _least("day"), "can come soonest ({when})"),
        "fixed_here": ("has fixed this machine before", lambda o, _a: bool(o["fixed_here"]),
                       "has fixed this machine before"),
        "nearest": ("is nearer than the others", _least("km"), "is nearest ({km:g} km)"),
        "best_rated": ("is rated higher than the others", _most("rating"), "is rated highest ({rating:g} of 5)"),
    },
    "part": {
        "soonest": ("has the part on an earlier day than the others", _least("day"), "has it soonest ({when})"),
        "nearest": ("is nearer than the others", _least("km"), "is nearest ({km:g} km)"),
    },
}  # fmt: skip
NOBODY = {"mechanic": "Nobody else can come in the next few days.",
          "part": "No other dealer has it in time for the visit."}  # fmt: skip
JOB_WORDS = {
    "sent": "asked, no answer yet",
    "accepted": "said yes",
    "on_the_way": "on the way",
    "done": "work done",
}
PART_WORDS = {
    "open": "waiting for the owner's yes",
    "answered": "ordered (MOCK)",
    "declined": "the owner said no",
}
RULE_ORDER = {"mechanic": ("soonest", "fixed_here", "nearest"), "part": ("soonest", "nearest")}


def is_true(what: str, code: str, o: dict[str, Any], options: list[dict[str, Any]]) -> bool:
    """The reason holds for this option and tells it apart: what is true of every option is no reason."""
    check = REASONS[what][code][1]
    return check(o, options) and not all(check(x, options) for x in options)


def rules_because(what: str, o: dict[str, Any], options: list[dict[str, Any]]) -> list[str]:
    """Why the fixed rules put this option first: each rule that still told it apart from what was left."""
    out, left = [], options
    for code in RULE_ORDER[what]:
        if len(left) > 1 and is_true(what, code, o, left):
            out.append(code)
            left = [x for x in left if REASONS[what][code][1](x, left)]
    return out


def sentence(what: str, o: dict[str, Any], because: list[str], n: int) -> str:
    if n == 1:
        return (f"{o['short']} is the only one left who can come." if what == "mechanic"
                else f"{o['short']} is the only dealer left that has it in time.")  # fmt: skip
    if not because:
        return f"{o['short']} is first on the list; the others are just as good."
    return f"{o['short']} {' and '.join(REASONS[what][c][2].format(**o) for c in because)}."


def ask_model(client: Any, what: str, options: list[dict[str, Any]], happened: str, machine: str,
              fault: str) -> dict[str, Any]:  # fmt: skip
    """One short question to Granite: {"pick", "because"} when code can use the answer, else {"note": why not}."""
    model, _ = llm.model_for("plan")
    codes = REASONS[what]
    if what == "mechanic":
        facts = [{"id": o["id"], "name": o["short"], "can_come": o["when"], "distance_km": o["km"],
                  "rating_out_of_5": o["rating"], "fixed_this_machine_before": o["fixed_here"]} for o in options]  # fmt: skip
    else:
        facts = [{"id": o["id"], "dealer": o["short"], "part": o["part"], "has_it": o["when"],
                  "distance_km": o["km"]} for o in options]  # fmt: skip
    question = {"what_happened": happened, "machine": machine, "repair": fault,
                "urgency": "past its alarm level; still running", "options": facts,
                "reasons": {k: v[0] for k, v in codes.items()}}  # fmt: skip
    schema = {"type": "object", "additionalProperties": False, "required": ["pick", "because"],
              "properties": {"pick": {"type": "string", "enum": [o["id"] for o in options]},
                             "because": {"type": "array", "minItems": 1, "maxItems": 2,
                                         "items": {"type": "string", "enum": list(codes)}}}}  # fmt: skip
    out: dict[str, Any] = {"model": model}
    try:
        resp = llm.pick(
            client, model, SYSTEM, json.dumps(question, ensure_ascii=False), schema, timeout=wait_s()
        )
    except Exception as e:
        late = isinstance(e, TimeoutError) or "timed out" in str(e)
        why = f"Granite did not answer within {wait_s():g} seconds" if late else "Granite could not be asked"
        return out | {"error": f"{type(e).__name__}: {e}"[:200], "note": f"{why}, so the fixed rules chose."}
    raw = "".join(getattr(x, "text", "") for x in resp.content if getattr(x, "type", None) == "text").strip()
    out |= {"raw": raw[:300], "tokens": llm.tokens(getattr(resp, "usage", None))}
    try:
        said = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
        pick = next(o for o in options if o["id"] == said["pick"])
        named = [str(x) for x in said["because"]][:2]
    except (ValueError, KeyError, TypeError, StopIteration):
        return out | {"note": "Granite's answer was not one of the options, so the fixed rules chose."}
    held = [x for x in dict.fromkeys(named) if x in codes and is_true(what, x, pick, options)]
    if not held:  # a pick with no true reason is not a reasoned pick
        return out | {"note": f"Granite picked {pick['short']}, but its reason was not true, so the fixed rules chose."}  # fmt: skip
    return out | {"pick": pick["id"], "because": held}


# the two choices Demo mode reaches, for `llm-check`: how fast Granite answers them here, and whether code can use it
SAMPLES: list[tuple[str, str, list[dict[str, Any]]]] = [
    ("mechanic", "Ramesh says no", [
        {"id": "T4", "short": "Iqbal", "day": "1", "when": "today", "km": 9.0, "rating": 4.4, "fixed_here": False},
        {"id": "T2", "short": "Salim", "day": "2", "when": "tomorrow", "km": 6.5, "rating": 4.2, "fixed_here": False}]),
    ("part", "Bhosari Bearing House has run out of the part", [
        {"id": "P2", "short": "Chakan Industrial Stores", "part": "Ball bearing 6205-2RS (NBC, pair)", "day": "1",
         "when": "today", "km": 14},
        {"id": "P3", "short": "Talegaon Bearing Point", "part": "Ball bearing 6205-2RS (SKF, pair)", "day": "2",
         "when": "tomorrow", "km": 8}]),
]  # fmt: skip


def check(client: Any, times: int = 3) -> list[str]:
    """One line for each time Granite is asked one of the two sample choices."""
    out = []
    for what, happened, options in SAMPLES:
        for _ in range(times):
            t0 = time.perf_counter()
            got = ask_model(client, what, options, happened, "Loom 4", "bearing wear")
            pick = next((o for o in options if o["id"] == got.get("pick")), None)
            said = sentence(what, pick, got["because"], len(options)) if pick else got["note"]
            out.append(f"{happened}: {time.perf_counter() - t0:.1f} s, {said}")
    return out


def shop(dealer: str) -> str:
    """The dealer's name inside a change; the plan above it and every message carry the "(mock)"."""
    return dealer.removesuffix(" (mock)")


class Replans:
    """The planner's `loop` hook (server/planner/agent.Planner.handle): begin() under the lock, finish() outside it."""

    def __init__(self, repair: Any) -> None:
        self.m, self.b, self.r = repair, repair.b, repair.r
        self._clear = threading.Event()  # set while no re-plan is waiting for the model
        self._clear.set()
        self.b.planner.loop = self
        self.b.agent.part_rows = self.part_rows

    @property
    def db(self) -> Any:
        return self.b.store.db

    # ------------------------------------------------------------------ what the planner asks
    def owns(self, case: dict[str, Any] | None) -> bool:
        return bool(self.m.is_alert_case(case))

    def waited_for(self, ev: Any) -> bool:
        """The plan of a running repair broke: this event does not queue behind a slow model turn."""
        if ev.type not in BROKEN or not ev.case_id:
            return False
        try:
            return self.owns(self.b.store.case(ev.case_id))
        except KeyError:
            return False

    def let_pass(self) -> None:
        """Before any other model call: one local model serves everything, and a re-plan goes first."""
        self._clear.wait(timeout=wait_s() + 5)

    def begin(self, ev: Any, case: dict[str, Any], effects: dict[str, Any]) -> dict[str, Any] | None:
        """What broke, and what is still possible; None when this event does not break a running repair's plan."""
        if not self.owns(case):
            return None
        c = self.b.store.case(case["id"])
        if c["closed"]:
            return None
        if isinstance(effects.get("replanned") or effects.get("rescheduled"), dict):
            job = self._mechanic(ev, c, effects)
        elif ev.type == "part_out_of_stock" and ev.payload.get("dealer"):
            job = self._part(ev, c)
        else:
            return None
        # a model that is off, over its budget or not in charge of this case: the fixed rules choose
        job["ask"] = len(job["options"]) > 1 and self.b.planner._no_llm_reason(c) is None
        self.db.execute(
            "UPDATE mod_repair_replans SET status='dropped' WHERE case_id=? AND status='choosing'", (c["id"],)
        )
        cur = self.db.execute(
            "INSERT INTO mod_repair_replans (created, case_id, machine, what, happened, before, options, ruled_out, status,"
            " label) VALUES (?,?,?,?,?,?,?,?,'choosing',?)",
            (time.time(), c["id"], c["machine"], job["what"], job["happened"], job["before"],
             json.dumps(job["options"], ensure_ascii=False), json.dumps(job["ruled_out"], ensure_ascii=False),
             "DEMO" if c["machine"] in self.b.c.ims else "LIVE"),
        )  # fmt: skip
        self.db.commit()
        job |= {"id": int(cur.lastrowid or 0), "case": c["id"], "machine": c["machine"], "event": ev.idem, "type": ev.type}  # fmt: skip
        if job["ask"]:
            self._clear.clear()
            if job["what"] == "mechanic":
                # nobody is booked by a tick meanwhile; after a restart this runs out
                self._context(c["id"], choosing_until=time.time() + wait_s() + 10)
        self.b.live.version += 1
        return job

    def finish(self, job: dict[str, Any], did: int) -> dict[str, Any]:
        """Choose, carry it out, and write down who chose and why."""
        t0, what, options = time.perf_counter(), job["what"], job["options"]
        got: dict[str, Any] = {}
        if job["ask"]:
            try:
                got = self._ask(job)
            finally:
                self._clear.set()
        seconds = time.perf_counter() - t0
        with self.b.lock:
            c = self.b.store.case(job["case"])
            if c["closed"]:  # Demo mode was started again, or stopped, while the model was choosing
                self.db.execute("UPDATE mod_repair_replans SET status='dropped' WHERE id=?", (job["id"],))
                self.db.commit()
                self.b.store.set_decision(did, status="done", engine="code", outcome="the repair was closed meanwhile")  # fmt: skip
                return {"engine": "code", "reply": "", "calls": [], "steps": []}
            if job["ask"]:
                # the world may have moved while the model thought: only what is still possible counts
                now = (self.mechanic_options if what == "mechanic" else self.part_options)(c)
                options = now["options"]
            pick = next((o for o in options if o["id"] == got.get("pick")), None)
            if got.get("pick") and pick is None:
                got["note"] = "What Granite picked was no longer possible, so the fixed rules chose."
            because = got["because"] if pick is not None else []
            by = "granite" if pick is not None else "none" if not options else "only" if len(options) == 1 else "rules"  # fmt: skip
            if pick is None and options:
                pick, because = options[0], rules_because(what, options[0], options)
            why = sentence(what, pick, because, len(options)) if pick else NOBODY[what]
            took = (self._take_mechanic if what == "mechanic" else self._take_part)(job, pick, why)
            self.db.execute(
                "UPDATE mod_repair_replans SET status=?, after=?, pick=?, why=?, decided_by=?, model=?, seconds=?, note=?,"
                " owner=?, question=?, options=? WHERE id=?",
                ("done" if pick else "none", took["after"], pick and pick["id"], why, by,
                 got.get("model") if by == "granite" else None, round(seconds, 1) if job["ask"] else None,
                 got.get("note"), took["owner"], took.get("question"), json.dumps(options, ensure_ascii=False), job["id"]),
            )  # fmt: skip
            self.db.commit()
            engine = provider.NAME if by == "granite" else "rules"
            how = {"granite": "Granite picked; code checked the reasons against the same facts",
                   "rules": "the fixed rules: earliest, then who fixed it before, then nearest",
                   "only": "only one option left: nothing to choose", "none": "no option left"}[by]  # fmt: skip
            calls = [{"tool": f"choose_{what}", "ok": pick is not None,
                      "input": {"options": [{k: v for k, v in o.items() if k != "source"} for o in options]},
                      "result": {"summary": why, "decided_by": by, "answer": got.get("raw"), "note": got.get("note")}}]  # fmt: skip
            self.b.store.set_decision(
                did, status="done", engine=engine, model=got.get("model"), tool_calls=calls, outcome=why,
                reasoning="; ".join(x for x in (how, got.get("note")) if x),
                input_tokens=got.get("tokens", (0, 0))[0], output_tokens=got.get("tokens", (0, 0))[1],
            )  # fmt: skip
            self.b.store.log("agent", "replan_chosen", c["id"], what=what, pick=pick and pick["id"], by=by,
                             because=because, note=got.get("note"))  # fmt: skip
            self.b.version += 1
            self.b.live.version += 1
        return {"engine": engine, "reply": "", "calls": calls, "outcome": why, "model": got.get("model"),
                "steps": [{"step": "plan", "tool": f"choose_{what}", "machine": job["machine"], "summary": why}]}  # fmt: skip

    # ------------------------------------------------------------------ the model's choice
    def _ask(self, job: dict[str, Any]) -> dict[str, Any]:
        """Granite's pick, or {"note": why it is not used}. Never raises: a repair does not wait for a model."""
        got = ask_model(self.b.planner.client, job["what"], job["options"], job["happened"],
                        self.name(job["machine"]), job["fault"])  # fmt: skip
        if got.get("error"):
            self.b.store.log("planner", "llm_error", job["case"], error=f"re-plan: {got['error']}")
        return got

    # ------------------------------------------------------------------ who comes instead
    def name(self, mid: str) -> str:
        return str(self.b.c.machines[mid]["name"])

    def when(self, day: str | None) -> str:
        return str(self.m._when(day, "en")) if day else ""

    def person(self, tid: str) -> str:
        return str(self.b.agent.t.technicians.get(tid)["name"]).split(" (")[0]

    def _context(self, cid: str, **fields: Any) -> None:
        cur = self.b.store.case(cid)
        self.b.store.update_case(cid, cur["version"], context=cur["context"] | fields)

    def mechanic_options(self, c: dict[str, Any]) -> dict[str, Any]:
        got = self.b.agent.technician_options(c)
        for o in got["options"]:
            o |= {"short": o["name"].split(" (")[0], "when": self.when(o["day"])}
            rated = "" if o["rating"] is None else f", rated {o['rating']:g} of 5"
            o["facts"] = f"{o['when']}, {o['km']:g} km{rated}"
        out = [{"name": x["name"].split(" (")[0], "why": x["why"]} for x in got["ruled_out"]]
        return {"options": got["options"], "ruled_out": out}

    def _mechanic(self, ev: Any, c: dict[str, Any], effects: dict[str, Any]) -> dict[str, Any]:
        e = effects.get("replanned") or effects["rescheduled"]
        tid = e.get("excluded") or e.get("technician")
        who = self.person(tid)
        day = ev.payload.get("day")
        said = {"declined the visit": "says no", "did not answer the job in time": "did not answer",
                "did not come on the booked day": "did not come"}.get(e.get("why", ""), "cannot come that day")  # fmt: skip
        return {"what": "mechanic", "happened": f"{who} {said}", "fault": self._fault(c),
                "before": ", ".join(x for x in (who, self.when(day)) if x), **self.mechanic_options(c)}  # fmt: skip

    def _take_mechanic(self, job: dict[str, Any], pick: dict[str, Any] | None, why: str) -> dict[str, Any]:
        cid = job["case"]
        self._context(cid, choosing_until=0, pick=pick and {"id": pick["id"], "day": pick["day"], "why": why})
        self.b.agent.run_case(cid)  # books through the gate, or tells the owner that nobody is left
        if pick is None:
            return {"after": "nobody yet", "owner": "The owner is told, and asked if they know someone."}
        a = self.b.store.approval(f"{cid}:booking") or {}
        covered = a.get("status") == "approved"
        return {"after": f"{pick['short']}, {pick['when']}",
                "owner": "The owner's yes still holds: the visit costs no more." if covered
                else "This visit costs more, so the owner is asked again."}  # fmt: skip

    # ------------------------------------------------------------------ which part instead
    def _fault(self, c: dict[str, Any]) -> str:
        return str(c["context"].get("fault") or "inspection").replace("_", " ")

    def equivalents(self, c: dict[str, Any], fault: str) -> list[dict[str, Any]]:
        """Every MOCK dealer row for the part this repair needs: the same part number, any make."""
        from .repair import pick_part

        m = self.b.store.machine(c["machine"])
        data = self.b.agent.t.parts.data
        first = pick_part(self.b.agent.t.parts, OWNER_WORD.get(fault, fault), m["mtype"], cost_range(fault, m["hp"])["part"])  # fmt: skip
        if first is None:
            return []
        numbers = set(re.findall(r"\d{3,}", first["part"]))
        km = {r["dealer"]: r["km"] for r in data.get("alternatives", []) if "km" in r}
        rows = [first, *(r for r in [*data["parts"], *data.get("alternatives", [])]
                         if r["fault"] == first["fault"] and (r["part"], r["dealer"]) != (first["part"], first["dealer"])
                         and (numbers & set(re.findall(r"\d{3,}", r["part"])) or r.get("equivalent_to") == first["part"]))]  # fmt: skip
        return [{k: v for k, v in r.items() if k != "price_inr"} | {"km": r.get("km", km.get(r["dealer"])),
                                                                   "source": "MOCK dealer stock (demo)"} for r in rows]  # fmt: skip

    def part_rows(self, c: dict[str, Any], fault: str) -> list[dict[str, Any]] | None:
        """The parts step of a repair the owner approved looks at the part the owner is asked about."""
        return self.equivalents(c, fault) or None if self.owns(c) else None

    def part_options(self, c: dict[str, Any]) -> dict[str, Any]:
        ctx = c["context"]
        gone = {(g["part"], g["dealer"]) for g in ctx.get("parts_gone", [])}
        visit = ctx.get("visit_day")
        today = datetime.fromtimestamp(self.b.clock()).date()
        options, out = [], []
        for i, r in enumerate(self.equivalents(c, ctx["fault"])):
            day = (today + timedelta(days=int(r.get("lead_days") or 0))).isoformat()
            o = {
                **r,
                "id": f"P{i + 1}",
                "name": r["dealer"],
                "short": shop(r["dealer"]),
                "day": day,
                "when": self.when(day),
            }
            far = "" if r["km"] is None else f", {r['km']:g} km"
            o["facts"] = f"{o['when']}{far}"
            if (r["part"], r["dealer"]) in gone:
                out.append({"name": shop(r["dealer"]), "why": "has run out"})
            elif visit and day > visit:
                out.append({"name": shop(r["dealer"]), "why": f"has it only {o['when']}, after the visit"})
            else:
                options.append(o)
        options.sort(key=lambda o: (o["day"], o["km"] is None, o["km"]))
        return {"options": options, "ruled_out": out}

    def question(self, cid: str) -> dict[str, Any] | None:
        """The newest parts question of this case, whatever became of it."""
        r = self.db.execute("SELECT * FROM mod_questions WHERE module='repair' AND key=? ORDER BY rowid DESC LIMIT 1",
                            (f"part:{cid}",)).fetchone()  # fmt: skip
        return self.r.replies._row(r) if r else None

    def order(self, cid: str) -> dict[str, Any] | None:
        """The newest MOCK order of this case that still stands."""
        r = self.db.execute("SELECT * FROM mod_repair_orders WHERE case_id=? AND id NOT IN "
                            "(SELECT order_id FROM mod_repair_cancelled) ORDER BY id DESC LIMIT 1", (cid,)).fetchone()  # fmt: skip
        return dict(r) if r else None

    def choosing(self, cid: str) -> bool:
        r = self.db.execute("SELECT created FROM mod_repair_replans WHERE case_id=? AND status='choosing'", (cid,)).fetchone()  # fmt: skip
        return bool(r) and time.time() - r["created"] < wait_s() + 10

    def no_part_to_lose(self, c: dict[str, Any] | None) -> str | None:
        """Why "the part is out of stock" cannot happen now, in plain words; None when it can."""
        if c is None or not self.owns(c):
            return "no repair is under way yet: press it after the owner says 1"
        if "repair" in c["context"]:
            return "the repair is already done"
        if self.choosing(c["id"]):
            return "the agent is still choosing: press it again in a moment"
        q = self.question(c["id"])
        if q is None:
            return "no part has been asked about yet"
        if q["status"] not in ("open", "answered"):
            return ("the owner did not want a part, so there is none to run out of" if q["status"] == "declined"
                    else "no dealer is left for this part")  # fmt: skip
        return None

    def _part(self, ev: Any, c: dict[str, Any]) -> dict[str, Any]:
        part, dealer, cid = ev.payload["part"], ev.payload["dealer"], c["id"]
        order = self.order(cid)
        why = f"{dealer} has run out of {part}"
        self.r.replies.withdraw("repair", f"part:{cid}", why)
        if order is not None:
            self.db.execute(
                "INSERT OR IGNORE INTO mod_repair_cancelled VALUES (?,?,?)", (order["id"], time.time(), why)
            )
            self.db.commit()
            self.b.store.log(
                "module:repair", "order_cancelled", cid, order=order["id"], why=why, label="MOCK"
            )
        gone = [*c["context"].get("parts_gone", []), {"part": part, "dealer": dealer}]
        self._context(cid, parts_gone=gone, part_day=None)
        did = "the MOCK order is cancelled" if order else "the question to the owner is taken back"
        self.b.planner.record(ev.idem, ev.type, machine=c["machine"], case_id=cid, engine="code",
                              tools=[{"tool": "replan_part", "input": {"event": ev.type}, "ok": True,
                                      "result": {"summary": f"{why}: {did} -> looking for it elsewhere"}}],
                              outcome=f"{why}: {did} -> looking for it elsewhere",
                              reasoning="applied by code first; the owner's yes was for that part from that dealer only")  # fmt: skip
        return {"what": "part", "happened": f"{shop(dealer)} has run out of the part", "fault": self._fault(c), "before": shop(dealer),
                "had_order": order is not None, "gone": {"part": part, "dealer": dealer},
                **self.part_options(self.b.store.case(cid))}  # fmt: skip

    def _take_part(self, job: dict[str, Any], pick: dict[str, Any] | None, why: str) -> dict[str, Any]:
        c = self.b.store.case(job["case"])
        if pick is None:
            self.b.agent._owner(c, f"part_none:{len(c['context'].get('parts_gone', []))}",
                                f"No dealer has the part for {self.name(c['machine'])} in time for the visit. "
                                "The mechanic still comes; please ask them about the part.")  # fmt: skip
            return {"after": "no part ordered", "owner": "The owner is told. The mechanic still comes."}
        q = self.m.ask_part(c, pick, gone=job["gone"], cancelled=job["had_order"])
        covered = "The earlier yes was only for the first dealer, so" if job["had_order"] else "The first question is taken back;"  # fmt: skip
        return {"after": f"{pick['short']}, {pick['when']}", "owner": f"{covered} the owner is asked again.",
                "question": q.get("id")}  # fmt: skip

    # ------------------------------------------------------------------ what the screens read
    def decides(self) -> dict[str, str]:
        """Who chooses on this computer, said as it is."""
        if self.b.planner.llm_on:
            return {"by": "granite", "text": "IBM Granite, running on this computer, chooses when more than one option is left. "
                    f"If it takes over {wait_s():g} seconds, fixed rules choose."}  # fmt: skip
        return {"by": "rules", "text": "Fixed rules choose here: no AI model runs on this computer."}

    def plan(self, mid: str) -> dict[str, Any]:
        """The running (or last) repair of this machine in plain English: who comes, which part, and every time
        the plan changed. No phone numbers and no reply codes: visitors read it too."""
        out: dict[str, Any] = {
            "machine": mid,
            "decides": self.decides(),
            "case": None,
            "now": [],
            "changes": [],
        }
        if mid not in self.b.c.machines:
            return out
        # in Demo mode, this run's only: the last run's plan is not what the screen is showing now
        earlier = self.b.live.earlier.get(mid, {}).get("cases", ())
        mine = [c for c in self.b.store.cases(mid) if self.owns(c) and c["id"] not in earlier]
        if not mine:
            return out
        c = mine[-1]
        ctx, cid = c["context"], c["id"]
        rows = [dict(r) for r in self.db.execute("SELECT * FROM mod_repair_replans WHERE case_id=? AND status!='dropped' "
                                                 "ORDER BY id DESC", (cid,))]  # fmt: skip
        busy = {r["what"] for r in rows if r["status"] == "choosing"}
        job = next(
            (j for j in reversed(self.b.desk.jobs(cid)) if j["technician"] == ctx.get("technician")), None
        )
        who, state = "nobody yet", "looking for a mechanic"
        if ctx.get("technician") and "mechanic" not in busy:
            who = f"{self.person(ctx['technician'])}, {self.when(ctx.get('visit_day'))}"
            state = JOB_WORDS.get((job or {}).get("status", ""), "being booked")
        now = [{"what": "Mechanic", "is": who, "state": state}]
        q = self.question(cid)
        if q is not None:
            is_, state = q["payload"]["part"], PART_WORDS.get(q["status"])
            if q["status"] == "answered" and self.order(cid) is None:
                state = "the order did not go through"
            if "part" in busy or state is None:
                is_, state = "none yet", "looking for another dealer" if "part" in busy else "no dealer has it in time"  # fmt: skip
            else:
                state = f"{q['payload']['dealer']}: {state}"
            now.append({"what": "Part", "is": is_, "state": state})
        done = (ctx.get("verification") or {}).get("outcome")
        return out | {
            "case": cid, "label": "DEMO" if mid in self.b.c.ims else "LIVE", "closed": bool(c["closed"]),
            "result": {"fixed": "Repaired: back to its own normal.", "partly": "Better, but not back to normal.",
                       "failed": "The repair did not work."}.get(done or ""),
            "now": now, "changes": [self._change(r, len(rows) - i) for i, r in enumerate(rows)],
        }  # fmt: skip

    def _change(self, r: dict[str, Any], n: int) -> dict[str, Any]:
        options = json.loads(r["options"])
        choosing = r["status"] == "choosing"
        by = {"granite": f"Granite, in {r['seconds']:g} seconds" if r["seconds"] is not None else "Granite",
              "rules": "the fixed rules", "only": "nobody, only one option is left", "none": "nobody, no option is left"}  # fmt: skip
        owner = r["owner"]
        if r["question"]:
            q = self.r.replies.get(r["question"])
            owner = {"answered": "The owner said yes to this one too.",
                     "declined": "The owner said no to this one."}.get(q["status"], owner)  # fmt: skip
        return {"n": n, "what": r["what"], "happened": r["happened"], "before": r["before"], "after": r["after"],
                "choosing": choosing, "why": r["why"], "by": None if choosing else by.get(r["decided_by"] or "", ""),
                "note": r["note"], "owner": owner,
                "options": [{"name": o["short"], "facts": o["facts"], "picked": o["id"] == r["pick"]} for o in options],
                "ruled_out": json.loads(r["ruled_out"])}  # fmt: skip

    def visit(self, mid: str) -> dict[str, str | None] | None:
        """Who comes to this machine and when, for the top of the screen; None when no repair is open."""
        c = self.b.store.open_case(mid)
        if c is None or not self.owns(c):
            return None
        tid = c["context"].get("technician")
        if not tid:
            return {"who": None, "when": None}
        return {"who": self.person(tid), "when": self.when(c["context"].get("visit_day"))}

    def owner_asks(self, mid: str) -> dict[str, Any]:
        """What the owner of Demo mode's machine is asked now, and the answers, for a rehearsal on screen (an
        owner-only route: it holds the reply code)."""
        none: dict[str, Any] = {"text": "", "answers": []}
        c = self.b.store.open_case(mid)
        if not self.owns(c):
            a = next((a for a in self.b.live.alerts.notifier.recent(50) if a["machine"] == mid
                      and a["kind"] == "alert" and a["to_phone"] and not a.get("reply")), None)  # fmt: skip
            if a is None:
                return none
            return {"text": a["body"], "answers": [{"say": "1", "label": "1 · send a mechanic"},
                                                   {"say": "2", "label": "2 · later"}]}  # fmt: skip
        q = self.question(c["id"]) if c else None
        if q is None or q["status"] != "open":
            return none
        return {"text": q["text"], "answers": [{"say": f"1 {q['ref']}", "label": "1 · order the part"},
                                               {"say": f"2 {q['ref']}", "label": "2 · no part"}]}  # fmt: skip
