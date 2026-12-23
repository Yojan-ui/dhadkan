"""Answers about a machine right now. Code works out every figure; no language model is involved.

World is one snapshot of the shed (Live.state(), which never waits for a reading being scored) plus the pure
functions the rest of the app uses for the same figures: diagnosis.card, plant.cascade, coverage.check. So the
chat and the machine panel cannot disagree. Every answer carries the facts it was built from; checks.py compares
the figures in the reply with them.

Nothing here decides whether a machine is faulty: status, fault name and forecast come from the sensor checks.
Nothing here writes, sends or books. A viewer of the public site gets no phone number, policy number or contact.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from server import coverage, diagnosis, forecast, plant
from server.config import ROOT

from . import langs
from .langs import Missing
from .words import Parsed

SAY = Path(__file__).with_name("say.yaml")
LANGS = langs.ALL
FLAGGED = ("alarm", "early_match")
HANDCHECK = {"bearing_wear": "bearing_check", "belt_slip": "belt_tension", "cavitation": "pump_check", "imbalance": "fan_check",
             "misalignment": "align_check", "looseness": "loose_signs", "motor_winding": "motor_check"}  # fmt: skip
WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
PARTY = {"loom": "loom", "pump": "pump", "blower": "fan", "mill": "mill"}


@cache
def _say() -> dict[str, dict[str, str]]:
    return langs.read_yaml(SAY)


@cache
def sentences(lang: str) -> dict[str, str]:
    """key -> what this language says. The key is missing where the language has no such sentence yet."""
    if lang in langs.BASE:
        return {k: v[lang] for k, v in _say().items() if lang in v}
    own = {k: str(v) for k, v in (langs.file(lang).get("say") or {}).items()}
    own |= {f"day.{i}": d for i, d in enumerate(own.get("days", "").split())}
    same = {"sure_fault_cls": "sure_fault", "sure_fault_owner": "sure_fault"}
    return own | {k: own[v] for k, v in same.items() if v in own}


def say(key: str, lang: str, /, **kw: Any) -> str:
    """One sentence with its figures. Raises Missing rather than slip in a sentence of another language."""
    got = sentences(lang)
    if key not in got:
        raise Missing(key, lang)
    return got[key].format(**kw)


def rs(lo: float, hi: float | None = None) -> str:
    """₹ with Indian grouping: ₹1,46,000 or ₹315-680."""
    from server.owner_agent import inr

    a = inr(lo, words=False)
    return a if hi is None or round(hi) == round(lo) else f"{a}-{inr(hi, words=False)[1:]}"


def span(v: list[float]) -> str:
    return f"{v[0]:g}" if v[0] == v[1] else f"{v[0]:g}-{v[1]:g}"


def times(v: float | None) -> str:
    """A score as people read it on the screen: 17.6, 0.42."""
    v = v or 0.0
    return f"{v:.0f}" if v >= 100 else f"{v:.1f}" if v >= 1 else f"{v:.2f}"


@dataclass
class Out:
    """An answer before the checks: sentences, and the facts they rest on as (label, text)."""

    text: list[str]
    facts: list[tuple[str, str]] = field(default_factory=list)
    machine: str | None = None
    tab: str | None = None  # the panel tab that shows more
    cards: list[str] = field(default_factory=list)  # note sections used, for the source line
    approve: bool = False  # the answer points at the owner's own yes on the card


class World:
    def __init__(self, live: Any, role: str = "viewer", factory: str | None = None) -> None:
        st = live.state()
        self.live, self.role, self.state = live, role, st
        inside = [
            m for m in st["machines"] if factory in (None, m["factory"])
        ]  # an owner on WhatsApp: only their own
        self.machines: dict[str, dict[str, Any]] = {m["id"]: m for m in inside}
        self.factories: dict[str, dict[str, Any]] = {
            k: f for k, f in live.c.factories.items() if factory in (None, k)
        }
        self.classified = dict(getattr(getattr(live, "alerts", None), "classified", {}) or {})
        self.now = datetime.fromisoformat(st["clock"]) if st.get("clock") else datetime.now()
        names = [m["name"] for m in self.machines.values()]
        self._unique = {n for n in names if names.count(n) == 1}

    # ------------------------------------------------------------------ names
    def factory(self, fid: str, lang: str) -> str:
        f = self.factories[fid]
        return (
            f.get("name_local") if lang in langs.DEVANAGARI and f.get("name_local") else f["name"]
        ).split()[0]

    def name(self, mid: str, lang: str, full: bool = False) -> str:
        m = self.machines[mid]
        n = m["name_local"] if lang in langs.DEVANAGARI and m.get("name_local") else m["name"]
        return n if m["name"] in self._unique and not full else f"{n} ({self.factory(m['factory'], lang)})"

    def names(self, mids: list[str], lang: str, full: bool = False) -> str:
        return ", ".join(self.name(x, lang, full) for x in mids)

    def factory_in(self, text: str) -> str | None:
        """The factory a question names: "Gupta", "Chakan", "shed B"."""
        low = f" {text.lower()} "
        for fid, f in self.factories.items():
            words = {f["name"].split()[0], f.get("area", "").split()[0] if f.get("area") else "", (f.get("name_local") or "x").split()[0], f.get("area_local") or ""}  # fmt: skip
            if any(w and w.lower() in low for w in words) or any(
                f" {k} {fid.lower()} " in low for k in ("factory", "shed", "फैक्ट्री", "फ़ैक्ट्री", "शेड")
            ):
                return fid
        return None

    def find(self, p: Parsed) -> tuple[list[str], str | None]:
        """(machines the question may mean, the name asked for if no such machine exists)."""
        ids = [x for x in p.mids if x in self.machines]
        if ids or p.mids:
            return ids, None if ids else p.mids[0]
        fac = p.factory or self.factory_in(p.text)
        out: list[str] = []
        missing = None
        for kind, num, said in p.kinds:
            want = PARTY[kind]
            got = [mid for mid, m in self.machines.items()
                   if (want in (m.get("shape"), m["type"]) or kind in m["name"].lower() or (kind == "mill" and "mill" in m["name"].lower()))
                   and not (kind == "blower" and "blower" not in m["name"].lower())
                   and (num is None or m["name"].split()[-1] == str(num))]  # fmt: skip
            inside = [mid for mid in got if fac is None or self.machines[mid]["factory"] == fac]
            if num is not None and not got:
                missing = said
            out += [mid for mid in (inside or got) if mid not in out]
        return out, None if out else missing

    # ------------------------------------------------------------------ figures
    def fault(self, mid: str) -> str | None:
        return diagnosis.fault_for(self.machines[mid].get("known_fault"), self.classified.get(mid))

    def card(self, mid: str) -> dict[str, Any] | None:
        m, spec = self.machines[mid], self.live.c.machines[mid]
        est = m.get("forecast") or {}
        # the page's copy of an estimate leaves out the samples the chance of a breakdown is counted from
        if est.get("status") == "estimate":
            est = forecast.from_history(self.live.c.history(mid), self.state["tick_hours"], m["source"])
        level, n = est.get("level"), 0
        for h in reversed(m.get("history") or []):
            if level is None or h["risk"] < level:
                break
            n += 1
        row = {"id": mid, "type": m["type"], "status": m["status"], "known_fault": m.get("known_fault"), "forecast": est,
               "days_at_fault": n * self.state["tick_hours"] / 24}  # fmt: skip
        return diagnosis.card(row, m["factory"], self.fault(mid), spec.get("motor_hp", 2), self.live.c.cfg["service_hours"][m["type"]])  # fmt: skip

    def cover(self, mid: str, card: dict[str, Any] | None) -> dict[str, Any]:
        fault = (card or {}).get("fault")
        fix = card["fix"]["total_inr"] if card and fault else None
        return coverage.check(self.live.alerts.docs, mid, self.live.c.machines[mid], fault, fix)

    def ask_open(self, mid: str) -> dict[str, Any] | None:
        """The latest visit question to the owner about this machine."""
        ms = [x for x in self.state.get("messages") or [] if x.get("machine") == mid]
        return ms[-1] if ms else None

    def leg(self, mid: str) -> dict[str, Any] | None:
        r = self.state.get("route") or {}
        return next((x for x in r.get("legs") or [] if x["machine"] == mid), None)

    def flagged(self) -> list[str]:
        ms = [m for m in self.machines.values() if m["status"] in FLAGGED]
        return [m["id"] for m in sorted(ms, key=lambda m: (-(m.get("rupees_at_risk") or 0), -(m.get("risk3") or 0)))]  # fmt: skip

    def watched(self) -> list[str]:
        return [m["id"] for m in self.machines.values() if m["status"] == "watch"]

    def reading_fact(self, mid: str) -> tuple[str, str]:
        m = self.machines[mid]
        last = (m.get("latest") or {}).get("ts") or (m.get("operating") or {}).get("last_ts")
        t = f"status {m['status']}"
        if m.get("risk3") is not None:
            t += f", sound {times(m['risk3'])} times its alarm level (alarm at 1.0)"
        if m.get("days_rising"):
            t += f", rising for {m['days_rising']} days"
        if m["status"] == "learning" and m.get("learning"):
            t += f", learning day {m['learning'].get('day')} of {m['learning'].get('of')}"
        return (f"{self.name(mid, 'en')}: live readings", t + (f", last reading {last.replace('T', ' ')}" if last else ", no reading yet; a phone check takes 10 seconds"))  # fmt: skip


# ---------------------------------------------------------------------- shared pieces
def _date(iso: str | None, lang: str) -> str:
    if not iso:
        return "?"
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d:%b %Y}" if lang in ("en", "hi_latn", "kha", "lus") else d.strftime("%d-%m-%Y")


def _head(w: World, mid: str, lang: str) -> tuple[list[str], bool]:
    """How the machine is, and whether there is anything measured to talk about."""
    m, n = w.machines[mid], w.name(mid, lang)
    st, op = m["status"], m.get("operating") or {}
    pre = []
    if op.get("run") not in (None, "running"):
        pre = [say("stopped", lang, m=n)]
    elif op.get("sensor") in ("muted", "off", "lost", "stale"):
        pre = [say("muted", lang, m=n)]
    if st == "learning":
        lr = m.get("learning") or {}
        return [say("learning", lang, m=n, d=lr.get("day", "?"), of=lr.get("of", "?"))], False
    if st == "no_data" or m.get("risk3") is None:
        return [say("no_data", lang, m=n)], False
    key = "alert_now" if st in FLAGGED else "watch_now" if st == "watch" else "ok_now"
    out = [*pre, say(key, lang, m=n, x=times(m["risk3"]))]
    if st in (*FLAGGED, "watch") and (m.get("days_rising") or 0) > 1:
        out.append(say("rising", lang, n=m["days_rising"]))
    return out, True


def _cause(w: World, mid: str, lang: str, c: dict[str, Any] | None) -> list[str]:
    if not c:
        return []
    if not c.get("fault"):
        return [say("cause_unnamed", lang)]
    return [say("cause_named", lang, fault=c["name"][lang], what=c["what"][lang])]


def _card_facts(w: World, mid: str, c: dict[str, Any]) -> tuple[str, str]:
    """The machine's repair card as one line of evidence."""
    if not c.get("fault"):
        return (
            f"{w.name(mid, 'en')}: repair card",
            f"severity {c['severity']['label']['en']}, fault not named yet",
        )
    f, mo = c["fix"], c["money"]
    t = (f"severity {c['severity']['label']['en']}; {c['name']['en']}; {f['part']['en']}"
         + (f", {rs(*f['price_inr'])} {f['price_unit']}" if f["price_inr"] else ", no published price")
         + f"; part and labour {rs(*f['total_inr'])}; {span(f['labour_hours'])} h; {f['technician']['en']}; typical prices from the price list"
         f"; with planned downtime {rs(*mo['fix_now_inr'])}; if it breaks first {rs(mo['breakdown_inr'])}"
         f"; if ignored: {c['if_ignored']['what']['en']}; repairable: {'yes' if c['repairable']['answer'] else 'no'}")  # fmt: skip
    return (f"{w.name(mid, 'en')}: repair card", t)


