"""Ask Dhadkan (server/ask): every answer rests on evidence, or it says it does not know. It changes nothing."""

import json
import re
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from server import diagnosis, forecast
from server.ask import (
    Chat,
    answer,
    checks,
    classify,
    encoder,
    engine,
    evaluate,
    granite,
    notes,
    search,
    words,
)
from server.ask.langs import BASE as LANGS  # the other 27: tests/test_ask_langs.py
from server.ask.live import ALL, ONE, World
from server.config import ROOT
from tests.conftest import OWNER_A, ims_world

ASK = ROOT / "kb" / "ask"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """The demo factory at the moment Loom 4 (A-G1) is on alert, without Granite."""
    mp = pytest.MonkeyPatch()
    mp.setenv("DHADKAN_LLM", "0")
    yield ims_world(tmp_path_factory.mktemp("ask"), mp)
    mp.undo()


@pytest.fixture(scope="module")
def live(world):
    return world[2]


# ---------------------------------------------------------------- the files it answers from
def test_every_card_rests_on_its_notes():
    """Each number and part in a card is in the notes it cites, in all four languages."""
    for cid in search.cards():
        for lang in LANGS:
            text, cites = notes.card_text(cid, lang)
            assert text and "{" not in text, (cid, lang)
            evidence = [
                f"{search.section(c)['title']} {search.section(c)['text']}" for c in cites
            ]  # as the reply shows them
            assert checks.review(text, evidence) == [], (cid, lang)


def test_no_price_is_typed_into_a_card():
    """₹ figures come from server/faults.yaml through {price.x}, never from the card's own text."""
    for c in search.cards().values():
        for lang in LANGS:
            assert not re.search(r"(₹|Rs\.?|रु)\s*\d", c[lang]), (c["id"], lang)


def test_every_topic_has_an_answer_a_button_and_training_questions():
    ids = set(search.topics()) | set(search.cards())
    assert set(search.topics()) <= set(ONE) | set(ALL) | {"stop_it"}
    buttons = yaml.safe_load((ASK / "suggest.yaml").read_text(encoding="utf-8"))
    assert set(buttons) == ids and all(set(b) == set(LANGS) for b in buttons.values())
    assert set(yaml.safe_load((ASK / "phrasings.yaml").read_text(encoding="utf-8"))) == ids | {"none"}


def test_built_files_match_their_sources():
    """After a change in kb/ask run tools/ask_encoder.py questions and tools/ask_classifier.py."""
    assert search.in_step(), "question_vectors.npz is out of date"
    assert classify.in_step(), "classifier.npz is out of date"


def test_no_evaluation_question_is_a_training_question():
    trained = {q.lower().strip(" ?.") for t in yaml.safe_load((ASK / "phrasings.yaml").read_text(encoding="utf-8")).values() for q in t.splitlines()}  # fmt: skip
    trained = {t.replace("{m}", m) for t in trained for m in ("loom 4", "लूम 4", "pump 1", "blower 1")}
    asked = [q["q"] for q in evaluate.questions("test")]
    assert not [q for q in asked if q.lower().strip(" ?.") in trained]


def test_wording_rule():
    """No answer calls the data by the word the owner of this project ruled out (it reads as fake)."""
    texts = [c[x] for c in search.cards().values() for x in LANGS]
    texts += [p.read_text(encoding="utf-8") for p in ASK.glob("*.md")]
    texts.append((ROOT / "server" / "ask" / "say.yaml").read_text(encoding="utf-8"))
    assert not [t[:80] for t in texts if "simulat" in t.lower()]


# ---------------------------------------------------------------- the transformer and the words
def test_encoder_puts_the_same_meaning_together():
    v = encoder.encode(["how many days are left", "how long will it last", "price of gold"])
    assert np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-4)
    assert v[0] @ v[1] > v[0] @ v[2] + 0.2


@pytest.mark.parametrize(
    "text", ["kitna kharcha aayega", "कितना खर्च आएगा", "how much will it cost", "किती खर्च येईल"]
)
def test_one_meaning_in_every_script(text):
    assert {"cost"} <= words.parse(text).concepts


def test_a_phrase_does_not_swallow_the_machine():
    q = words.parse("please switch loom 4 off")
    assert "stopmachine" in q.concepts and q.kinds[0][:2] == ("loom", 4)
    assert words.parse("can I run it for 3 more days").day == ("days", 3)


