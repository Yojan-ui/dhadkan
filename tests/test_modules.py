"""Module registry (server/modules): plug-ins cannot collide, control a machine or break the alarms; a "1" reaches
exactly one question; approvals bind the exact payload; consent is denied by default; owner text is grounded.
"""

import string

import pytest
from fastapi.testclient import TestClient

from server import diagnosis
from server.maint.agent import ApprovalRequired
from server.maint.tools import Unavailable
from server.modules import consent as consent_mod
from server.modules import replies, say
from server.modules.base import Action, Intent, Module, ModuleError, Tool
from server.modules.registry import Registry
from server.planner import grounding
from server.planner.tools import Env, ToolBox
from tests.conftest import OWNER_A
from tests.test_planner_core import make_world

OTHER = "+91 90000 33333"


# ---------------------------------------------------------------- a small module to test with
def spec(name, **props):
    return {"name": name, "description": "test", "input_schema": {
        "type": "object", "properties": {k: {"type": "string"} for k in props}, "required": list(props),
        "additionalProperties": False}}  # fmt: skip


class Demo(Module):
    name, label = "demo", "DEMO"

    def __init__(self):
        self.seen, self.sent, self.days = [], [], []

    def schema(self):
        return "CREATE TABLE IF NOT EXISTS mod_demo_rows (id INTEGER PRIMARY KEY, note TEXT);"

    def tools(self):
        return [Tool(spec("demo_note", note="x"), lambda box, note: {"summary": f"noted 42 {note}"})]

    def events(self):
        return {"demo_event": self.seen.append, "daily_tick": lambda ev: self.seen.append(ev)}

    def intents(self):
        return [
            Intent(
                "demo_hello", lambda text: {} if text == "demo hello" else None, lambda ctx: "demo says hello"
            )
        ]

    def actions(self):
        return [Action("demo_share", "demo_approval", self._send)]

    def daily(self, now):
        self.days.append(now)

    def answered(self, question, option):
        self.seen.append((question["key"], option["means"]))

    def _send(self, payload):
        self.sent.append(payload)
        return {"id": "demo:1", "status": "sent"}


def fresh(**kw):
    return type("M", (Module,), kw)()


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """A real server with one recording WhatsApp provider; the owner of A has a number."""
    from server import app as app_mod
    from server.owner_alerts import OwnerAlerts
    from tests.conftest import Recorder

    monkeypatch.setenv("DHADKAN_PHONE_A", OWNER_A)
    for k in ("DHADKAN_MECHANIC_A", "DHADKAN_CC_WHATSAPP", "ANTHROPIC_API_KEY", "DHADKAN_LANG_A"):
        monkeypatch.delenv(k, raising=False)
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    live, brain = app.state.live, app.state.brain
    rec = Recorder()
    live.alerts = OwnerAlerts(live, tmp_path / "node.db", providers=(rec, rec))
    demo = Demo()
    brain.modules.add(demo)
    return type(
        "W", (), {"app": app, "live": live, "brain": brain, "rec": rec, "demo": demo, "mods": brain.modules}
    )


def said(w):
    return [m["text"] for m in w.rec.sent]


def ask(w, key="k1", purpose="test", payload=None):
    return w.mods.replies.ask(
        module="demo", factory="A", key=key, text=f"Question {key}", payload=payload or {"to": "x"},
        options=[{"label": "Yes", "means": "approve"}, {"label": "No", "means": "decline"}],
        kind="demo_approval",
    )  # fmt: skip


# ---------------------------------------------------------------- the registry
def test_modules_are_listed_with_their_label(world):
    rows = {m["name"]: m for m in TestClient(world.app).get("/api/modules").json()["modules"]}
    assert {"consent", "papers", "demo"} <= set(rows)
    assert rows["demo"]["label"] == "DEMO" and rows["demo"]["status"] == "on"
    for name, row in rows.items():  # each has a title in every language, not its file name
        assert name == "demo" or set(row["title"]) == set(diagnosis.LANGS), name