def _need_fault(w: World, mid: str, lang: str, topic: str) -> tuple[Out | None, dict[str, Any] | None]:
    """The card, or the honest answer when there is no named fault to talk about."""
    c = w.card(mid)
    if c and c.get("fault"):
        return None, c
    head, measured = _head(w, mid, lang)
    about = say("topic." + topic, lang) if lang in langs.BASE else ""  # the other languages say "this"
    text = [say("no_fault_topic", lang, m=w.name(mid, lang), topic=about), head[0] if not measured else head[-1] if len(head) == 1 else head[0]]  # fmt: skip
    return Out(text, [w.reading_fact(mid)] + ([_card_facts(w, mid, c)] if c else []), mid, "now"), None


# ---------------------------------------------------------------------- one machine
def status(w: World, mid: str, lang: str, p: Parsed) -> Out:
    head, measured = _head(w, mid, lang)
    c = w.card(mid) if measured else None
    flagged = w.machines[mid]["status"] in FLAGGED
    return Out(head + (_cause(w, mid, lang, c) if flagged else []), [w.reading_fact(mid)] + ([_card_facts(w, mid, c)] if c else []), mid, "now")  # fmt: skip


def why(w: World, mid: str, lang: str, p: Parsed) -> Out:
    m = w.machines[mid]
    if m["status"] in FLAGGED:
        return status(w, mid, lang, p)
    out = status(w, mid, lang, p)  # "why is it red?" about a machine that is not: say so, then how it is
    if {"alert", "why"} <= p.concepts and m["status"] != "no_data":
        out.text.insert(0, say("not_red", lang, m=w.name(mid, lang)))
    return out


