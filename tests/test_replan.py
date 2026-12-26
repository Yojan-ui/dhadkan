"""Choosing again inside a repair the owner approved (server/modules/replan.py): the mechanic says no, the dealer has run
out of the part. With the fixed rules, and with a scripted stand-in for Granite (no model runs in the tests).

Same world as tests/test_repair_loop.py: Demo mode's real NASA IMS replay on A-G1, a demo mechanic, MOCK dealers.
"""

import asyncio
import json
import threading
import time
from types import SimpleNamespace as NS

import pytest

from server.modules import replan
from server.planner import llm
from tests.conftest import OWNER_A, needs_ims
from tests.test_repair_loop import PNG, make_world, mechanic, owner, timeline, to_owner

pytestmark = needs_ims
DEMO = "A-G1"
BHOSARI, CHAKAN = "Bhosari Bearing House (mock)", "Chakan Industrial Stores (mock)"
TALEGAON = "Talegaon Bearing Point (mock)"
SHOP = {d: d.removesuffix(" (mock)") for d in (BHOSARI, CHAKAN, TALEGAON)}


@pytest.fixture()
def world(tmp_path):
    mp, w = make_world(tmp_path)
    mp.setattr(type(w[2].alerts), "provider", property(lambda _self: "dry_run"))
    yield w
    mp.undo()


class StandIn:
    """A model with a script: `answer(question)` returns the text of a choice, or raises. It is no Granite: only the
    path around the model is tested here. Every other turn ends at once with one line."""

    provider = "ollama"

    def __init__(self, answer):
        self.answer, self.asked, self.turns = answer, [], []
        self.messages = NS(create=self._create)
        self.beta = NS(messages=self.messages)

    def _create(self, **kw):
        if (kw.get("output_config") or {}).get("format"):
            q = json.loads(kw["messages"][0]["content"])
            self.asked.append(q)
            text = self.answer(q)
        else:
            self.turns.append([t["name"] for t in kw["tools"]])
            text = "Nothing more to do. [kb/bearing_wear.md]"
        return NS(stop_reason="end_turn", content=[NS(type="text", text=text)],
                  usage=NS(input_tokens=300, output_tokens=20))  # fmt: skip


@pytest.fixture()
def model_world(tmp_path, monkeypatch):
    """The same world with a model on: the brain's own worker thread runs, as it does on the Mac."""
    made = []

    def make(answer):
        stand_in = StandIn(answer)
        monkeypatch.setattr("server.planner.llm.make_client", lambda *_a, **_k: stand_in)
        monkeypatch.setattr("server.brain.kb.ensure_index", lambda *_a, **_k: None)
        mp, w = make_world(tmp_path)
        made.append((mp, w))
        mp.setattr(type(w[2].alerts), "provider", property(lambda _self: "dry_run"))
        assert w[0].state.brain.planner.llm_on
        return (*w, stand_in)

    yield make
    for mp, w in made:
        w[0].state.brain._stop.set()
        w[0].state.brain.bus.wake.set()
        mp.undo()


def ball(client, kind, code=200):
    r = client.post(f"/api/demo/curveball/{kind}")
    assert r.status_code == code, r.text
    return r.json()


def plan(client):
    return client.get(f"/api/repair-loop/plan?machine={DEMO}").json()


def now(client):
    return {n["what"]: (n["is"], n["state"]) for n in plan(client)["now"]}


def changed(client, n, seconds=8.0):
    """The n-th change of the plan, once somebody has chosen."""
    end = time.time() + seconds
    while time.time() < end:
        got = plan(client)["changes"]
        if len(got) >= n and not got[0]["choosing"]:
            assert len(got) == n
            return got[0]
        time.sleep(0.02)
    raise AssertionError(f"no change {n} in {seconds} s: {plan(client)}")


def ref(app):
    return app.state.brain.modules.replies.open_for(OWNER_A)[0]["ref"]


def picks(name_or_id, *because):
    """A stand-in that picks the option with this name, for these reasons."""

    def answer(q):
        o = next(o for o in q["options"] if name_or_id in (o.get("name"), o.get("dealer")))
        return json.dumps({"pick": o["id"], "because": list(because)})

    return answer


# ---------------------------------------------------------------------------------------------- the fixed rules