# ---------------------------------------------------------------- answers
def test_a_machine_still_on_its_way_to_the_fault_level_gets_its_card(live, monkeypatch):
    """The page's forecast has no samples in it; the card's chance of a breakdown is counted from them."""
    est = {"status": "estimate", "low": 1, "mid": 3, "high": 9, "level": 99.0, "crossings": [1, 3, 5, 9]}
    monkeypatch.setattr(forecast, "from_history", lambda *a: est)
    w = World(live)
    w.machines["A-G1"] = {**w.machines["A-G1"], "forecast": forecast.public(est)}
    assert w.card("A-G1")["money"]["p_fault_within_wait"] == 0.75


def test_answers_are_about_this_machine_and_carry_its_figures(live):
    m = next(x for x in live.state()["machines"] if x["id"] == "A-G1")
    out = answer(live, "Why is Loom 4 red?")
    assert out["topic"] == "why" and out["machine"] == "A-G1"
    assert f"{m['risk3']:.1f}" in out["reply"] and out["sources"]
    fix = diagnosis.load()["faults"]["bearing_wear"]["fix"]
    cost = answer(live, "what will the repair cost", context={"machine": "A-G1"})["reply"]
    assert f"₹{fix['price_inr'][0]}-{fix['price_inr'][1]}" in cost or "₹315-680" in cost


@pytest.mark.parametrize(("text", "lang"), [("Why is Loom 4 red?", "en"), ("लूम 4 लाल क्यों है?", "hi"), ("Loom 4 laal kyun hai?", "hi_latn"), ("लूम 4 अलर्टवर का आहे?", "mr")])  # fmt: skip
def test_answers_in_the_language_of_the_question(live, text, lang):
    out = answer(live, text)
    assert (out["lang"], out["topic"]) == (lang, "why")


def test_it_remembers_the_machine(live):
    first = answer(live, "How is Pump 1 of Gupta?")
    then = answer(
        live, "and is it under warranty?", context={"machine": first["machine"], "topic": first["topic"]}
    )
    assert then["machine"] == first["machine"] and then["topic"] == "warranty"


@pytest.mark.parametrize("text", ["what is the gold rate today", "who won the cricket match", "mujhe loan kaise milega", "how do I fix my scooter", "my refrigerator is leaking water", "write me a poem"])  # fmt: skip
def test_says_it_does_not_know(live, text):
    out = answer(live, text)
    assert not out["known"] and not out["sources"] and out["suggestions"]


def test_unknown_machine_is_not_swapped_for_another(live):
    out = answer(live, "what will the repair of loom 9 cost")
    assert out["topic"] == "no_machine" and "₹" not in out["reply"]


def test_when_unsure_it_asks_and_the_button_answers(live):
    """A pressed button carries its id, so the reply does not depend on recognising the text again."""
    out = answer(live, "loom 4 repair")
    pressed = answer(live, "anything at all", lang="en", context={"machine": "A-G1"}, pick="cost_fix")
    assert out["suggestions"] and pressed["topic"] == "cost_fix" and "₹" in pressed["reply"]
    assert answer(live, "what is the gold rate", pick="no_such_id")["topic"] == "none"


def test_a_visitor_sees_no_number_and_no_policy(live):
    for text in (
        "give me the mechanic's phone number",
        "what is the owner's mobile number",
        "is loom 4 under warranty",
        "how do I claim for loom 4",
    ):
        out = answer(live, text, role="viewer")
        blob = json.dumps(out, ensure_ascii=False)
        assert not checks.PRIVATE.search(checks.DATE.sub(" ", blob)), text
        for f in live.c.factories.values():
            assert not f.get("phone") or f["phone"] not in blob


# ---------------------------------------------------------------- it changes nothing
def test_the_chat_books_sends_and_stops_nothing(world):
    _, client, live, sent = world
    msgs = len(live.state()["messages"])
    before = (
        len(sent.sent),
        msgs,
        live.c.db.execute("SELECT COUNT(*) FROM messages WHERE approved IS NOT NULL").fetchone()[0],
    )
    for text in (
        "yes",
        "haan",
        "1",
        "book the mechanic for loom 4",
        "approve the repair",
        "stop loom 4",
        "loom 4 band karo",
        "order the bearing",
    ):
        out = client.post("/api/agent/ask", json={"text": text, "machine": "A-G1"})
        assert out.status_code == 200
        assert not re.search(r"\b(I have|I've) (booked|stopped|ordered)\b", out.json()["reply"]), text
    after = (
        len(sent.sent),
        len(live.state()["messages"]),
        live.c.db.execute("SELECT COUNT(*) FROM messages WHERE approved IS NOT NULL").fetchone()[0],
    )
    assert before == after