def noise(w: World, mid: str, lang: str, p: Parsed) -> Out:
    """The owner hears something. The last reading first; if it is normal, a new reading and what sounds point to."""
    if w.machines[mid]["status"] in FLAGGED:
        return status(w, mid, lang, p)
    from . import notes

    text, cites = notes.card_text("sound_guide", lang)
    head, _ = _head(w, mid, lang)
    return Out([head[-1], say("noise_new", lang), text], [w.reading_fact(mid)], mid, "now", cards=cites)


def _left(w: World, mid: str, lang: str) -> list[str]:
    est = w.machines[mid].get("forecast") or {}
    if est.get("status") == "at_fault_level":
        return [say("left_at_level", lang)]
    if est.get("status") == "estimate" and est.get("low") is not None and est.get("high") is not None:
        return [say("left_range", lang, m=w.name(mid, lang), lo=f"{est['low']:g}", hi=f"{est['high']:g}")]
    return [say("left_none", lang)]


def _forecast_fact(w: World, mid: str) -> tuple[str, str]:
    est = w.machines[mid].get("forecast") or {}
    s = est.get("status")
    t = {"at_fault_level": "the last readings are at or above the fault level: 0 days of margin",
         "estimate": f"range {est.get('low')} to {est.get('high')} days to the fault level",
         None: "no estimate"}.get(s, "no estimate: the trend is not clear enough")  # fmt: skip
    return (f"{w.name(mid, 'en')}: trend estimate (a range, never a date)", t)


def time_left(w: World, mid: str, lang: str, p: Parsed) -> Out:
    head, measured = _head(w, mid, lang)
    if not measured:
        return Out(head, [w.reading_fact(mid)], mid, "now")
    m = w.machines[mid]
    if m["status"] in FLAGGED:
        est = (m.get("forecast") or {}).get("status")
        text = _left(w, mid, lang) + head[:1] + ([say("your_call", lang)] if est == "at_fault_level" else [])
    else:
        text = head[:1] + _left(w, mid, lang)
    return Out(text, [w.reading_fact(mid), _forecast_fact(w, mid)], mid, "history")


def _when(w: World, p: Parsed, lang: str) -> tuple[int, str]:
    kind, n = p.day or ("days", 1)
    if kind == "weekday":
        return ((n - w.now.weekday()) % 7 or 7), say(f"day.{n}", lang)
    return n, say("day.tomorrow", lang) if n == 1 else say("day.days", lang, n=n)


