"""Demo mode's Language box decides the language of EVERY WhatsApp message to the judge's number: the alert, the
planner's reply, the stage messages, the "update", the reminder, the "later", the booking confirmation, the dealer
and mechanic jobs (in the demo every role is the judge's phone), the repair-done recording ask, the verify result
and the status reply. Checked for all 31 owner languages by script: a Kannada pick must never come out in
Hinglish (the bug of 8 Dec), Bengali or Marathi. Nothing is sent (dry run / recorder)."""

import re

import pytest
import yaml

from server import diagnosis, owner_agent, regional
from server.config import ROOT
from server.factory import flow as flow_mod
from tests.conftest import ims_world, needs_ims

JUDGE = "+919742300000"
MID = "A-G1"

# Unicode blocks of the owner scripts
BLOCKS = {
    "dev": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "pa": (0x0A00, 0x0A7F), "gu": (0x0A80, 0x0AFF),
    "or": (0x0B00, 0x0B7F), "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F), "kn": (0x0C80, 0x0CFF),
    "ml": (0x0D00, 0x0D7F), "arab": (0x0600, 0x06FF), "mtei": (0xABC0, 0xABFF), "olck": (0x1C50, 0x1C7F),
}  # fmt: skip
SCRIPT = {
    "en": "latin", "hi_latn": "latin", "kha": "latin", "lus": "latin",
    "hi": "dev", "mr": "dev", "ne": "dev", "brx": "dev", "doi": "dev", "kok": "dev", "mai": "dev", "sa": "dev",
    "bho": "dev", "raj": "dev", "hne": "dev", "bgc": "dev",
    "bn": "bn", "as": "bn", "pa": "pa", "gu": "gu", "or": "or", "ta": "ta", "te": "te", "kn": "kn", "tcy": "kn",
    "ml": "ml", "ur": "arab", "ks": "arab", "sd": "arab", "mni": "mtei", "sat": "olck",
}  # fmt: skip
# words that only a Hinglish message has: what Yojan got instead of Kannada
HINGLISH = re.compile(r"\b(kharabi|pehchan|theek|yaad|dilayenge|bulao|shukriya|bhejein|karein|rakhein|maalik|"
                      r"baaki|awaaz|aawaz|abhi|nahi|dikhana|poori|bula rahe)\b", re.I)  # fmt: skip