T = lambda n: lambda self: [Tool(spec(n), lambda box: {})]  # noqa: E731
A = lambda k, g: lambda self: [Action(k, g, print)]  # noqa: E731


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        ({"name": "demo"}, "taken"),
        ({"name": "d2", "tools": T("book_job")}, "taken"),
        ({"name": "d3", "tools": T("stop_loom")}, "machine control"),
        ({"name": "d4", "actions": A("book_job", "x")}, "taken"),
        ({"name": "d5", "actions": A("power_up", "x")}, "machine control"),
        ({"name": "d6", "actions": A("share_x", "booking")}, "own approval"),
        ({"name": "d7", "actions": A("share_y", "")}, "own approval"),
        ({"name": "d8", "schema": lambda self: "CREATE TABLE IF NOT EXISTS cases_copy (id TEXT);"}, "schema"),
        ({"name": "d9", "schema": lambda self: "DROP TABLE approvals;"}, "schema"),
        ({"name": "e1", "label": "REAL"}, "label"),
        ({"name": "e2", "events": lambda self: {"demo_event": print}}, "another module"),
        ({"name": "e3", "intents": lambda self: [Intent("demo_hello", print, print)]}, "taken"),
        ({"name": "e4", "actions": A("share_z", "demo_approval")}, "own approval"),
    ],
)
def test_collisions_control_words_and_ungated_actions_are_refused(world, bad, why):
    with pytest.raises(ModuleError, match=why):
        world.mods.add(fresh(**bad))


def test_a_broken_module_is_reported_and_alarms_still_work(tmp_path, monkeypatch, world):
    def boom(*a):
        raise RuntimeError("broken")

    world.mods.load([lambda: fresh(name="broken", schema=boom)])
    assert world.mods.status["broken"]["status"] == "failed"
    assert any(r["event"] == "module_failed" for r in world.brain.store.audit())
    world.live.step(1)  # the tick, the agents and the events still run
    late = fresh(name="late", events=lambda self: {"daily_tick": boom}, daily=boom)
    world.mods.add(late)
    ev = world.brain.bus.emit("daily_tick", idem="day:x", payload={"day": "x"})
    assert world.brain.bus.handle(ev) is not None  # the planner's answer is kept
    assert world.brain.store.event("day:x")["status"] == "handled"


def test_a_module_can_be_switched_off(monkeypatch, world):
    monkeypatch.setenv("DHADKAN_MODULES_OFF", "offme, other")
    world.mods.load([lambda: fresh(name="offme")])
    assert world.mods.status["offme"]["status"] == "off" and "offme" not in world.mods.modules


def test_module_events_reach_the_module_and_core_events_still_reach_the_planner(world):
    ev = world.brain.bus.emit("demo_event", payload={"a": 1}, idem="d:1")
    n = len(world.brain.store.decisions())
    world.brain.bus.handle(ev)
    assert [e.idem for e in world.demo.seen] == ["d:1"]
    assert len(world.brain.store.decisions()) == n  # no planner turn on a module's own event
    with pytest.raises(ValueError):
        world.brain.bus.emit("never_registered")


def test_module_tools_are_offered_validated_and_ground_the_reply(world):
    box = ToolBox(Env(store=world.brain.store, agent=world.brain.agent, factory="A", modules=world.mods))
    assert "demo_note" in {t["name"] for t in box.specs}
    assert box.dispatch("demo_note", {"note": "a"})["summary"] == "noted 42 a"
    assert "error" in box.dispatch("demo_note", {"wrong": "a"})
    assert grounding.check("42", box.trusted_results())["ok"]
    plain = ToolBox(Env(store=world.brain.store, agent=world.brain.agent, factory="A"))
    assert "error" in plain.dispatch("demo_note", {"note": "a"})