def test_nothing_to_break_before_the_owner_says_yes(world):
    _app, client, _live, _rec = world
    assert plan(client)["case"] is None and plan(client)["changes"] == []
    assert "after the owner says 1" in ball(client, "part_out_of_stock", 409)["detail"]
    assert "after the owner says 1" in ball(client, "mechanic_no", 409)["detail"]


def test_the_mechanic_says_no_and_the_rules_choose_the_soonest(world):
    app, client, live, _rec = world
    brain = app.state.brain
    owner(client, "1")
    assert now(client)["Mechanic"] == ("Ramesh, today", "asked, no answer yet")
    before = live.version
    ball(client, "mechanic_no")
    assert live.version > before, "the screens read the plan again"
    c = changed(client, 1)
    assert (c["happened"], c["before"], c["after"]) == ("Ramesh says no", "Ramesh, today", "Iqbal, today")
    assert (
        c["why"] == "Iqbal can come soonest (today)." and c["by"] == "the fixed rules" and c["note"] is None
    )
    assert [(o["name"], o["picked"]) for o in c["options"]] == [("Iqbal", True), ("Salim", False)]
    assert {"name": "Ramesh", "why": "declined the visit"} in c["ruled_out"]
    assert "yes still holds" in c["owner"], "no second question for a visit that costs no more"
    assert now(client)["Mechanic"] == ("Iqbal, today", "asked, no answer yet")
    row = next(m for m in client.get("/api/state").json()["machines"] if m["id"] == DEMO)
    assert row["maintenance"]["visit"] == {"who": "Iqbal", "when": "today"}, "the top bar says the same"
    cid = brain.store.open_case(DEMO)["id"]
    assert [j["technician"] for j in brain.desk.jobs(cid) if j["status"] == "sent"] == ["T4"]
    assert "Iqbal" in to_owner(live)[-1], "and the owner is told who comes"
    d = next(d for d in brain.store.decisions(limit=20) if d["engine"] == "rules" and d["tool_calls"])
    assert d["tool_calls"][0]["tool"] == "choose_mechanic" and "earliest" in d["reasoning"]


def test_a_mechanic_who_said_yes_can_still_cancel_until_nobody_is_left(world):
    app, client, live, _rec = world
    owner(client, "1")
    mechanic(client, "1")
    assert now(client)["Mechanic"][1] == "said yes"
    ball(client, "mechanic_no")
    ball(client, "mechanic_no")
    c = changed(client, 2)
    assert c["after"] == "Salim, tomorrow" and c["by"] == "nobody, only one option is left"
    assert c["why"] == "Salim is the only one left who can come."
    ball(client, "mechanic_no")
    c = changed(client, 3)
    assert c["after"] == "nobody yet" and c["options"] == [] and "asked if they know someone" in c["owner"]
    assert now(client)["Mechanic"][0] == "nobody yet"
    assert app.state.brain.store.open_case(DEMO), "the case stays open: the search goes on"
    assert "कोई मिस्त्री नहीं मिला" in to_owner(live)[-1]
    ball(client, "mechanic_no", 409)


def test_part_out_of_stock_takes_the_question_back_and_asks_about_another_dealer(world):
    app, client, live, _rec = world
    brain = app.state.brain
    owner(client, "1")
    first = ref(app)
    assert now(client)["Part"] == ("Ball bearing 6205-2RS (pair)", f"{BHOSARI}: waiting for the owner's yes")
    ball(client, "part_out_of_stock")
    c = changed(client, 1)
    assert c["happened"] == f"{SHOP[BHOSARI]} has run out of the part"
    assert c["after"] == f"{SHOP[CHAKAN]}, today"
    assert {"name": SHOP[TALEGAON], "why": "has it only tomorrow, after the visit"} in c["ruled_out"]
    text = to_owner(live, "module")[-1]
    assert (
        BHOSARI in text and CHAKAN in text and "रद्द" not in text
    ), "nothing was ordered, so nothing is cancelled"
    second = ref(app)
    assert second != first
    owner(client, f"1 {first}")
    assert brain.store.approval(f"{plan(client)['case']}:booking")["status"] == "approved"
    assert (
        timeline(client, plan(client)["case"])["orders"] == []
    ), "the first question's yes buys nothing any more"
    before = live.version
    owner(client, f"1 {second}")
    assert live.version > before, "the card shows the yes at once"
    orders = timeline(client, plan(client)["case"])["orders"]
    assert [(o["dealer"], o["cancelled"]) for o in orders] == [(CHAKAN, None)]
    assert plan(client)["changes"][0]["owner"] == "The owner said yes to this one too."