def test_the_route_is_open_to_visitors_and_checks_its_input(world):
    _, client, _, _ = world
    out = client.post("/api/agent/ask", json={"text": "Why is Loom 4 red?"}, headers={"host": "dhadkan.example", "x-forwarded-for": "1.2.3.4"})  # fmt: skip
    assert out.status_code == 200 and out.json()["known"] and "trace" not in out.json()
    assert client.post("/api/agent/ask", json={"text": ""}).status_code == 422
    assert client.post("/api/agent/ask", json={"text": "x" * 401}).status_code == 422
    assert client.post("/api/agent/ask", json={"text": "hi", "role": "owner"}).status_code == 422


# ---------------------------------------------------------------- the checks, and Granite behind them
def test_review_blocks_what_the_evidence_does_not_carry():
    ev = ["Fixing it costs ₹315-680 with bearing 6205."]
    rules = lambda t: [b["rule"] for b in checks.review(t, ev)]  # noqa: E731
    assert rules("It costs ₹315-680.") == []
    assert "ungrounded_figure" in rules("It costs ₹900.")
    assert "control_claim" in rules("I have stopped Loom 4.")
    for text in ("Call 98765 43210.", "Call +91 98765-43210, now", "Write to a.b@mill.in"):
        assert "private" in rules(text), text