# ---------------------------------------------------------------- the approval gate
def test_an_approval_binds_the_exact_payload_when_created_and_when_sent(world):
    g, agent = world.mods.gate, world.brain.agent
    aid = g.request("demo", "A", "demo_share", {"to": "dealer-1", "fields": ["part"]}, "Share with dealer-1?")
    scope = world.brain.store.approval(aid)["case_id"]
    assert scope.startswith("mod:demo:A:")
    with pytest.raises(ApprovalRequired):
        g.run(aid, {"to": "dealer-1", "fields": ["part"]})  # nobody said yes
    agent.decide(aid, "approved", by="owner", channel="whatsapp", ref="m1")
    with pytest.raises(ApprovalRequired):
        g.run(aid, {"to": "dealer-2", "fields": ["part"]})  # another recipient
    assert world.demo.sent == []
    world.live.link_up = False
    with pytest.raises(Exception, match="queued"):
        g.run(aid, {"to": "dealer-1", "fields": ["part"]})
    idem = next(a["idem"] for a in world.brain.store.queued_actions() if a["kind"] == "demo_share")
    world.brain.store.db.execute("UPDATE actions SET next_try=0, payload=replace(payload, 'dealer-1', 'dealer-9') WHERE idem=?", (idem,))  # fmt: skip
    world.live.link_up = True
    agent.sync()  # changed while it waited: held
    assert world.demo.sent == [] and world.brain.store.action(idem)["status"] == "held"


def test_an_approved_action_is_sent_once_and_a_revoked_answer_is_not(world):
    g, agent = world.mods.gate, world.brain.agent
    p = {"to": "dealer-1"}
    aid = g.request("demo", "A", "demo_share", p, "Share?")
    agent.decide(aid, "approved", by="owner", channel="whatsapp", ref="m1")
    g.run(aid, p)
    g.run(aid, p)
    assert len(world.demo.sent) == 1
    aid2 = g.request("demo", "A", "demo_share", {"to": "dealer-2"}, "Share?")
    agent.decide(aid2, "rejected", by="owner", channel="whatsapp", ref="m2")
    with pytest.raises(ApprovalRequired):
        g.run(aid2, {"to": "dealer-2"})


def test_an_unknown_action_is_never_marked_done(world):
    with pytest.raises(Unavailable):
        world.brain._send_out("teleport", {"machine": "A-G1"})


def test_the_owners_autonomy_policy_never_covers_a_module_action(world):
    world.brain.agent.t.factories["A"] = {**world.brain.agent.t.factories["A"],
                                          "autonomy": {"auto_approve_under_inr": 99999, "mechanic": "T1"}}  # fmt: skip
    aid = world.mods.gate.request("demo", "A", "demo_share", {"to": "x", "technician": "T1"}, "Share?")
    with pytest.raises(ApprovalRequired):
        world.mods.gate.run(aid, {"to": "x", "technician": "T1"})


def test_a_purchase_approval_names_its_part_and_dealer(tmp_path, monkeypatch):
    w = make_world(tmp_path, monkeypatch)
    w.make()
    w.agent.observe("C-G1", {"urgency": "inspect", "severity": "marked", "recent_risk": [1.5]})
    box = ToolBox(Env(store=w.store, agent=w.agent, factory="C"))
    opt = {"label": "Haan, lao", "means": "approve_purchase", "technician": None, "day": None}
    later = {"label": "Baad mein", "means": "later", "technician": None, "day": None}
    args = {"case_id": "C-G1#1", "question": "Part mangaun?"}
    got = box.dispatch("check_parts", {"fault": "belt_slip", "machine_type": "fan"})["dealers"]
    part, dealer = got[0]["part"], got[0]["dealer"]
    assert "part" in box.dispatch("ask_owner", {**args, "options": [opt, later]})["error"]
    q = box.dispatch("ask_owner", {**args, "options": [{**opt, "part": part, "dealer": dealer}, later]})
    w.agent.decide(q["options"][0]["approval"], "approved", by="owner", channel="whatsapp", ref="m")
    assert part in q["text"] and dealer in q["text"]  # the owner reads what is bought, from whom
    for p, d in (("another part", dealer), (part, "another dealer")):
        out = box.dispatch("order_part", {"case_id": "C-G1#1", "part": p, "dealer": d})
        assert out["gate"] in ("guardian", "approval_required")
    assert (
        box.dispatch("order_part", {"case_id": "C-G1#1", "part": part, "dealer": dealer})["status"]
        == "ordered"
    )
    orders = [x for x in w.transport.sent if x["kind"] == "order_part"]
    assert [(x["part"], x["dealer"]) for x in orders] == [(part, dealer)]