def test_a_part_already_ordered_needs_a_new_yes_and_the_khata_names_the_order_that_stands(world):
    app, client, live, _rec = world
    brain = app.state.brain
    owner(client, "1")
    owner(client, f"1 {ref(app)}")
    cid = plan(client)["case"]
    assert now(client)["Part"][1] == f"{BHOSARI}: ordered (MOCK)"
    ball(client, "part_out_of_stock")
    c = changed(client, 1)
    assert "only for the first dealer" in c["owner"] and now(client)["Part"][1].endswith(
        "waiting for the owner's yes"
    )
    assert "पहले वाला ऑर्डर रद्द है" in to_owner(live, "module")[-1]
    orders = timeline(client, cid)["orders"]
    assert len(orders) == 1 and "has run out" in orders[0]["cancelled"], "no second order without a yes"
    q = brain.modules.replies.open_for(OWNER_A)[0]
    assert brain.store.approval(q["approval"])["status"] == "requested"
    owner(client, f"1 {q['ref']}")
    orders = timeline(client, cid)["orders"]
    assert [o["dealer"] for o in orders if not o["cancelled"]] == [CHAKAN]
    mechanic(client, "1")
    mechanic(client, None, image_b64=PNG, mime="image/png")
    mechanic(client, "ho gaya: bearing badla")
    k = timeline(client, cid)["khata"][0]
    assert k["order_ref"] == f"mock-order:{orders[-1]['id']}"
    assert plan(client)["closed"] and plan(client)["result"]
    assert live.demo["phase"] == "repair finished"


def test_the_owner_says_no_to_the_new_dealer_and_to_a_cancelled_order(world):
    app, client, _live, _rec = world
    owner(client, "1")
    owner(client, f"1 {ref(app)}")
    ball(client, "part_out_of_stock")
    owner(client, f"2 {ref(app)}")
    cid = plan(client)["case"]
    assert all(o["cancelled"] for o in timeline(client, cid)["orders"])
    assert now(client)["Part"][1].endswith("the owner said no")
    assert "did not want a part" in ball(client, "part_out_of_stock", 409)["detail"]
    mechanic(client, "1")
    mechanic(client, None, image_b64=PNG, mime="image/png")
    mechanic(client, "ho gaya: bearing badla")
    assert not timeline(client, cid)["khata"][0]["order_ref"], "a cancelled order is not in the khata"


def test_no_dealer_left_the_owner_is_told_and_the_mechanic_still_comes(world):
    app, client, live, _rec = world
    owner(client, "1")
    ball(client, "part_out_of_stock")
    ball(client, "part_out_of_stock")
    c = changed(client, 2)
    assert c["after"] == "no part ordered" and c["by"] == "nobody, no option is left"
    assert now(client)["Part"] == ("none yet", "no dealer has it in time")
    assert "किसी डीलर के पास नहीं मिला" in to_owner(live)[-1]
    assert app.state.brain.modules.replies.open_for(OWNER_A) == []
    assert now(client)["Mechanic"][0] == "Ramesh, today"
    ball(client, "part_out_of_stock", 409)


def test_a_later_visit_gives_the_slower_dealer_a_chance_and_then_the_visit_waits_for_the_part(world):
    app, client, _live, _rec = world
    brain = app.state.brain
    owner(client, "1")
    ball(client, "mechanic_no")
    ball(client, "mechanic_no")  # Salim, tomorrow
    ball(client, "part_out_of_stock")
    c = changed(client, 3)
    assert [(o["name"], o["picked"]) for o in c["options"]] == [(SHOP[CHAKAN], True), (SHOP[TALEGAON], False)]
    ball(client, "part_out_of_stock")
    c = changed(client, 4)
    assert c["after"].startswith(SHOP[TALEGAON])
    got = brain.agent.technician_options(brain.store.open_case(DEMO))
    assert got["options"]
    day = brain.store.open_case(DEMO)["context"]["part_day"]
    assert all(o["day"] >= day for o in got["options"]), "nobody is booked for a day before the part is there"