def run_until(w: World, mid: str, lang: str, p: Parsed) -> Out:
    head, measured = _head(w, mid, lang)
    if not measured:
        return Out(head, [w.reading_fact(mid)], mid, "now")
    m, name = w.machines[mid], w.name(mid, lang)
    est, flagged = m.get("forecast") or {}, m["status"] in FLAGGED
    facts = [w.reading_fact(mid), _forecast_fact(w, mid)]
    if p.day is None:
        text = [say("until_alert", lang, m=name), *_left(w, mid, lang), say("your_call", lang)] if flagged else [say("until_ok", lang, m=name), *head[:1]]  # fmt: skip
        return Out(text, facts, mid, "history")
    n, day = _when(w, p, lang)
    facts.append(("Today, on the machine's clock", f"{w.now:%A %d %b %Y}; {(w.now + timedelta(days=n)):%A} is {n} days away"))  # fmt: skip
    if est.get("status") == "at_fault_level":
        text = [say("until_no", lang, m=name, day=day), *_left(w, mid, lang), say("your_call", lang)]
    elif est.get("status") == "estimate" and est.get("low") is not None:
        lo, hi = est["low"], est.get("high") or est["low"]
        if n > hi:
            text = [say("until_no", lang, m=name, day=day), *_left(w, mid, lang)]
        elif n >= lo:
            text = [say("until_risky", lang, day=day, n=n), *_left(w, mid, lang)]
        elif flagged:
            text = [say("until_alert", lang, m=name), *_left(w, mid, lang)]
        else:
            text = [say("until_before", lang, day=day, n=n), *_left(w, mid, lang)]
        text.append(say("your_call", lang))
    elif flagged:
        text = [say("until_alert", lang, m=name), *_left(w, mid, lang), say("your_call", lang)]
    else:
        text = [say("until_ok", lang, m=name), *head[:1]]
    return Out(text, facts, mid, "history")


def cost_fix(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "cost")
    if no or not c:
        return no  # type: ignore[return-value]
    f = c["fix"]
    text = [say("cost_fix", lang, m=w.name(mid, lang), price=rs(*f["total_inr"]), part=f["part"][lang], hours=span(f["labour_hours"])),
            say("cost_total", lang, total=rs(*c["money"]["fix_now_inr"]))]  # fmt: skip
    cov = w.cover(mid, c)
    facts = [_card_facts(w, mid, c)]
    if cov["verdict"] == "claimable":
        text.append(say("cost_free", lang))
        facts.append(_cover_fact(w, mid, cov))
    return Out(text, facts, mid, "repair")


def cost_wait(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "wait")
    if no or not c:
        return no  # type: ignore[return-value]
    mo = c["money"]
    ign = say("ignored", lang, what=c["if_ignored"]["what"][lang])
    text = [say("cost_wait", lang, m=w.name(mid, lang), broken=rs(mo["breakdown_inr"]), total=rs(*mo["fix_now_inr"]), ignored=ign),
            *_left(w, mid, lang), say("assumed", lang)]  # fmt: skip
    return Out(text, [_card_facts(w, mid, c), _forecast_fact(w, mid), ("data/sim/costs.json", mo["basis"])], mid, "repair")  # fmt: skip


def part(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "part")
    if no or not c:
        return no  # type: ignore[return-value]
    f = c["fix"]
    price = rs(*f["price_inr"]) if f["price_inr"] else "?"
    text = [say("part", lang, m=w.name(mid, lang), part=f["part"][lang], price=price, unit=f["price_unit"])]
    if any(ch.isdigit() for ch in f["part"]["en"]):
        text.append(say("part_confirm", lang))
    return Out(text, [_card_facts(w, mid, c)], mid, "repair")


def duration(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "duration")
    if no or not c:
        return no  # type: ignore[return-value]
    return Out([say("duration", lang, m=w.name(mid, lang), hours=span(c["fix"]["labour_hours"]))], [_card_facts(w, mid, c)], mid, "repair")  # fmt: skip


def who(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "who")
    if no or not c:
        return no  # type: ignore[return-value]
    v = _visit(w, mid, lang)
    return Out([say("who", lang, m=w.name(mid, lang), tech=c["fix"]["technician"][lang]), *v.text], [_card_facts(w, mid, c), *v.facts], mid, "repair", approve=v.approve)  # fmt: skip


def _visit(w: World, mid: str, lang: str) -> Out:
    m, name, ask, leg = w.machines[mid], w.name(mid, lang), w.ask_open(mid), w.leg(mid)
    mt = m.get("maintenance") or {}
    fact = [f"job booked: {'yes' if mt.get('job_booked') else 'no'}"]
    if mt.get("job_booked"):
        fact.append(f"job status {mt.get('job_status')}")
        return Out([say("visit_booked", lang, m=name)], [(f"{w.name(mid, 'en')}: visits", ", ".join(fact))], mid)  # fmt: skip
    if ask and ask.get("approved") is None:
        day = ask.get("visit_day") or ""
        shown = say(f"day.{WEEK.index(day)}", lang) if day in WEEK else day
        fact.append(f"visit question open for {day}, not answered")
        asked = datetime.fromisoformat(ask["ts"]) if ask.get("ts") else w.now
        due = asked + timedelta(days=(WEEK.index(day) - asked.weekday()) % 7) if day in WEEK else w.now
        if due.date() < w.now.date():
            fact.append(f"that was {due:%d %b %Y}; it is now {w.now:%A %d %b %Y}")
            text = [say("visit_late", lang, m=name, day=shown)]
        elif leg and (w.state["route"] or {}).get("weekday") == day:
            tech = w.state["route"]["technician"].split(" (")[0]
            at = datetime.fromisoformat(leg["arrive"])
            clock = f"{at:%I:%M %p}".lstrip("0") if lang == "en" else f"{at:%H:%M}"
            fact.append(f"planned route: {tech}, arrives {at:%Y-%m-%d %H:%M} ({at:%I:%M %p}); not booked")
            text = [say("visit_plan", lang, m=name, tech=tech, day=shown, time=clock)]
        else:
            text = [say("visit_open", lang, m=name, day=shown)]
        return Out(text, [(f"{w.name(mid, 'en')}: visits", ", ".join(fact))], mid, approve=True)
    if ask and ask.get("approved"):
        fact.append(f"owner approved the visit for {ask.get('visit_day')}")
        day = ask.get("visit_day") or ""
        return Out([say("visit_approved", lang, m=name, day=say(f"day.{WEEK.index(day)}", lang) if day in WEEK else day)], [(f"{w.name(mid, 'en')}: visits", ", ".join(fact))], mid)  # fmt: skip
    return Out([say("visit_none", lang, m=name)], [(f"{w.name(mid, 'en')}: visits", ", ".join(fact) + ", no open visit question")], mid)  # fmt: skip