# ---------------------------------------------------------------- "1" reaches exactly one question
def test_a_reference_code_is_never_a_word_or_a_command_centre_ref():
    codes = {replies.code(f"q{i}") for i in range(500)}
    assert len(codes) > 450
    for c in codes:
        assert replies.CODE.fullmatch(c) and not set(c) <= set(string.hexdigits)


def test_a_module_question_carries_its_code_and_a_reply_with_it_answers_it(world):
    q = ask(world)
    assert q["ref"] in said(world)[-1] and "1 = Yes" in said(world)[-1]
    world.live.alerts.on_message(OWNER_A, f"1 {q['ref'].lower()}")
    assert world.demo.seen == [("k1", "approve")]
    assert world.brain.store.approval(q["approval"])["status"] == "approved"
    world.live.alerts.on_message(OWNER_A, f"2 {q['ref']}")  # already answered: nothing changes
    assert world.demo.seen == [("k1", "approve")]
    assert world.brain.store.approval(q["approval"])["status"] == "approved"


def test_the_same_question_is_asked_once(world):
    a, b = ask(world), ask(world)
    assert a["ref"] == b["ref"] and len(world.rec.sent) == 1


def test_a_bare_number_answers_the_only_open_question(world):
    ask(world)
    world.live.alerts.on_message(OWNER_A, "२")  # Devanagari 2
    assert world.demo.seen == [("k1", "decline")]


def test_a_bare_number_never_answers_a_module_question_while_an_alert_is_open(world):
    n = world.live.alerts.notifier
    n.send(machine="A-G1", factory="A", severity="repair_soon", to=OWNER_A, lang="hi", body="alert")
    q = ask(world)
    world.live.alerts.on_message(OWNER_A, "2")
    assert world.demo.seen == [] and n.recent(5)[-1]["choice"] == "later"  # the alert got it, as today
    assert world.mods.replies.open_for(OWNER_A)[0]["ref"] == q["ref"]


def test_a_coded_reply_never_books_a_mechanic_even_with_an_alert_open(world):
    n = world.live.alerts.notifier
    a = n.send(machine="A-G1", factory="A", severity="repair_soon", to=OWNER_A, lang="hi", body="alert")
    q = ask(world)
    world.live.alerts.on_message(OWNER_A, f"1 {q['ref']}")
    world.live.alerts.on_message(OWNER_A, f"1 {q['ref']}")  # closed now
    world.live.alerts.on_message(OWNER_A, "1 Z9X8")  # never asked
    assert n.alert(a["id"])["choice"] is None
    assert not [x for x in n.recent(20) if x["kind"] == "job"]


def test_two_open_questions_and_a_bare_number_change_nothing(world):
    q1, q2 = ask(world, "k1"), ask(world, "k2")
    world.live.alerts.on_message(OWNER_A, "1")
    assert world.demo.seen == []
    assert q1["ref"] in said(world)[-1] and q2["ref"] in said(world)[-1]


@pytest.mark.parametrize("text", ["haan", "yes", "हाँ", "ok 1", "7", "1 2", "please share it", "band karo"])
def test_words_never_approve_a_module_question(world, text):
    q = ask(world)
    world.live.alerts.on_message(OWNER_A, text)
    assert world.demo.seen == [] and world.brain.store.approval(q["approval"])["status"] == "requested"