def test_the_plan_shows_no_number_and_no_code_and_unknown_machines_are_empty(world):
    app, client, _live, _rec = world
    owner(client, "1")
    ball(client, "mechanic_no")
    ball(client, "part_out_of_stock")
    text = json.dumps(plan(client))
    assert ref(app) not in text and "+0" not in text and OWNER_A not in text and "₹" not in text
    assert plan(client)["label"] == "DEMO" and plan(client)["decides"]["by"] == "rules"
    assert client.get("/api/repair-loop/plan?machine=nope").json()["case"] is None


def test_the_demo_drawer_offers_only_what_the_owner_can_answer_now(world):
    app, client, _live, _rec = world

    def asks():
        got = client.get("/api/wa/phones?factory=A").json()["owner_asks"]
        assert bool(got["text"]) == bool(got["answers"])
        return [a["say"] for a in got["answers"]]

    assert asks() == ["1", "2"]
    owner(client, "1")
    assert asks() == [f"1 {ref(app)}", f"2 {ref(app)}"]
    owner(client, f"1 {ref(app)}")
    assert asks() == []
    ball(client, "part_out_of_stock")
    assert asks() == [f"1 {ref(app)}", f"2 {ref(app)}"]


def again(live):
    """Start pressed once more, on the same data folder. The replay's clock begins at the same hour every time."""
    asyncio.run(live.run_ims_demo(None, None, tick_s=0))


def test_a_second_run_shows_its_own_repair_not_the_last_ones(world):
    """26 Dec: every run opens its repair at the same replayed hour, and the card kept showing the first run's."""
    app, client, live, _rec = world
    store = app.state.brain.store
    owner(client, "1")
    first = plan(client)["case"]
    store.db.execute(
        "UPDATE cases SET opened=opened+86400 WHERE id=?", (first,)
    )  # answered later in that run
    again(live)
    assert plan(client)["case"] is None, "nobody has said yes in this run"
    owner(client, "1")
    second = store.open_case(DEMO)["id"]
    assert second != first and plan(client)["case"] == second and not plan(client)["closed"]
    assert now(client)["Part"][1].endswith("waiting for the owner's yes")
    ball(client, "mechanic_no")
    assert len(plan(client)["changes"]) == 1
    assert [c["id"] for c in store.cases(DEMO)][
        -1
    ] == second, "the newest is last, whatever the replay's clock said"


def test_an_alarm_nobody_answered_in_the_last_run_does_not_hide_this_runs_repair(world):
    """26 Dec: Start pressed again before the yes. The alarm's own case is still open and this run's yes takes it over."""
    app, client, live, _rec = world
    store = app.state.brain.store
    if store.open_case(DEMO) is None:  # the alarm opens it when the replay runs at its real pace
        store.create_case(
            f"{DEMO}#1", DEMO, "maintenance", "repair_soon", ["await_owner_answer"], {"history": []}
        )
    again(live)
    assert plan(client)["case"] is None
    owner(client, "1")
    assert plan(client)["case"] == store.open_case(DEMO)["id"]
    ball(client, "mechanic_no")
    assert len(plan(client)["changes"]) == 1


def test_a_finished_repair_of_the_last_run_is_not_ticked_in_the_next(world):
    """The signed record and the messages are kept, but "Repair verified" must not be true at the next run's alarm."""
    app, client, live, _rec = world

    def screens():
        m = next(m for m in client.get("/api/state").json()["machines"] if m["id"] == DEMO)
        return m["maintenance"], client.get("/api/wa/phones?factory=A").json()["mechanic_thread"]

    before, heard = screens()
    assert before["last_repair"] is None and heard == []
    owner(client, "1")
    owner(client, f"1 {ref(app)}")
    mechanic(client, "1")
    mechanic(client, None, image_b64=PNG, mime="image/png")
    mechanic(client, "ho gaya: bearing badla")
    after, heard = screens()
    assert after["last_repair"]["outcome"] == "fixed" and len(heard) >= 3
    again(live)
    assert screens() == (before, [])
    assert plan(client)["case"] is None, "the last run's result is not beside the new alert"
    assert len(client.get(f"/api/records?machine={DEMO}").json()) == 1, "the record itself stays"