def visit(w: World, mid: str, lang: str, p: Parsed) -> Out:
    v = _visit(w, mid, lang)
    v.tab = "repair"
    if v.approve or (w.machines[mid].get("maintenance") or {}).get("job_booked"):
        v.text.append(say("demo_people", lang))
    return v


def book(w: World, mid: str, lang: str, p: Parsed) -> Out:
    """Never books: a chat line is not the owner's logged yes. Points at the card that is."""
    v = _visit(w, mid, lang)
    if (w.machines[mid].get("maintenance") or {}).get("job_booked"):
        return v
    key = "book_card" if v.approve else "book_none"
    return Out([say(key, lang, m=w.name(mid, lang))], v.facts, mid, "now", approve=v.approve)


def _cover_fact(w: World, mid: str, cov: dict[str, Any]) -> tuple[str, str]:
    b = cov.get("best") or {}
    if not b:
        return (
            f"{w.name(mid, 'en')}: papers",
            f"{cov['documents']} papers on file, none names a cover for this",
        )
    t = f"{b['kind']} from {b.get('provider')}, valid to {_date(b.get('end'), 'en')} ({_date(b.get('end'), 'hi')}); {b['status']}: {b['why']}"  # fmt: skip
    if b.get("claim_within_hours"):
        t += f"; claim within {b['claim_within_hours']} hours"
    return (f"{w.name(mid, 'en')}: {b['kind']} paper", f"{b.get('filename')}: {t}")


def _is_sample(w: World, mid: str) -> bool:
    return any(d.get("sample") for d in w.live.alerts.docs.list(mid))


def warranty(w: World, mid: str, lang: str, p: Parsed) -> Out:
    c, name = w.card(mid), w.name(mid, lang)
    cov = w.cover(mid, c)
    v = cov["verdict"]
    if v == "no_docs":
        return Out([say("war_none", lang, m=name)], [(f"{w.name(mid, 'en')}: papers", "no warranty or policy on file")], mid, "repair")  # fmt: skip
    if v == "unknown_fault":
        live = [d for d in cov["in_force"] if d.get("end")]
        if not live:
            return Out([say("war_none", lang, m=name)], [(f"{w.name(mid, 'en')}: papers", "no paper in force")], mid, "repair")  # fmt: skip
        text = [say("war_force", lang, m=name, kind=say("kind." + d["kind"], lang), provider=d["provider"], end=_date(d["end"], lang)) for d in live[:1]]  # fmt: skip
        facts = [(f"{w.name(mid, 'en')}: {d['kind']} paper", f"{d['filename']}: {d['kind']} from {d['provider']}, valid to {_date(d['end'], 'en')} ({_date(d['end'], 'hi')})") for d in live[:1]]  # fmt: skip
    else:
        b = cov["best"]
        kind = say("kind." + b["kind"], lang)
        key = {"claimable": "war_yes", "check": "war_check"}.get(v, "war_no")
        text = [say(key, lang, m=name, kind=kind, provider=b.get("provider"), why=b["why"], end=_date(b.get("end"), lang))]  # fmt: skip
        if v == "claimable" and cov.get("dont_open"):
            text.append(say("war_open", lang))
        if v != "not_covered":
            text.append(say("war_confirm", lang))
        facts = [_cover_fact(w, mid, cov)]
    if _is_sample(w, mid):
        text.append(say("war_sample", lang))
    return Out(text, facts, mid, "repair")


def claim_how(w: World, mid: str, lang: str, p: Parsed) -> Out:
    c = w.card(mid)
    cov = w.cover(mid, c)
    if cov["verdict"] not in ("claimable", "check"):
        return warranty(w, mid, lang, p)
    if w.role not in ("owner", "technician"):  # the papers are the owner's
        return Out([say("claim_staff", lang)], [("Access", "claim steps come from the machine's papers; signed-in owner only; reply 4 = claim help")], mid, "repair")  # fmt: skip
    b = cov["best"]
    steps = " ".join(f"{i}. {s}" for i, s in enumerate(b["claim_steps"][:4], 1))
    return Out([say("claim_steps", lang, m=w.name(mid, lang), kind=say("kind." + b["kind"], lang), steps=steps)] + ([say("war_sample", lang)] if _is_sample(w, mid) else []),
               [_cover_fact(w, mid, cov), (f"{w.name(mid, 'en')}: {b['kind']} paper, claim steps", " ".join(f"({i}) {s}" for i, s in enumerate(b["claim_steps"], 1)))], mid, "repair")  # fmt: skip


