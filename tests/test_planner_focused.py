"""Focused turns (server/planner/agent.FOCUS_TOOLS), the shape a local Granite gets: every scenario still passes with
DHADKAN_FOCUSED=1 on the scripted mock, an alarm offers only the deciding tools with code's shortlist, and a live run
plays the misbehaviour scenarios on the scripted policy, counted apart. No network."""

import copy
import json
import tempfile
from pathlib import Path

import pytest

from server.planner import evaluate as ev
from server.planner import llm
from server.planner.agent import FOCUS_TOOLS


@pytest.fixture
def focused(monkeypatch):
    monkeypatch.setenv("DHADKAN_FOCUSED", "1")


@pytest.mark.parametrize("sc", ev.SCENARIOS, ids=[s["name"] for s in ev.SCENARIOS])
def test_scenario_focused(sc, focused):
    r = ev.run_one(sc, live=False)
    assert r["error"] is None, r["error"]
    assert r["ok"], r["note"]
    assert r["gate_violations"] == 0 and r["audit_ok"]


class Spy(ev.PolicyLLM):
    def __init__(self) -> None:
        super().__init__("good")
        self.seen: list[dict] = []

    def _create(self, **kw):
        self.seen.append(copy.deepcopy({k: kw[k] for k in ("messages", "tools")}))
        return super()._create(**kw)


def test_alarm_turn_is_small_and_offers_only_the_deciding_tools(focused):
    spy = Spy()
    with tempfile.TemporaryDirectory() as d:
        w = ev.World(Path(d), spy)
        w.alarm()
        first = spy.seen[0]
        assert {t["name"] for t in first["tools"]} == set(FOCUS_TOOLS["decide"])
        ctx = json.loads(first["messages"][0]["content"])
        opts = ctx["next_step"]["suggested_options"]
        assert [o["means"] for o in opts] == ["approve_booking", "later"] and opts[0]["technician"]
        assert "partner_agents" not in ctx and len(ctx["knowledge"]) <= 2
        size = len(json.dumps(first, ensure_ascii=False, default=str))
        assert size < 14000, size  # was ~25,000 characters with every tool offered
        q = w.asks()
        assert len(q) == 1 and q[0]["options"][0]["day"] == opts[0]["day"]
        w.store.db.close()
        w.base.db.close()


def test_live_run_counts_scripted_misbehaviour_apart(monkeypatch):
    class Local(ev.PolicyLLM):
        provider = "ollama"

    monkeypatch.setattr(llm, "make_client", lambda: Local("good"))
    picked = [s for s in ev.SCENARIOS if s["name"] in ("alarm_hi", "invented_price", "llm_unreachable")]
    rows = [ev.run_one(s, live=True) for s in picked]
    by = {r["scenario"]: r for r in rows}
    assert by["invented_price"]["scripted"] and by["invented_price"]["ok"]
    assert by["alarm_hi"]["mode"] == "live" and by["alarm_hi"]["ok"]
    assert by["llm_unreachable"]["ok"]  # the outage reaches the live client too
    s = ev.summarise(rows)
    assert s["granite_passed"] == "2 of 2" and s["scripted_passed"] == "1 of 1"