def test_stop_during_a_repair_closes_it(world):
    """So a new number or language can be set before the next Start."""
    app, client, live, _rec = world
    owner(client, "1")
    assert live.demo["hold"] and app.state.brain.store.open_case(DEMO)
    assert client.post("/api/demo", json={"on": False}).json() == {"on": False}
    assert app.state.brain.store.open_case(DEMO) is None and plan(client)["case"] is None
    assert live.demo["phase"] == "stopped" and not live.demo["hold"]


# ---------------------------------------------------------------------------------------------- a model that chooses


def test_the_model_picks_from_the_list_and_its_true_reasons_are_shown(model_world):
    app, client, _live, _rec, m = model_world(picks("Salim", "nearest", "soonest"))
    owner(client, "1")
    ball(client, "mechanic_no")
    c = changed(client, 1)
    assert c["after"] == "Salim, tomorrow" and c["by"].startswith("Granite, in ")
    assert c["why"] == "Salim is nearest (6.5 km).", "soonest is not true of Salim, so it is not repeated"
    assert now(client)["Mechanic"] == (
        "Salim, tomorrow",
        "asked, no answer yet",
    ), "booked at once, no tick needed"
    q = m.asked[0]
    assert {o["name"] for o in q["options"]} == {"Iqbal", "Salim"} and q["what_happened"] == "Ramesh says no"
    assert "+0" not in json.dumps(q)
    d = [d for d in app.state.brain.store.decisions(limit=30) if d["engine"] == "granite" and d["tool_calls"]
         and d["tool_calls"][0]["tool"] == "choose_mechanic"]  # fmt: skip
    assert len(d) == 1 and d[0]["input_tokens"] == 300
    assert plan(client)["decides"]["by"] == "granite"


def test_the_model_picks_a_dealer_and_the_owner_is_still_asked(model_world):
    app, client, _live, _rec, m = model_world(
        lambda q: picks("Salim" if "name" in q["options"][0] else SHOP[TALEGAON], "nearest")(q)
    )
    owner(client, "1")
    ball(client, "mechanic_no")
    changed(client, 1)
    owner(client, f"1 {ref(app)}")
    ball(client, "part_out_of_stock")
    c = changed(client, 2)
    assert c["after"].startswith(SHOP[TALEGAON]) and c["why"] == f"{SHOP[TALEGAON]} is nearest (8 km)."
    assert now(client)["Part"][1].endswith("waiting for the owner's yes")
    orders = timeline(client, plan(client)["case"])["orders"]
    assert all(o["cancelled"] for o in orders), "the model's choice orders nothing"
    assert len(m.asked) == 2


@pytest.mark.parametrize(
    ("answer", "note"),
    [
        (picks("Salim", "soonest"), "Granite picked Salim, but its reason was not true"),
        (lambda _q: '{"pick": "T9", "because": ["nearest"]}', "not one of the options"),
        (lambda _q: "Salim, I think", "not one of the options"),
        (lambda _q: (_ for _ in ()).throw(TimeoutError("timed out")), "did not answer within 20 seconds"),
        (lambda _q: (_ for _ in ()).throw(ConnectionError("refused")), "could not be asked"),
    ],
)
def test_an_answer_that_cannot_be_used_falls_back_to_the_rules_and_says_so(model_world, answer, note):
    _app, client, _live, _rec, _m = model_world(answer)
    owner(client, "1")
    ball(client, "mechanic_no")
    c = changed(client, 1)
    assert c["after"] == "Iqbal, today" and c["by"] == "the fixed rules"
    assert note in c["note"] and c["note"].endswith("so the fixed rules chose.")


def test_one_option_left_asks_no_model(model_world):
    _app, client, _live, _rec, m = model_world(picks("Iqbal", "soonest"))
    owner(client, "1")
    ball(client, "part_out_of_stock")  # the visit is today: only Chakan has it in time
    c = changed(client, 1)
    assert (
        c["by"] == "nobody, only one option is left" and c["after"].startswith(SHOP[CHAKAN]) and m.asked == []
    )