def scripts_in(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for ch in text:
        o = ord(ch)
        if o in (0x0964, 0x0965):  # the danda ends sentences in Bengali, Gurmukhi and Odia too
            continue
        sc = next((k for k, (a, b) in BLOCKS.items() if a <= o <= b), None)
        if sc:
            out[sc] = out.get(sc, 0) + 1
    return out


def allowed(lang: str) -> set[str]:
    """The language's script, and the scripts of its fallback chain (a 'frame' language such as Santali takes the
    fault names it has no draft for from Hindi, see server/regional_langs.yaml)."""
    chain = regional.chain(lang) if lang in regional.codes() else []
    return {SCRIPT[x] for x in (lang, *chain) if SCRIPT.get(x) not in (None, "latin")}


def wrong_language(text: str, lang: str) -> str | None:
    """Why `text` is not a message in `lang`, or None."""
    if lang == "hi_latn":
        return None
    if HINGLISH.search(text):
        return f"Hinglish words in a {lang} message: {HINGLISH.findall(text)}"
    got = scripts_in(text)
    other = set(got) - allowed(lang)
    if other:
        return f"{sorted(other)} letters in a {lang} message"
    want = SCRIPT[lang]
    if want != "latin" and got.get(want, 0) < 5:
        return f"no {want} text in a {lang} message"
    return None


def test_the_language_list_is_31_and_every_one_has_a_script():
    assert len(diagnosis.LANGS) == 31
    assert set(diagnosis.LANGS) == set(SCRIPT)


@pytest.mark.parametrize("lang", diagnosis.LANGS)
def test_every_flow_line_exists_in_every_language_with_the_same_placeholders(lang):
    en = flow_mod.FLOW_TEXT["en"]
    mine = flow_mod.FLOW_TEXT[lang]
    assert set(mine) == set(en), lang
    for key, text in en.items():
        assert set(re.findall(r"{\w+}", mine[key])) == set(re.findall(r"{\w+}", text)), (lang, key)
        assert wrong_language(mine[key], lang) is None, (lang, key)
    assert re.search(r"\b1\b.*\b2\b.*\b3\b", mine["options"]), lang
    assert "'done'" in mine["mech_ok"]  # the mechanic's reply word stays the one the flow understands


@pytest.mark.parametrize("lang", diagnosis.LANGS)
def test_the_owner_agent_answers_in_every_language(lang):
    for key, table in owner_agent.T.items():
        assert lang in table, (key, lang)
        assert set(re.findall(r"{\w+}", table[lang])) == set(re.findall(r"{\w+}", table["en"])), (key, lang)
    extra = yaml.safe_load((ROOT / "server" / "agent_reply_langs.yaml").read_text(encoding="utf-8"))
    for key, text in (extra.get(lang) or {}).items():
        assert wrong_language(text, lang) is None, (lang, key)


@pytest.fixture(scope="module")
def demo_kn(tmp_path_factory):
    """Demo mode run to the end with Kannada picked and a judge's number typed (as on Yojan's screen)."""
    mp = pytest.MonkeyPatch()
    d = tmp_path_factory.mktemp("demo_kn")
    mp.setenv("OWNER_PHONE", "whatsapp:+919876500007")
    w = ims_world(d, mp, to=JUDGE, lang="kn")
    yield w
    mp.undo()


def judge_texts(live, rec) -> list[str]:
    digits = JUDGE.lstrip("+")
    rows = live.c.db.execute("SELECT phone, text FROM wa_log WHERE direction='out'").fetchall()
    flow = [r["text"] for r in rows if digits in "".join(ch for ch in (r["phone"] or "") if ch.isdigit())]
    alerts = [s["text"] for s in rec.sent if digits in "".join(ch for ch in s["to"] if ch.isdigit())]
    return flow + alerts


@needs_ims
def test_kannada_demo_sends_only_kannada_to_the_judge(demo_kn):
    _, _, live, rec = demo_kn
    texts = judge_texts(live, rec)
    assert texts, "nothing reached the judge's number"
    bad = [(t[:90], why) for t in texts if (why := wrong_language(t, "kn"))]
    assert not bad, bad
    assert all(s["lang"] == "kn" for s in rec.sent if JUDGE.lstrip("+") in s["to"].replace("+", ""))


@needs_ims
@pytest.mark.parametrize(("picked", "card"), [("mr", "mr"), ("en", "en"), ("kn", "hi"), ("hi_latn", "hi")])
def test_the_yes_no_card_on_the_screen_is_in_the_picked_language_too(demo_kn, monkeypatch, picked, card):
    """23 Dec: with Marathi picked, the messages were Marathi and the card on the screen was Hindi."""
    from server import agent

    c = demo_kn[2].c
    assert c.card_lang == {MID: "kn"}, "Demo mode sets it"
    monkeypatch.setitem(c.card_lang, MID, picked)
    c.db.execute("DELETE FROM messages")
    out = agent.Tools(c, "t", "live").draft_owner_alert(MID, "rising", "Tuesday")
    assert out["language"] == card
    assert {"mr": "मंगळवारी", "en": "on Tuesday", "hi": "मंगलवार"}[card] in out["text"]


def every_follow_up(live, lang: str) -> list[str]:
    """Every message the flow can send about the demo machine, in the language Demo mode picked."""
    f = live.flow
    live.alerts.lang_override[MID] = lang
    f.reset()
    texts = [f.template(MID, role, st) for st in flow_mod.ORDER for role in sorted(flow_mod.ROLES_FOR[st])]
    texts.append(f.template(MID, "owner", "repair_soon"))
    f.send(MID, "owner", texts[-1], stage="repair_soon", by="template")  # the open decision
    owner = f.contact("owner", MID)["phone"]
    f.inbound(owner, "3")  # details
    f.inbound(owner, "2")  # later
    f.inbound(owner, "1")  # book: owner confirmation, dealer job, mechanic job
    f.inbound(owner, "1")  # mechanic or dealer accepts
    f.inbound(owner, "1")
    f.inbound(owner, "done")  # repair done -> recording ask
    f.inbound(owner, None, audio=b"\0" * 64)  # the recording -> verify result
    f.inbound(owner, "hello")  # anything else -> the current alert or status
    with f.lock:
        f.live.c.db.execute("UPDATE wa_threads SET ts=0, answered=0, reminded=0 WHERE expects='decision'")
        f.live.c.db.commit()
    f.tick()  # the reminder
    texts += [r["text"] for r in f.timeline(MID) if r["direction"] == "out"]
    return texts


@needs_ims
@pytest.mark.parametrize("lang", diagnosis.LANGS)
def test_every_follow_up_goes_out_in_the_demo_language(demo_kn, lang, monkeypatch):
    from server import whatsapp

    monkeypatch.setattr(whatsapp, "send", lambda to, text: {"sid": None, "status": "dry_run"})
    _, _, live, _ = demo_kn
    try:
        texts = every_follow_up(live, lang)
    finally:
        live.alerts.lang_override[MID] = "kn"
    kinds = {r["kind"] for r in live.flow.timeline(MID) if r["direction"] == "out"}
    assert {"details", "flow", "reminder", "current"} <= kinds, kinds  # every follow-up path ran
    bad = [(t[:80], why) for t in texts if (why := wrong_language(t, lang))]
    assert not bad, (lang, bad)


@needs_ims
def test_a_slow_voice_note_never_holds_up_the_alert(demo_kn, monkeypatch):
    """8 Dec: with the big natural voice loading, the alert text and the before/now image waited for the voice and
    only the flow's message reached the judge. Now the alert goes at once and the voice note follows."""
    import threading
    import time

    from server import owner_alerts

    _, _, live, rec = demo_kn
    a = live.alerts
    gate = threading.Event()

    def slow_voice(template, mid, lang, text):
        gate.wait(5)
        return [{"path": "voice.ogg", "mime": "audio/ogg", "caption": "", "voice": True}]

    monkeypatch.setattr(owner_alerts, "VOICE_WAIT_S", 0.05)
    monkeypatch.setattr(a, "voice_media", slow_voice)
    monkeypatch.setattr(
        a, "media", lambda mid: [{"path": "spec.png", "mime": "image/png", "caption": "before | now"}]
    )
    before = len(rec.sent)
    t0 = time.monotonic()
    got = a.send_for(MID, to=JUDGE, lang="kn")
    assert time.monotonic() - t0 < 2 and got["status"] not in ("held", "digest")
    a.notifier.retry()
    first = rec.sent[before:]
    assert first and first[0]["media"] == ["image/png"] and not wrong_language(first[0]["text"], "kn")
    gate.set()
    for _ in range(50):
        a.notifier.retry()
        if any("audio/ogg" in s["media"] for s in rec.sent[before:]):
            break
        time.sleep(0.05)
    voice = [s for s in rec.sent[before:] if "audio/ogg" in s["media"]]
    assert voice and voice[0]["to"] == first[0]["to"]