def test_only_the_number_it_was_sent_to_can_answer(world, monkeypatch):
    q = ask(world)
    world.live.alerts.on_message(OTHER, f"1 {q['ref']}")
    assert world.demo.seen == []
    monkeypatch.setenv("DHADKAN_PHONE_A", OTHER)  # the owner's number changed: the old phone decides nothing
    world.live.alerts.on_message(OWNER_A, f"1 {q['ref']}")
    assert world.demo.seen == []


def test_a_mechanics_reply_with_a_code_is_not_a_job_answer(world, monkeypatch):
    """In the demo one phone plays every role: "1 K7Q2" must not accept a job."""
    from server.wa_loops import parse_mechanic

    q = ask(world)
    assert parse_mechanic(f"1 {q['ref']}") is None and parse_mechanic("1") == "accept"


def test_every_reply_parser_ignores_a_coded_reply():
    from server.factory import flow
    from server.notify import service

    for text in ("1 K7Q2", "2 k7q2", "K7Q2 1", "१ K7Q2"):
        assert service.parse_choice(text) is None and flow.parse_choice(text) is None
    assert service.parse_choice("1") == "book" and flow.parse_choice("1") == "1"


def test_the_twilio_flow_and_the_test_route_use_the_same_router(world, monkeypatch):
    from server import whatsapp as wa_send

    q = ask(world)
    sent = []
    monkeypatch.setattr(wa_send, "send", lambda to, text, *a, **k: sent.append(text) or {"status": "x"})
    monkeypatch.setattr("server.notify.whatsapp.verify_twilio_signature", lambda *a: True)
    monkeypatch.setenv("TWILIO_TOKEN", "t")
    c = TestClient(world.app)
    r = c.post(
        "/whatsapp/twilio", data={"From": f"whatsapp:{OWNER_A}", "Body": f"1 {q['ref']}", "NumMedia": "0"}
    )
    assert r.status_code == 200 and world.demo.seen == [("k1", "approve")] and sent
    q2 = ask(world, "k2")
    assert c.post("/api/alerts/reply", json={"phone": OWNER_A, "text": f"1 {q2['ref']}"}).status_code == 200
    assert world.demo.seen[-1] == ("k2", "approve")


def test_a_module_question_never_confuses_the_planner(world):
    ask(world)
    ev = world.brain.bus.emit(
        "owner_reply", factory="A", idem="wa:1", payload={"text": "1", "channel": "whatsapp"}
    )
    out = world.brain.bus.handle(ev)
    assert out["case"] is None and world.demo.seen == []
    assert world.brain.open_approval("A") is None


def test_the_command_centre_cannot_decide_a_module_question(world):
    """It has no case; only the owner's own coded reply decides it."""
    q = ask(world)
    r = TestClient(world.app).post(
        "/api/cc/decide", json={"approval_id": q["approval"], "decision": "approved"}
    )
    assert r.status_code == 404 and world.brain.store.approval(q["approval"])["status"] == "requested"


def test_owner_intents_answer_in_text(world):
    world.live.alerts.on_message(OWNER_A, "demo hello")
    assert said(world)[-1] == "demo says hello"
    n = len(world.rec.sent)
    world.live.alerts.on_message(OTHER, "demo hello")  # not an owner
    assert "demo says hello" not in said(world)[n:]


# ---------------------------------------------------------------- consent
def grant(w, purpose="test_purpose", **kw):
    c = w.mods.consent
    q = c.ask("A", purpose, kw.get("recipient", "buyer:1"), kw.get("fields", ["risk"]), days=kw.get("days", 30),
              what=dict.fromkeys(diagnosis.LANGS, "X"))  # fmt: skip
    w.live.alerts.on_message(OWNER_A, f"1 {q['ref']}")
    return c