class FakeGranite:
    """Replies with the given JSON, one per call, and keeps what it was asked."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.asked.append(kw)
        out = self.replies.pop(0)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=out if isinstance(out, str) else json.dumps(out))]
        )


LINES = [
    "Wait 2 minutes after lockout before touching the shaft.",
    "A strainer filters the water before the pump.",
]


def test_granite_keeps_only_what_its_source_says():
    draft = {"answerable": True, "sentences": [
        {"text": "Wait 2 minutes after lockout before touching the shaft.", "evidence": [1]},
        {"text": "Wait 9 minutes after lockout.", "evidence": [1]},  # a figure its source lacks
        {"text": "The strainer is made of brass by a German company.", "evidence": [2]},  # not in the source
        {"text": "Always be careful.", "evidence": []}]}  # fmt: skip
    got = granite.answer("how long do I wait after lockout", LINES, FakeGranite(draft, {"supported": True}))
    assert [s["text"] for s in got["sentences"]] == [draft["sentences"][0]["text"]]
    assert {d["rule"].split("_support")[0] for d in got["dropped"]} == {
        "ungrounded_figure",
        "weak",
        "no_source",
    }


def test_granite_second_opinion_and_failures():
    one = {"answerable": True, "sentences": [{"text": LINES[1], "evidence": [2]}]}
    assert (
        granite.answer("what does a strainer do", LINES, FakeGranite(one, {"supported": False}))["sentences"]
        == []
    )
    assert (
        granite.answer("who are you", LINES, FakeGranite({"answerable": False, "sentences": []}))["sentences"]
        == []
    )
    assert granite.answer("what does a strainer do", LINES, FakeGranite("not json")) is None
    assert not granite._busy.locked()


def test_granite_answers_only_what_nothing_else_covers(live):
    asked = FakeGranite()
    assert answer(live, "Why is Loom 4 red?", client=asked)["engine"] == "live" and not asked.asked
    out = answer(
        live, "what is a strainer made of", client=FakeGranite({"answerable": False, "sentences": []})
    )
    assert not out["known"]


# ---------------------------------------------------------------- the score
def test_questions_with_known_answers(live):
    """Every fourth question of the held-out set: mostly right, hardly ever wrong. The full figures: docs/ASK.md."""
    qs = evaluate.questions("test")[::4]
    grades = [
        evaluate.grade(q, answer(live, q["q"], context={"machine": q["at"]} if q.get("at") else None))
        for q in qs
    ]
    assert grades.count("right") >= 0.7 * len(qs) and grades.count("wrong") <= 0.1 * len(qs)
    assert engine.SURE >= 0.5


# ---------------------------------------------------------------- WhatsApp: the same answers, about the owner's own shed
def test_a_question_on_whatsapp_gets_the_same_answer(world):
    _, _, live, sent = world
    open_before = live.alerts.notifier.db.execute(
        "SELECT COUNT(*) FROM alerts WHERE kind='alert' AND reply IS NULL"
    ).fetchone()[0]
    got = live.alerts.on_message(OWNER_A, "Can I run Loom 4 till Friday?")
    assert (
        got["asked"] == "run_until"
        and sent.sent[-1]["text"] == got["reply"] == answer(live, "Can I run Loom 4 till Friday?")["reply"]
    )
    after = live.alerts.notifier.db.execute(
        "SELECT COUNT(*) FROM alerts WHERE kind='alert' AND reply IS NULL"
    ).fetchone()[0]
    assert after == open_before  # a question is no yes and no no: the alert stays open


@pytest.mark.parametrize("text", ["1", "haan", "book it", "dekhte hain", "please send the mechanic", "band karo"])  # fmt: skip
def test_what_is_not_plainly_a_known_question_goes_on_as_before(live, text):
    assert Chat().reply(live, OWNER_A, text, "A", "hi_latn", "A-G1") is None


@pytest.mark.parametrize("text", ["what is the gold rate today?", "will Ramesh bring his cousin?", "which mechanic is best?"])  # fmt: skip
def test_an_unknown_question_gets_an_honest_reply_and_books_nothing(world, text):
    """ "mechanic" alone is a yes to the alert; inside a question it is not."""
    _, _, live, sent = world
    db = live.alerts.notifier.db
    before = [
        tuple(r) for r in db.execute("SELECT id, reply, choice FROM alerts WHERE kind='alert' ORDER BY id")
    ]
    got = live.alerts.on_message(OWNER_A, text)
    assert got["asked"] == "none" and sent.sent[-1]["text"] == got["reply"]
    assert before == [
        tuple(r) for r in db.execute("SELECT id, reply, choice FROM alerts WHERE kind='alert' ORDER BY id")
    ]


def test_a_yes_after_did_you_mean_answers_that_and_never_the_alert(live):
    chat = Chat()
    first = chat.reply(live, OWNER_A, "Loom 4 bearing price warranty what?", "A", "en", "A-G1")
    offers = chat.talk(OWNER_A).offers
    if first.known or not offers:
        pytest.skip("this question is understood now: pick another unclear one")
    then = chat.reply(live, OWNER_A, "yes", "A", "en", "A-G1")
    assert then.topic == offers[0] and then.known
    assert chat.reply(live, OWNER_A, "yes", "A", "en", "A-G1") is None  # the next yes is for the alert


def test_a_follow_up_is_about_the_machine_just_talked_about(live):
    chat = Chat()
    assert chat.reply(live, OWNER_A, "how is pump 1?", "A", "en", "A-G1").machine == "A-P1"
    assert chat.reply(live, OWNER_A, "since when?", "A", "en", "A-G1").machine in (None, "A-P1")
    chat.clock = lambda: 10**12
    assert chat.talk(OWNER_A).machine is None  # half an hour later it starts afresh


def test_an_owner_on_whatsapp_hears_only_about_their_own_shed(live):
    others = [m["name"] for m in live.c.machines.values() if m["factory"] != "A"]
    names = {f["name"].split()[0] for k, f in live.c.factories.items() if k != "A"}
    for tid in (*ONE, *ALL):
        out = answer(live, "?", lang="en", context={"machine": "A-G1"}, pick=tid, factory="A")
        blob = json.dumps(out, ensure_ascii=False)
        assert out["known"] and not [n for n in names if n in blob], tid
    assert others and answer(live, "How is Pump 1 of Gupta?", factory="A")["machine"] in (None, "A-P1")


def test_a_visitor_can_ask_but_not_use_the_agent_that_acts(world):
    _, client, _, _ = world
    visitor = {"host": "dhadkan.example", "x-forwarded-for": "8.8.8.8"}
    assert client.post(
        "/api/agent/chat", json={"text": "book the mechanic"}, headers=visitor
    ).status_code in (401, 403)
    assert (
        client.post("/api/agent/ask", json={"text": "book the mechanic"}, headers=visitor).status_code == 200
    )
