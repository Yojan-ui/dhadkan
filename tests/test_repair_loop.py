"""The repair loop (server/modules/repair.py): the owner's "1" to a Demo-mode alert runs the whole repair through the
maintenance agent: book -> mechanic's job -> parts (own yes) -> repair -> verify -> signed record -> khata.

Runs the real NASA IMS replay (Demo mode) to its alarm. The mechanic is the demo phone (+0 ..., DHADKAN_DEMO_MECHANIC=1)
played through /api/wa/simulate; the owner's number gets real (recorded) messages."""

import base64
from urllib.parse import quote

import pytest

from server.maint.agent import ApprovalRequired
from tests.conftest import OWNER_A, ims_world, needs_ims

pytestmark = needs_ims
PNG = base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                                     "0000000a49444154789c6300010000050001")).decode()  # fmt: skip


def make_world(tmp_path, **env):
    mp = pytest.MonkeyPatch()
    mp.setenv("DHADKAN_DEMO_MECHANIC", "1")
    mp.delenv("DHADKAN_MECHANIC_A", raising=False)
    mp.delenv("DHADKAN_REPAIR_LOOP", raising=False)
    for k, v in env.items():
        mp.setenv(k, v)
    mp.setattr("server.wa_loops.PHOTOS", tmp_path / "photos")
    return mp, ims_world(tmp_path, mp)


@pytest.fixture()
def world(tmp_path):
    mp, w = make_world(tmp_path)
    yield w
    mp.undo()


def owner(client, text):
    r = client.post("/api/alerts/reply", json={"phone": OWNER_A, "text": text})
    assert r.status_code == 200, r.text
    return r.json()


def mechanic(client, text=None, **media):
    r = client.post("/api/wa/simulate", json={"role": "mechanic", "factory": "A", "text": text, **media})
    assert r.status_code == 200, r.text
    return r.json()


def timeline(client, cid):
    return client.get("/api/repair-loop/cases/" + quote(cid, safe="")).json()


def to_owner(live, kind=None):
    return [a["body"] for a in live.alerts.notifier.recent(200)[::-1]
            if a["to_phone"] == OWNER_A and (kind is None or a["kind"] == kind)]  # fmt: skip


def test_owner_1_runs_the_whole_repair_and_writes_the_khata(world):
    app, client, live, rec = world
    brain = app.state.brain
    modes = {m: live.c.mode(m) for m in live.c.machines}
    assert owner(client, "1")["choice"] == "book"

    cases = client.get("/api/repair-loop/cases").json()
    assert [c["machine"] for c in cases] == ["A-G1"]
    cid = cases[0]["id"]
    a = brain.store.approval(f"{cid}:booking")
    assert a["status"] == "approved" and a["decided_by"] == "owner" and a["ref"].startswith("alert:")
    t = timeline(client, cid)
    steps = {s["name"]: s["status"] for s in t["steps"]}
    assert steps["book_job"] == "done" and steps["ask_parts"] == "done" and steps["await_repair"] == "waiting"
    job = t["jobs"][0]
    assert job["phone"].startswith("+0") and job["status"] == "sent"
    assert not any(s["to"].startswith("+0") for s in rec.sent), "a demo number never reaches a provider"
    assert any("बुक किया" in b for b in to_owner(live)), "booked, in the owner's language"

    # the part: asked with the alert's part number, a MOCK dealer and the faults.yaml price; not ordered yet
    q = brain.modules.replies.open_for(OWNER_A)
    assert len(q) == 1 and "6205" in q[0]["text"] and "(mock)" in q[0]["text"] and "₹" in q[0]["text"]
    assert t["orders"] == []
    assert (
        brain.store.approval(q[0]["approval"])["status"] == "requested"
    ), "the alert's 1 did not buy the part"
    with pytest.raises(ApprovalRequired):  # an order for another part is refused even before the yes
        brain.agent.act(cid, "order_part", "x", {**q[0]["payload"], "part": "something else"})
    assert owner(client, f"1 {q[0]['ref']}")["means"] == "approve"
    orders = timeline(client, cid)["orders"]
    assert len(orders) == 1 and orders[0]["label"] == "MOCK" and "6205" in orders[0]["part"]
    assert "MOCK" in to_owner(live, "module")[-1]

    # the mechanic: accept, on the way, "done" needs a photo first, then verified on the replay's readings
    assert mechanic(client, "1")["handled"][0]["answer"] == "accept"
    mechanic(client, "raste mein 20 min")
    assert "repair_done" not in mechanic(client, "ho gaya: bearing badla")["handled"][0]
    mechanic(client, None, image_b64=PNG, mime="image/png")
    assert mechanic(client, "ho gaya: bearing badla")["handled"][0]["repair_done"]

    t = timeline(client, cid)
    assert t["case"]["state"] == "closed" and t["case"]["outcome"] == "repair_fixed"
    assert all(s["status"] == "done" for s in t["steps"])
    k = t["khata"][0]
    assert k["outcome"] == "fixed" and k["label"] == "DEMO" and k["technician"] == "T1" and k["record_sha256"]
    assert k["cost_low"] and k["order_ref"] == f"mock-order:{orders[0]['id']}"
    rec_doc = [r for r in client.get("/api/records?machine=A-G1").json() if r["sha256"] == k["record_sha256"]]
    assert rec_doc and rec_doc[0]["record"]["demo_note"].startswith("DEMO")
    assert "मरम्मत सफल" in to_owner(live)[-1] and "khata" in to_owner(live)[-1]

    owner(client, "khata")
    assert "[DEMO]" in to_owner(live)[-1] and "Loom" in to_owner(live)[-1]
    assert {m: live.c.mode(m) for m in live.c.machines} == modes, "nothing in the loop touches a machine"