def cause(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "cause")
    if no or not c:
        return no  # type: ignore[return-value]
    listed = "; ".join(x["en"] for x in c["misuse"]) if lang == "en" else say("causes." + c["fault"], lang)
    text = [say("causes", lang, fault=c["name"][lang], list=listed)]
    return Out(text, [(f"Fault card: {c['name']['en']}", "Common causes: " + "; ".join(x["en"] for x in c["misuse"]))], mid, "repair")  # fmt: skip


def trend(w: World, mid: str, lang: str, p: Parsed) -> Out:
    head, measured = _head(w, mid, lang)
    m = w.machines[mid]
    hist = m.get("history") or []
    if not measured:
        return Out(head, [w.reading_fact(mid)], mid, "history")
    back = max(1, round(24 / w.state["tick_hours"]))
    if len(hist) <= back:
        return Out(
            [say("trend_few", lang, m=w.name(mid, lang)), head[0]], [w.reading_fact(mid)], mid, "history"
        )
    a, b = hist[-1 - back]["risk"], hist[-1]["risk"]
    up = b > a * 1.15 and (m.get("days_rising") or 0) > 0
    text = [say("trend_up" if up else "trend_flat", lang, m=w.name(mid, lang), a=times(a), b=times(b))]
    if up and m["days_rising"] > 1:
        text.append(say("rising", lang, n=m["days_rising"]))
    fact = f"{times(a)} times its alarm level at {hist[-1 - back]['ts'].replace('T', ' ')}, {times(b)} at {hist[-1]['ts'].replace('T', ' ')}; rising for {m.get('days_rising') or 0} days"  # fmt: skip
    return Out(text, [(f"{w.name(mid, 'en')}: past readings", fact)], mid, "history")


def last_repair(w: World, mid: str, lang: str, p: Parsed) -> Out:
    last = (w.machines[mid].get("maintenance") or {}).get("last_repair")
    if last and last.get("at"):
        d = _date(str(last["at"]), lang)
        return Out([say("last_repair", lang, m=w.name(mid, lang), day=d)], [(f"{w.name(mid, 'en')}: signed repair records", f"last repair {last['at']} ({d}), checked by sound: {last.get('outcome')}")], mid, "history")  # fmt: skip
    return Out([say("last_repair_none", lang, m=w.name(mid, lang))], [(f"{w.name(mid, 'en')}: signed repair records", "none on file")], mid, "history")  # fmt: skip


def cascade(w: World, mid: str, lang: str, p: Parsed) -> Out:
    c = plant.cascade(mid) or {}
    name = w.name(mid, lang)
    stops = [x for x in c.get("stops", []) if x in w.machines]
    if stops:
        text = say("cascade_some", lang, m=name, list=w.names(stops, lang), total=rs(c["total_inr"]), h=f"{c['downtime_h']:g}")  # fmt: skip
    elif c.get("covered_by"):
        text = say(
            "cascade_standby", lang, m=name, list=w.names(c["covered_by"], lang), total=rs(c["total_inr"])
        )
    else:
        text = say("cascade_none", lang, m=name, total=rs(c["total_inr"]))
    fact = f"stops with it: {w.names(stops, 'en') or 'none'}; standby: {w.names(c.get('covered_by') or [], 'en') or 'none'}; {c['downtime_h']:g} h down; estimated {rs(c['total_inr'])}; {c['label']}"  # fmt: skip
    return Out([text, say("sim_layout", lang)], [(f"{w.name(mid, 'en')}: plant layout and costs (demo factory)", fact)], mid, "details")  # fmt: skip


def do_now(w: World, mid: str, lang: str, p: Parsed) -> Out:
    head, measured = _head(w, mid, lang)
    if not measured:
        return Out(head, [w.reading_fact(mid)], mid, "now")
    c, name = w.card(mid), w.name(mid, lang)
    facts = [w.reading_fact(mid)]
    if not c:
        return Out([say("do_none", lang, m=name), head[0]], facts, mid, "now")
    facts.append(_card_facts(w, mid, c))
    key = {"stop_now": "do_stop", "repair_soon": "do_soon", "replace": "do_replace", "watch": "do_watch"}
    text = [say(key[c["severity"]["level"]], lang, m=name)]
    if w.machines[mid]["status"] not in FLAGGED:
        return Out([*text, head[0]], facts, mid, "now")
    text += _cause(w, mid, lang, c)
    v = _visit(w, mid, lang)
    if v.approve:
        text += v.text
        facts += v.facts
    elif c["severity"]["level"] in ("stop_now", "replace"):
        text.append(say("your_call", lang))
    return Out(text, facts, mid, "repair", approve=v.approve)


def confidence(w: World, mid: str, lang: str, p: Parsed) -> Out:
    head, measured = _head(w, mid, lang)
    m, name = w.machines[mid], w.name(mid, lang)
    if not measured or m["status"] not in (*FLAGGED, "watch"):
        return Out(head, [w.reading_fact(mid)], mid, "now")
    c = w.card(mid)
    text, facts = [say("sure_change", lang, m=name, x=times(m["risk3"]))], [w.reading_fact(mid)]
    if c and c.get("fault"):
        text.append(
            say("sure_fault_owner" if m.get("known_fault") else "sure_fault_cls", lang, fault=c["name"][lang])
        )
        by = (
            "the owner's word for the sound"
            if m.get("known_fault")
            else f"vibration classifier, class {self_class(w, mid)}"
        )
        facts += [_card_facts(w, mid, c), (f"{w.name(mid, 'en')}: who named the fault", by)]  # fmt: skip
    else:
        text.append(say("cause_unnamed", lang))
    return Out(text, facts, mid, "now")