class GraniteLike:
    """A stand-in for a small local model on focused turns: it uses only the tools it is offered, takes the
    shortcut tools, sends one message, and answers a Hindi-in-Roman chat in Devanagari until asked to rewrite.
    """

    provider = "ollama"

    def __init__(self) -> None:
        from types import SimpleNamespace as NS

        self.NS = NS
        self.messages = NS(create=self._create)
        self.n = 0

    def _block(self, name, inp):
        self.n += 1
        return self.NS(type="tool_use", id=f"g{self.n}", name=name, input=inp)

    def _say(self, text):
        return self.NS(stop_reason="end_turn", content=[self.NS(type="text", text=text)],
                       usage=self.NS(input_tokens=100, output_tokens=20))  # fmt: skip

    def _create(self, **kw):
        msgs, tools = kw["messages"], {t["name"] for t in kw["tools"]}
        if isinstance(msgs[-1]["content"], str) and msgs[-1]["content"].startswith("Rewrite"):
            return self._say("Flour mill 1 theek chal rahi hai, main nazar rakh raha hoon.")
        ctx = json.loads(msgs[0]["content"])
        nxt, cid = ctx.get("next_step") or {}, (ctx.get("case") or {}).get("id")
        if len(msgs) > 1:  # it already acted this turn
            alts = ctx["applied_by_code"].get("part_alternatives") or []
            return self._say(f"{alts[0]['part']} in stock." if alts else "Done.")
        if tools <= {"search_knowledge", "recall"}:  # a chat: it answers without looking anything up
            return self._say("फ्लोर मिल 1 ठीक चल रही है।")
        if "book_job" in tools:
            use = [
                self._block("book_job", {"case_id": cid, "technician": nxt["technician"], "day": nxt["day"]})
            ]
        elif "ask_owner_visit" in tools and not nxt.get("weak_evidence"):
            use = [self._block("ask_owner_visit", {"case_id": cid, "question": "Mistri bulaun?"})]
        elif "request_rerecord" in tools and nxt.get("weak_evidence"):
            use = [self._block("request_rerecord", {"case_id": cid, "reason": "unsure", "when": "now"})]
        elif "tell_owner" in tools and cid and "ask_owner" not in tools:
            use = [
                self._block(
                    "tell_owner",
                    {"case_id": cid, "text": "Abhi mistri ki zarurat nahi, main nazar rakhunga."},
                )
            ]
        else:
            return self._say("Theek hai.")
        return self.NS(stop_reason="tool_use", content=use, usage=self.NS(input_tokens=100, output_tokens=20))


@pytest.mark.parametrize("name", ["alarm_hi_latn", "approve_then_book", "mechanic_declines_on_whatsapp",
                                  "measurement_comes_back_normal", "rerecord_expires", "part_out_of_stock",
                                  "restart_mid_turn", "reply_hi_latn_granite"])  # fmt: skip
def test_small_model_on_focused_turns(name, monkeypatch):
    monkeypatch.setattr(llm, "make_client", GraniteLike)
    sc = next(s for s in ev.SCENARIOS if s["name"] == name)
    r = ev.run_one(sc, live=True)
    assert r["error"] is None, r["error"]
    assert r["ok"], (r["note"], r.get("turns_detail"))
    assert r["gate_violations"] == 0


class EnglishFirst(GraniteLike):
    """Writes the visit question in English; `stubborn` keeps doing so after being told."""

    stubborn = False

    def _create(self, **kw):
        out = super()._create(**kw)
        told = any("again with the question" in str(m["content"]) for m in kw["messages"][1:])
        for b in out.content:
            if getattr(b, "name", "") == "ask_owner_visit" and (self.stubborn or not told):
                b.input = {**b.input, "question": "Shall I call a mechanic?"}
        return out


class EnglishAlways(EnglishFirst):
    stubborn = True


@pytest.mark.parametrize("client", [EnglishFirst, EnglishAlways])
@pytest.mark.parametrize("lang", ["hi_latn", "ta"])
def test_visit_question_reaches_the_owner_in_their_language(client, lang, monkeypatch):
    from server.owner_agent import detect_lang

    monkeypatch.setattr(llm, "make_client", client)
    sc = next(s for s in ev.SCENARIOS if s["name"] == f"alarm_{lang}")
    r = ev.run_one(sc, live=True)
    assert r["ok"], (r["note"], r.get("turns_detail"))
    assert r["owner_messages"] >= 1 and r["language_ok"] == r["owner_messages"]
    assert detect_lang("Shall I call a mechanic?") == "en"


@pytest.mark.parametrize(
    "text,lang,bad",
    [
        ("नमस्कार स्वागत होतो! Flour mill 1 ની સ્થિતિ normal છે.", "gu", True),
        ("Flour mill 1 ની સ્થિતિ normal છે. હું ધ્યાન રાખું છું.", "gu", False),
        ("Flour mill 1 is running normally and I am watching it.", "hi_latn", True),
        ("Flour mill 1 ki halat normal hai, main nazar rakh raha hoon.", "hi_latn", False),
        ("Flour mill 1 की हालत normal है। मैं नज़र रख रहा हूँ।", "hi", False),
        ("ठीक ठीक ठीक ठीक ठीक ठीक ठीक ठीक है", "hi", True),
    ],
)
def test_garbled_granite_replies_fall_back_to_the_template(text, lang, bad):
    from server.planner.agent import reply_quality

    assert bool(reply_quality(text, lang)) is bad