def visit_request(live):
    return live.c.db.execute(
        "SELECT id FROM messages WHERE ask LIKE 'A-G1|%' ORDER BY id DESC LIMIT 1"
    ).fetchone()["id"]


def test_haan_on_the_screen_does_what_a_1_on_whatsapp_does(world):
    app, client, live, _ = world
    live.demo["hold"] = False
    msg = visit_request(live)
    r = client.post("/api/reply", json={"message_id": msg, "reply": "हाँ"})
    assert r.json() == {"approved": True}
    cases = client.get("/api/repair-loop/cases").json()
    assert [c["machine"] for c in cases] == ["A-G1"]
    jobs = timeline(client, cases[0]["id"])["jobs"]
    assert len(jobs) == 1 and jobs[0]["status"] == "sent", "the mechanic has the job"
    assert live.demo["hold"] is True, "the replay's clock waits for the repair"
    alert = next(a for a in client.get("/api/state").json()["alerts"] if a["kind"] == "alert")
    assert alert["choice"] == "book", "the list says the owner replied"

    client.post("/api/reply", json={"message_id": msg, "reply": "हाँ"})  # pressed twice
    owner(client, "1")  # and a late 1 from the owner's phone
    assert len(client.get("/api/repair-loop/cases").json()) == 1
    assert len(timeline(client, cases[0]["id"])["jobs"]) == 1, "nobody is booked twice"
    assert timeline(client, cases[0]["id"])["orders"] == [], "a late 1 to the alert does not buy the part"
    q = app.state.brain.modules.replies.open_for(OWNER_A)[0]
    assert q["ref"] in to_owner(live)[-1], "the owner is asked for the part's code instead"
    owner(client, f"1 {q['ref']}")
    assert len(timeline(client, cases[0]["id"])["orders"]) == 1


def test_nahi_on_the_screen_books_nothing(world):
    _app, client, live, _ = world
    live.demo["hold"] = False
    r = client.post("/api/reply", json={"message_id": visit_request(live), "reply": "नहीं"})
    assert r.json() == {"approved": False}
    assert not live.demo["hold"] and client.get("/api/repair-loop/cases").json() == []
    assert not [a for a in live.alerts.notifier.recent(200) if a["kind"] == "job"]


def test_no_part_is_ordered_without_the_owners_coded_yes(world):
    app, client, _live, _ = world
    owner(client, "1")
    brain = app.state.brain
    q = brain.modules.replies.open_for(OWNER_A)[0]
    owner(client, f"2 {q['ref']}")
    cid = client.get("/api/repair-loop/cases").json()[0]["id"]
    assert timeline(client, cid)["orders"] == []
    assert brain.store.approval(q["approval"])["status"] == "rejected"
    with pytest.raises(ApprovalRequired):
        brain.agent.act(cid, "order_part", "again", q["payload"])


def test_a_mechanic_who_declines_is_replaced_and_the_owner_is_told(world):
    app, client, live, _ = world
    owner(client, "1")
    cid = client.get("/api/repair-loop/cases").json()[0]["id"]
    first = timeline(client, cid)["jobs"][0]["technician"]
    mechanic(client, "2")
    t = timeline(client, cid)
    assert len({j["technician"] for j in t["jobs"]}) == 2 and t["jobs"][-1]["technician"] != first
    assert any("नहीं आ सकते" in b for b in to_owner(live)), "re-plan said in the owner's language"
    assert app.state.brain.store.case(cid)["context"]["declined"] == [first]


def test_a_silent_mechanic_is_reminded_once(tmp_path):
    mp, (app, client, live, _) = make_world(tmp_path, DHADKAN_MECHANIC_REPLY_HOURS="0")
    try:
        owner(client, "1")
        loop = app.state.brain.modules.modules["repair"]
        cid = client.get("/api/repair-loop/cases").json()[0]["id"]
        job = timeline(client, cid)["jobs"][0]
        assert loop.follow_up() == [cid]  # reminded; the window (0 h here) is over too: no answer -> re-plan
        jobs = timeline(client, cid)["jobs"]
        assert jobs[0]["technician"] == job["technician"] and jobs[0]["status"] == "no_reply"
        assert (
            jobs[-1]["technician"] != job["technician"] and jobs[-1]["status"] == "sent"
        ), "the next mechanic"
        loop.follow_up()
        db = app.state.brain.store.db
        n = db.execute(
            "SELECT COUNT(*) FROM mod_repair_nudges WHERE technician=?", (job["technician"],)
        ).fetchone()[0]
        assert n == 1, "one reminder per job"
        reminders = [a for a in live.alerts.notifier.recent(200) if a["to_phone"] == job["phone"]
                     and a["body"].startswith("Yaad dilana")]  # fmt: skip
        assert len(reminders) == 1 and reminders[0]["status"] == "demo_number"
    finally:
        mp.undo()


def test_repair_loop_off_falls_back_to_the_plain_job(tmp_path):
    mp, (_app, client, _live, rec) = make_world(
        tmp_path, DHADKAN_REPAIR_LOOP="0", DHADKAN_MECHANIC_A="+91 90000 33333"
    )
    try:
        owner(client, "1")
        assert client.get("/api/repair-loop/cases").json() == []
        assert [s for s in rec.sent if s["to"] == "+91 90000 33333"], "the mechanic still gets the job text"
    finally:
        mp.undo()


def test_a_new_demo_run_closes_the_last_runs_repair(world, tmp_path):
    import asyncio

    app, client, live, _ = world
    owner(client, "1")
    cid = client.get("/api/repair-loop/cases").json()[0]["id"]
    asyncio.run(live.run_ims_demo(None, None, tick_s=0))
    assert app.state.brain.store.case(cid)["outcome"] == "demo_restarted"
    assert not app.state.brain.desk.jobs(cid, open_only=True)