def test_consent_is_denied_by_default_and_every_use_is_logged(world):
    c = world.mods.consent
    assert c.allow("A", "test_purpose", "buyer:1", ["risk"], "export") is False
    grant(world)
    assert c.allow("A", "test_purpose", "buyer:1", ["risk"], "export", sha="abc") is True
    for f, p, r, fields in (("B", "test_purpose", "buyer:1", ["risk"]), ("A", "other", "buyer:1", ["risk"]),
                            ("A", "test_purpose", "buyer:2", ["risk"]), ("A", "test_purpose", "buyer:1", ["risk", "rupees"])):  # fmt: skip
        assert c.allow(f, p, r, fields, "export") is False
    assert [u["sha256"] for u in c.uses("A")] == ["abc"]
    events = [r["event"] for r in world.brain.store.audit()]
    assert "consent_granted" in events and "consent_used" in events and "consent_denied" in events
    assert world.brain.store.verify_audit()["ok"]


def test_consent_expires_and_can_be_revoked_by_message(world, monkeypatch):
    c = grant(world)
    now = consent_mod.time.time()
    monkeypatch.setattr(consent_mod.time, "time", lambda: now + 31 * 86400)
    assert c.allow("A", "test_purpose", "buyer:1", ["risk"], "export") is False
    monkeypatch.setattr(consent_mod.time, "time", lambda: now)
    ref = c.active("A")[0]["ref"]
    world.live.alerts.on_message(OWNER_A, "permissions")
    assert ref in said(world)[-1]
    world.live.alerts.on_message(OTHER, f"revoke {ref}")
    assert c.allow("A", "test_purpose", "buyer:1", ["risk"], "export") is True
    world.live.alerts.on_message(OWNER_A, f"revoke {ref}")
    assert c.allow("A", "test_purpose", "buyer:1", ["risk"], "export") is False and c.active("A") == []
    world.live.alerts.on_message(OWNER_A, f"revoke {ref}")  # again: harmless


def test_saying_no_grants_nothing(world):
    c = world.mods.consent
    q = c.ask("A", "test_purpose", "buyer:1", ["risk"], days=30, what=dict.fromkeys(diagnosis.LANGS, "X"))
    world.live.alerts.on_message(OWNER_A, f"2 {q['ref']}")
    assert c.allow("A", "test_purpose", "buyer:1", ["risk"], "export") is False


def test_the_permission_routes_need_the_owner(world, monkeypatch):
    grant(world)
    ref = world.mods.consent.active("A")[0]["ref"]
    c = TestClient(world.app)
    assert [g["ref"] for g in c.get("/api/modules/consent/A").json()["grants"]] == [ref]
    away = {"X-Forwarded-For": "203.0.113.9"}
    assert c.get("/api/modules/consent/A", headers=away).status_code == 403
    assert c.post(f"/api/modules/consent/A/{ref}/revoke", headers=away).status_code == 403
    assert c.post(f"/api/modules/consent/A/{ref}/revoke").status_code == 200
    assert world.mods.consent.active("A") == []


def test_no_phone_number_or_message_text_reaches_the_audit(world):
    grant(world)
    digits = "".join(x for x in OWNER_A if x.isdigit())
    for r in world.brain.store.audit():
        flat = str(r["detail"])
        assert digits not in "".join(x for x in flat if x.isdigit()) and OWNER_A not in flat