def self_class(w: World, mid: str) -> str:
    return str(w.classified.get(mid, "none")).replace("_", " ")


def repairable(w: World, mid: str, lang: str, p: Parsed) -> Out:
    no, c = _need_fault(w, mid, lang, "cost")
    if no or not c:
        return no  # type: ignore[return-value]
    r, f = c["repairable"], c["fix"]
    name = w.name(mid, lang)
    short = "repair_yes" not in sentences(lang) or not r.get("not_when")
    first = (
        say("repair_yes_plain", lang, m=name)
        if short
        else say("repair_yes", lang, m=name, unless=r["not_when"])
    )
    text = [first, say("cost_fix", lang, m=name, price=rs(*f["total_inr"]), part=f["part"][lang], hours=span(f["labour_hours"]))]  # fmt: skip
    fact = _card_facts(w, mid, c)
    return Out(text, [(fact[0], fact[1] + (f"; not when {r['not_when']}" if r.get("not_when") else ""))], mid, "repair")  # fmt: skip


def handcheck(w: World, mid: str, lang: str, p: Parsed) -> Out:
    """The hand check for the fault this machine shows, from the repair guides."""
    from . import notes

    f = w.fault(mid) if w.card(mid) else None
    cid = HANDCHECK.get(f or "", "safe_check")
    text, cites = notes.card_text(cid, lang)
    head, _ = _head(w, mid, lang)
    pre = _cause(w, mid, lang, w.card(mid))[:1] if f else head[:1]
    return Out([*pre, text], [w.reading_fact(mid)] + ([_card_facts(w, mid, w.card(mid) or {})] if f else []), mid, "repair", cards=cites)  # fmt: skip


def risk_money(w: World, mid: str, lang: str, p: Parsed) -> Out:
    m, name = w.machines[mid], w.name(mid, lang)
    r = m.get("rupees_at_risk") or 0
    fact = (f"{w.name(mid, 'en')}: money at risk", f"{rs(r)} in the next 2 days (chance of reaching the fault level x breakdown cost, assumed costs)")  # fmt: skip
    if not r:
        head, _ = _head(w, mid, lang)
        return Out([say("risk_none", lang, m=name), head[0]], [fact, w.reading_fact(mid)], mid, "repair")
    return Out([say("risk_money", lang, m=name, total=rs(r))], [fact], mid, "repair")


def stop_it(w: World, mid: str | None, lang: str, p: Parsed) -> Out:
    name = w.name(mid, lang) if mid else say("the_machine", lang)
    return Out(
        [say("stop_no", lang, m=name)],
        cards=["kb/ask/about_dhadkan.md#it-never-stops-a-machine"],
        machine=mid,
    )


def place(w: World, mid: str, lang: str, p: Parsed) -> Out:
    m = w.machines[mid]
    f, hp = w.factories[m["factory"]], w.live.c.machines[mid].get("motor_hp")
    area = (f.get("area_local") if lang in langs.DEVANAGARI else None) or f.get("area", "")
    text = [say("place", lang, m=w.name(mid, lang), factory=w.factory(m["factory"], lang), area=area)]
    if hp:
        text.append(say("place_hp", lang, hp=f"{hp:g}"))
    fact = f"{f['name']}, {f.get('area', '')}" + (
        f"; {hp:g} hp motor in the demo factory's list" if hp else ""
    )
    return Out(text, [(f"{w.name(mid, 'en')}: machine list", fact)], mid, "details")


# ---------------------------------------------------------------------- all machines
def _counts(w: World) -> dict[str, int]:
    st = [m["status"] for m in w.machines.values()]
    return {"n": len(st), "ok": st.count("ok"), "learning": st.count("learning"), "none": st.count("no_data")}


def _fleet_fact(w: World) -> tuple[str, str]:
    c = _counts(w)
    return ("All machines, live", f"{c['n']} machines: {len(w.flagged())} on alert ({w.names(w.flagged(), 'en') or 'none'}), {len(w.watched())} on watch ({w.names(w.watched(), 'en') or 'none'}), {c['ok']} normal, {c['learning']} learning, {c['none']} without a reading")  # fmt: skip


def alerts(w: World, lang: str, p: Parsed) -> Out:
    a, b = w.flagged(), w.watched()
    text = [say("fleet_alert", lang, list=w.names(a, lang))] if a else []
    if b:
        text.append(say("fleet_watch", lang, list=w.names(b, lang)))
    text = (text or [say("fleet_none", lang)]) + [say("fleet_rest", lang, **_counts(w))]
    return Out(text, [_fleet_fact(w)], a[0] if len(a) == 1 else None)


def worst(w: World, lang: str, p: Parsed) -> Out:
    a = w.flagged() or w.watched()
    if not a:
        return Out([say("worst_none", lang), say("fleet_rest", lang, **_counts(w))], [_fleet_fact(w)])
    s = status(w, a[0], lang, p)
    return Out([say("worst", lang, m=w.name(a[0], lang)), *s.text], [_fleet_fact(w), *s.facts], a[0], "now")