def test_while_the_model_chooses_the_screen_says_so_and_nobody_is_booked(model_world):
    go = threading.Event()

    def slow(q):
        assert go.wait(5)
        return picks("Iqbal", "soonest")(q)

    app, client, _live, _rec, m = model_world(slow)
    brain = app.state.brain
    owner(client, "1")
    ball(client, "mechanic_no")
    end = time.time() + 5
    while not m.asked and time.time() < end:
        time.sleep(0.01)
    c = plan(client)["changes"][0]
    assert c["choosing"] and c["by"] is None and len(c["options"]) == 2
    assert now(client)["Mechanic"] == ("nobody yet", "looking for a mechanic")
    with brain.lock:
        brain.agent.tick()
    cid = brain.store.open_case(DEMO)["id"]
    assert not [j for j in brain.desk.jobs(cid) if j["status"] == "sent"]
    assert "still choosing" in ball(client, "mechanic_no", 409)["detail"]
    assert "still choosing" in ball(client, "part_out_of_stock", 409)["detail"]
    go.set()
    assert changed(client, 1)["after"] == "Iqbal, today"
    assert len(m.asked) == 1, "the worker and the re-plan's own thread do not both choose"


def test_the_demo_stopped_while_the_model_chooses_changes_nothing(model_world):
    go = threading.Event()

    def slow(q):
        assert go.wait(5)
        return picks("Iqbal", "soonest")(q)

    app, client, live, _rec, m = model_world(slow)
    brain = app.state.brain
    owner(client, "1")
    cid = brain.store.open_case(DEMO)["id"]
    ball(client, "mechanic_no")
    end = time.time() + 5
    while not m.asked and time.time() < end:
        time.sleep(0.01)
    live._close_demo_repairs(DEMO)
    go.set()
    time.sleep(0.3)
    assert plan(client)["changes"] == [] and brain.store.case(cid)["closed"]
    assert not [j for j in brain.desk.jobs(cid) if j["technician"] == "T4"]


def test_the_alarm_turn_does_not_ask_the_owner_twice(model_world):
    _app, client, live, _rec, m = model_world(picks("Iqbal", "soonest"))
    before = len(to_owner(live))
    owner(client, "1")
    ball(client, "part_out_of_stock")
    changed(client, 1)
    time.sleep(0.3)
    for tools in m.turns:
        assert not {"ask_owner", "ask_owner_visit", "book_job"} & set(tools)
    bodies = to_owner(live)[before:]
    assert not any("Loom 1" in b or "30206" in b for b in bodies), bodies


# ---------------------------------------------------------------------------------------------- the reasons


def test_a_reason_must_be_true_and_tell_the_options_apart():
    a = {"day": "2026-12-23", "km": 9.0, "rating": 4.4, "fixed_here": False}
    b = {"day": "2026-12-24", "km": 6.5, "rating": 4.2, "fixed_here": False}
    both = [a, b]
    assert replan.is_true("mechanic", "soonest", a, both) and not replan.is_true(
        "mechanic", "soonest", b, both
    )
    assert replan.is_true("mechanic", "nearest", b, both) and replan.is_true(
        "mechanic", "best_rated", a, both
    )
    assert not replan.is_true("mechanic", "fixed_here", a, both)
    same = [a, {**b, "day": a["day"]}]
    assert not replan.is_true("mechanic", "soonest", a, same), "true of everybody is no reason"
    assert replan.rules_because("mechanic", same[1], same) == ["nearest"]
    assert replan.rules_because("mechanic", a, both) == ["soonest"]


def test_the_wait_can_be_set(monkeypatch):
    monkeypatch.setenv("DHADKAN_REPLAN_WAIT_S", "7")
    assert replan.wait_s() == 7
    monkeypatch.setenv("DHADKAN_REPLAN_WAIT_S", "soon")
    assert replan.wait_s() == 20


def test_the_short_question_is_one_bounded_call():
    seen = {}

    def create(**kw):
        seen.update(kw)
        return "answer"

    client = NS(messages=NS(create=create))
    assert llm.pick(client, "granite", "s", "{}", {"type": "object"}, 5) == "answer"
    assert seen["timeout"] == 5 and seen["max_tokens"] <= 200 and seen["tools"] == []


def test_llm_check_times_the_two_choices_of_the_demo():
    lines = replan.check(StandIn(picks("Iqbal", "soonest")), times=1)
    assert len(lines) == 2 and lines[0].endswith("Iqbal can come soonest (today).")
    assert "could not be asked" in lines[1], "a stand-in that fails is reported, not hidden"