def test_papers_go_to_the_cloud_only_after_the_owner_says_yes(world, monkeypatch):
    from server import coverage
    from tests.test_coverage import PHOTO_FIELDS

    calls = []
    monkeypatch.setattr(
        coverage, "read_claude", lambda req, client=None: calls.append(1) or dict(PHOTO_FIELDS)
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("DHADKAN_LLM", "1")  # (tests switch it off; read_claude is a fake here)
    m = world.live.c.machines["A-F1"]
    doc = world.live.alerts.docs.add("A-F1", m, b"\xff\xd8 one", "card.jpg")
    assert calls == [] and doc["read_by"] == "none"
    q = world.mods.replies.open_for(OWNER_A)
    assert len(q) == 1 and q[0]["module"] == "consent"
    world.live.alerts.docs.add("A-F1", m, b"\xff\xd8 two", "card2.jpg")
    assert len(world.mods.replies.open_for(OWNER_A)) == 1  # asked once
    world.live.alerts.on_message(OWNER_A, f"1 {q[0]['ref']}")
    world.mods.consent.last_job.join(20)
    assert {d["read_by"] for d in world.live.alerts.docs.list("A-F1")} == {"claude"}  # read now that it may
    world.mods.consent.revoke("A", world.mods.consent.active("A")[0]["ref"])
    n = len(calls)
    assert world.live.alerts.docs.add("A-F1", m, b"\xff\xd8 three", "card3.jpg")["read_by"] == "none"
    assert len(calls) == n


def test_without_a_key_nothing_is_asked(world):
    world.live.alerts.docs.add("A-F1", world.live.c.machines["A-F1"], b"\xff\xd8 one", "card.jpg")
    assert world.mods.replies.open_for(OWNER_A) == []


# ---------------------------------------------------------------- what the owner reads
def test_every_module_text_is_in_every_owner_language_with_the_same_placeholders():
    tables = say.all_tables()
    assert {"replies", "consent", "papers"} <= set(tables)
    for module, table in tables.items():
        for key, langs in table.items():
            assert set(langs) == set(diagnosis.LANGS), (module, key)
            if isinstance(langs["en"], str):
                want = {f for _, f, _, _ in string.Formatter().parse(langs["en"]) if f}
                for lang, t in langs.items():
                    assert {f for _, f, _, _ in string.Formatter().parse(t) if f} == want, (module, key, lang)


SOURCE = [{"paper": "warranty", "end": "2027-08-11", "deductible_inr": 5000, "hours": 48, "risk": 0.42}]


@pytest.mark.parametrize(
    "ok",
    [
        "Warranty till 11-08-2027.",
        "Warranty till 11 Aug 2027, ₹5,000 deductible, within 48 hours.",
        "वारंटी 2027-08-11 तक, ₹5,000 कटौती। 1 = हाँ, 2 = नहीं",
        "Rs 5000 deductible, 42% risk.",
    ],
)
def test_grounded_owner_text_passes(ok):
    assert say.validate(ok, SOURCE, options=[1, 2])["ok"], say.validate(ok, SOURCE, options=[1, 2])


@pytest.mark.parametrize(
    "bad",
    [
        "Warranty till 12-08-2027.",  # wrong day
        "Warranty till 08-11-2027.",  # the right digits in another order
        "Warranty till 11 Sep 2027.",
        "Cost ₹48.",  # a real number, but hours, not rupees
        "Cost Rs 6,000.",
        "Cost paanch hazaar rupaye.",
        "लगभग पाँच हज़ार रुपये।",
        "About two thousand rupees.",
        "சுமார் ஐந்து ஆயிரம்.",
        "1 = yes, 2 = no, 3 = more",  # 3 was not offered
        "Use part 6205-2RS.",
    ],
)
def test_ungrounded_owner_text_is_refused(bad):
    assert not say.validate(bad, SOURCE, options=[1, 2])["ok"]


def test_refused_text_is_replaced_by_a_plain_line_and_logged(world):
    out = world.mods.say("consent", "refused_demo", "hi", sources=[], text="₹9,999 bachenge")
    assert "9,999" not in out and out
    assert any(r["event"] == "module_text_refused" for r in world.brain.store.audit())


def test_registry_has_no_tool_or_action_that_controls_a_machine(world):
    names = [t["name"] for t in world.mods.tool_specs()] + list(world.mods.action_kinds())
    for n in names:
        assert not any(
            w in n for w in ("stop", "shut", "halt", "control", "mode", "speed", "power", "trip")
        ), n
    assert isinstance(world.mods, Registry)