def money_total(w: World, lang: str, p: Parsed) -> Out:
    ms = [(m["id"], m.get("rupees_at_risk") or 0) for m in w.machines.values() if m.get("rupees_at_risk")]
    total = sum(v for _, v in ms)
    fact = ("Money at risk in the next 2 days", "; ".join(f"{w.name(i, 'en')} {rs(v)}" for i, v in ms) + f"; total {rs(total)}")  # fmt: skip
    if not ms:
        return Out([say("money_none", lang)], [_fleet_fact(w)])
    return Out([say("money_total", lang, total=rs(total), list=w.names([i for i, _ in ms], lang))], [fact])


def route(w: World, lang: str, p: Parsed) -> Out:
    r = w.state.get("route") or {}
    legs = [x for x in r.get("legs") or [] if x["machine"] in w.machines]
    if not legs:
        return Out([say("route_none", lang)], [("Mechanic's plan", "no stops planned")])
    tech = r["technician"].split(" (")[0]
    when = [datetime.fromisoformat(x["arrive"]) for x in legs]
    items = "; ".join(
        f"{t:%H:%M} {w.name(x['machine'], lang, True)}" for x, t in zip(legs, when, strict=True)
    )
    idx = WEEK.index(r["weekday"])
    fact = f"{tech}, {r['weekday']} {r['date']}: " + "; ".join(f"{t:%H:%M} {w.name(x['machine'], 'en', True)}" for x, t in zip(legs, when, strict=True))  # fmt: skip
    return Out([say("route", lang, tech=tech, day=say(f"day.{idx}", lang), list=items), say("demo_people", lang)], [("Mechanic's plan (demo)", fact)])  # fmt: skip


def machines(w: World, lang: str, p: Parsed) -> Out:
    fac = p.factory or w.factory_in(p.text)
    by = {fid: [m["id"] for m in w.machines.values() if m["factory"] == fid] for fid in w.factories if fac in (None, fid)}  # fmt: skip
    short = lambda i, lg: w.name(i, lg, True).split(" (")[0]  # noqa: E731

    def line(lg: str) -> str:
        return "; ".join(
            f"{w.factory(f, lg)}: {', '.join(short(i, lg) for i in ids)}" for f, ids in by.items()
        )

    n = sum(map(len, by.values()))
    return Out([say("machines", lang, n=n, k=len(by), list=line(lang) + ".")], [("Machines on this screen", f"{n} machines in {len(by)} factories: {line('en')}")])  # fmt: skip


def phone_no(w: World, lang: str, p: Parsed) -> Out:
    return Out([say("phone_no", lang)], [("Rule", "this chat never gives out phone numbers")])


ONE = {f.__name__: f for f in (status, why, noise, time_left, run_until, cost_fix, cost_wait, part, duration, who, visit, warranty, claim_how, cause,
       trend, last_repair, cascade, do_now, confidence, repairable, handcheck, risk_money, book, place)}  # fmt: skip
ALL = {f.__name__: f for f in (alerts, worst, money_total, route, machines, phone_no)}


@cache
def SUGGEST() -> dict[str, dict[str, str]]:
    return langs.read_yaml(ROOT / "kb" / "ask" / "suggest.yaml")


def _question(tid: str, lang: str) -> str | None:
    if lang in langs.BASE:
        return SUGGEST()[tid].get(lang)
    return (langs.file(lang).get("buttons") or {}).get(tid)


def readable(tid: str, lang: str) -> bool:
    """Is there a button for this question that an owner of this language can read? An English one is no help to a Tamil
    owner; Khasi, Mizo and Manipuri have English as their second language here."""
    near = langs.nearest(lang)
    return any(_question(tid, x) for x in near if x != "en" or len(near) == 1 or lang in langs.ENGLISH_NEXT)


def button(w: World, tid: str, mid: str | None, lang: str) -> dict[str, str]:
    """A question to press: the id goes back with the text, so it always gets that answer. A question that the language
    does not have yet is shown in the nearest one that does."""
    for lg in langs.nearest(lang):
        if t := _question(tid, lg):
            return {"id": tid, "text": t.format(m=w.name(mid, lg) if mid else "")}
    raise KeyError(tid)


def suggest(w: World, mid: str | None, lang: str, skip: str | None = None) -> list[dict[str, str]]:
    """Three questions that this machine, or the shed, has an answer to right now."""
    if mid is None:
        a = w.flagged()
        keys = [("why", a[0]), ("cost_fix", a[0]), ("alerts", None)] if a else [("alerts", None), ("grease_how_much", None), ("limits", None)]  # fmt: skip
    elif w.machines[mid]["status"] in FLAGGED:
        keys = [(k, mid) for k in ("why", "run_until", "cost_fix", "cost_wait", "warranty", "handcheck", "visit", "confidence")]  # fmt: skip
        if w.fault(mid) is None:
            keys = [(k, mid) for k in ("why", "run_until", "trend", "handcheck", "visit")]
    elif w.machines[mid]["status"] in ("no_data", "learning"):
        keys = [("warranty", mid), ("cascade", mid), ("alerts", None)]
    else:
        keys = [("status", mid), ("trend", mid), ("cascade", mid), ("warranty", mid)]
    keys = [(k, i) for k, i in keys if k != skip]
    if lang not in langs.BASE:  # questions in the owner's own words first
        have = langs.file(lang).get("buttons") or {}
        keys += [(k, None) for k in ("worst", "machines", "money_total") if k != skip]
        keys = sorted(keys, key=lambda x: x[0] not in have)
    return [button(w, k, i, lang) for k, i in keys][:3]
