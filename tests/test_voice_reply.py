"""The owner answers an alert by voice note (server/voice_reply.py, server/stt.py): what a spoken reply means, in
every owner language; the echo back; and that only the owner's confirmation books a visit."""

import hashlib
import hmac
import json
import sys
from string import Formatter

import pytest

from server import diagnosis, folk, regional, stt, voice_reply
from server.voice_reply import understand
from tests.conftest import OWNER_A, ims_world, needs_ims

SPOKEN = [  # (transcript, owner language, intent, when)
    ("haan, kal bulao", "hi_latn", "book", "tomorrow"),
    ("हाँ, कल बुलाओ", "hi", "book", "tomorrow"),
    ("ہاں کل بلاؤ", "hi", "book", "tomorrow"),  # Whisper writes Hindi speech in Urdu script too
    ("ji haan bula lo", "hi_latn", "book", None),
    ("parso bulana", "hi_latn", "book", "day_after"),
    ("abhi mat bulao", "hi_latn", "later", None),  # a "no" next to "call" negates it
    ("bulana nahi hai", "hi_latn", "later", None),
    ("नहीं, बाद में", "hi", "later", None),
    ("kal", "hi_latn", "unclear", "tomorrow"),  # tomorrow what? asked, never guessed
    ("theek hai, baad mein dekhenge", "hi_latn", "unclear", None),  # yes and later together: asked again
    ("machine band karo", "hi_latn", "stop", None),
    ("मशीन बंद हो गई", "hi", "unclear", None),  # news, not an order to stop
    ("mistri kab aayega", "hi_latn", "question", None),
    ("motor mein khat khat ho raha hai", "hi_latn", "sound", None),
    ("warranty ka kya", "hi_latn", "claim", None),
    ("हो, उद्या बोलवा", "mr", "book", "tomorrow"),
    ("ના, પછી", "gu", "later", None),
    ("ஆமா, நாளைக்கு கூப்பிடுங்க", "ta", "book", "tomorrow"),
    ("கூப்பிட வேண்டாம்", "ta", "later", None),
    ("అవును, రేపు పిలవండి", "te", "book", "tomorrow"),
    ("ನಾಳೆ ಕರೆಸಿ", "kn", "book", "tomorrow"),
    ("ಬೇಡ, ಆಮೇಲೆ", "kn", "later", None),
    ("ശരി, നാളെ വിളിക്കൂ", "ml", "book", "tomorrow"),
    ("হ্যাঁ, কাল ডাকুন", "bn", "book", "tomorrow"),
    ("ਹਾਂ ਜੀ ਬੁਲਾਓ", "pa", "book", None),
    ("ନାହିଁ", "or", "later", None),
    ("yes call him tomorrow", "en", "book", "tomorrow"),
    ("don't call, wait", "en", "later", None),
    ("1", "hi", "book", None),  # the typed reply words still count
]


@pytest.mark.parametrize("text,lang,intent,when", SPOKEN)
def test_what_a_spoken_reply_means(text, lang, intent, when):
    got = understand(text, lang)
    assert (got["intent"], got["when"]) == (intent, when), got


def test_marathi_yes_is_not_heard_in_hindi():
    """ "हो" is yes in Marathi and Nepali but a verb in Hindi: only the owner's own language's lists are used."""
    assert understand("हो, बोलवा", "mr")["intent"] == "book"
    assert understand("मशीन फिर से चालू हो गई", "hi")["intent"] != "book"


def test_every_owner_language_has_spoken_yes_and_no():
    lex = voice_reply.lexicon()
    for lang in diagnosis.LANGS:
        b = lex[lang]
        assert b["review"] in ("draft", "thin") and b.get("yes") and b.get("no"), lang
        assert set(b) <= {"review", *voice_reply.FIELDS}, lang


def fields(s: str) -> set[str]:
    return {f for _, f, _, _ in Formatter().parse(s) if f}


@pytest.mark.parametrize("key", list(voice_reply.ECHO))
def test_echo_exists_in_every_language_with_the_same_placeholders(key):
    t = voice_reply.ECHO[key]
    for lang in diagnosis.LANGS:
        assert fields(t[lang]) == fields(t["en"]), (lang, t[lang])
    assert set(regional.own("voice_reply")) >= {"ta", "te", "kn", "ml", "bn", "pa", "or", "ur"}


def test_engines_by_language(monkeypatch):
    monkeypatch.delenv("DHADKAN_STT_INDIC", raising=False)
    monkeypatch.delenv("DHADKAN_STT_CLOUD", raising=False)
    assert stt.engines("ta") == ["indic-conformer", "whisper"]
    assert stt.engines("hi_latn") == ["indic-conformer", "whisper"]  # spoken Hindi
    assert stt.engines("en") == ["whisper"] and stt.engines("kha") == ["whisper"]
    monkeypatch.setenv("SARVAM_API_KEY", "k")
    assert "sarvam" not in stt.engines("ta")  # the audio leaves the machine only when the operator opts in
    monkeypatch.setenv("DHADKAN_STT_CLOUD", "1")
    assert stt.engines("ta")[-1] == "sarvam"


def test_a_failing_engine_falls_through(monkeypatch, tmp_path):
    monkeypatch.delenv("DHADKAN_STT_INDIC", raising=False)

    def broken(path, lang):
        raise RuntimeError("no model")

    monkeypatch.setattr(stt, "_indic_conformer", broken)
    monkeypatch.setattr(stt, "_whisper", lambda path, lang: ("haan bulao", "hi"))
    got = stt.transcribe(tmp_path / "x.ogg", "hi")
    assert got["text"] == "haan bulao" and got["engine"] == "whisper"
    assert got["tried"][0]["engine"] == "indic-conformer" and "error" in got["tried"][0]


def test_a_small_host_never_loads_whisper(monkeypatch, tmp_path):
    """Whisper needs more memory than a free host has: loading it there would take the whole site down."""
    monkeypatch.setenv("DHADKAN_STT_WHISPER", "")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(folk, "memory_mb", lambda: None)
    assert folk.whisper_on() and "whisper" in stt.engines("en")  # a laptop, an own server
    for room, on in ((512, False), (4096, True)):
        monkeypatch.setattr(folk, "memory_mb", lambda room=room: room)
        assert folk.whisper_on() is on
    monkeypatch.setattr(folk, "memory_mb", lambda: None)
    monkeypatch.setenv("RENDER", "true")
    assert not folk.whisper_on() and stt.engines("en") == [] and not stt.can_hear("en")
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # an import would raise ImportError, not NoEars
    with pytest.raises(folk.NoEars):
        folk.transcribe(tmp_path / "x.ogg", "en")
    assert stt.transcribe(tmp_path / "x.ogg", "en")["tried"] == []
    monkeypatch.setenv("DHADKAN_STT_WHISPER", "1")  # a bigger Render plan
    assert folk.whisper_on()


def test_the_memory_a_container_may_use(tmp_path):
    assert folk.memory_mb(tmp_path) is None
    (tmp_path / "memory.max").write_text("max\n", encoding="utf-8")
    assert folk.memory_mb(tmp_path) is None
    (tmp_path / "memory.max").write_text("536870912\n", encoding="utf-8")
    assert folk.memory_mb(tmp_path) == 512


def test_babble_counts_as_not_heard(monkeypatch, tmp_path):
    """Whisper writes one syllable again and again for speech it does not know, seen with spoken Malayalam."""
    monkeypatch.setenv("DHADKAN_STT_INDIC", "0")
    for heard in ("ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്ന്", "ൃ ൃ ൃ ൃ ൃ ൃ ൃ ൃ ൃ ൃ", "ұұұұұұұұұұұұ"):
        monkeypatch.setattr(stt, "_whisper", lambda path, lang, t=heard: (t, "ml"))
        got = stt.transcribe(tmp_path / "x.ogg", "ml")
        assert got["text"] == "" and got["tried"][0]["error"] == "babble", heard
    assert not stt.babble("हाँ हाँ हाँ, जल्दी जल्दी मिस्त्री भेजो") and not stt.babble("no no no no, wait")


# ---------------------------------------------------------------------- the whole loop on the demo alert
def _voice(client, rec, monkeypatch, text, lang="hi"):
    monkeypatch.setattr(rec, "download", lambda audio: b"OggS-fake", raising=False)
    monkeypatch.setattr(stt, "transcribe", lambda path, lang_=None, skip=(): {
        "text": text, "heard": lang, "engine": "test", "tried": []})  # fmt: skip
    body = {"entry": [{"changes": [{"value": {"messages": [{"from": OWNER_A.replace("+", "").replace(" ", ""),
            "id": "v", "type": "audio", "audio": {"id": "M1", "mime_type": "audio/ogg"}}]}}]}]}  # fmt: skip
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
    headers = {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}
    return client.post("/webhooks/whatsapp", content=raw, headers=headers).json()["handled"]


def _approved(live):
    return next(m for m in live.messages() if m["machine"] == "A-G1")["approved"]


@needs_ims
def test_voice_yes_is_echoed_and_books_only_after_confirmation(tmp_path, monkeypatch):
    mp = pytest.MonkeyPatch()
    try:
        _, client, live, rec = ims_world(tmp_path, mp)
        modes = {m: live.c.mode(m) for m in live.c.machines}
        got = _voice(client, rec, monkeypatch, "हाँ, कल बुलाओ")[0]
        assert got["voice_reply"] == "asked_book" and got["when"] == "tomorrow"
        echo = rec.sent[-1]
        assert echo["to"] == OWNER_A and "मैंने सुना: “हाँ, कल बुलाओ”" in echo["text"]
        assert "कल बुलाऊँ" in echo["text"]
        assert _approved(live) is None  # a voice note alone never books
        got = _voice(client, rec, monkeypatch, "हाँ")[0]
        assert got["voice_reply"] == "booked" and got["when"] == "tomorrow"
        assert _approved(live) == 1  # the owner's confirmed yes: the same logged approval as a typed 1
        alert = live.alerts.notifier.alert(got["alert"])
        assert alert["choice"] == "book" and alert["reply"].startswith("[voice]")
        assert any(e["kind"] == "owner_voice_reply" and e["did"] == "booked" for e in live.events)
        assert {m: live.c.mode(m) for m in live.c.machines} == modes  # nothing touched a machine
    finally:
        mp.undo()


@needs_ims
def test_voice_no_unclear_and_stop(tmp_path, monkeypatch):
    mp = pytest.MonkeyPatch()
    try:
        _, client, live, rec = ims_world(tmp_path, mp)
        modes = {m: live.c.mode(m) for m in live.c.machines}
        got = _voice(client, rec, monkeypatch, "हम्म देखते")[0]
        assert got["voice_reply"] == "asked_again" and "समझ नहीं आया" in rec.sent[-1]["text"]
        got = _voice(client, rec, monkeypatch, "मशीन बंद करो")[0]
        assert got["voice_reply"] == "explained_stop" and "Dhadkan किसी मशीन को बंद" in rec.sent[-1]["text"]
        assert {m: live.c.mode(m) for m in live.c.machines} == modes  # only words: nothing can stop a machine
        severe = live.alerts.notifier.alert(got["alert"])["severity"] in voice_reply.SEVERE
        got = _voice(client, rec, monkeypatch, "नहीं, अभी मत बुलाओ")[0]
        if severe:  # a "not now" on a Stop-now / Replace alert is asked once more
            assert got["voice_reply"] == "asked_later" and "पक्का" in rec.sent[-1]["text"]
            got = _voice(client, rec, monkeypatch, "नहीं")[0]
        assert got["voice_reply"] == "later" and _approved(live) != 1
        assert "मिस्त्री नहीं बुलाया" in rec.sent[-1]["text"]
    finally:
        mp.undo()


def test_coverage_says_who_hears_each_language():
    rows = {r["lang"]: r for r in voice_reply.coverage()}
    assert set(rows) == set(diagnosis.LANGS)
    assert rows["ta"]["indian_model"] and rows["ta"]["echo"] == "own" and rows["ta"]["words"] == "draft"
    assert not rows["kha"]["indian_model"] and rows["kha"]["echo"] == "from en"
    assert rows["kok"]["echo"] == "from mr" and rows["as"]["echo"] == "from bn"


@needs_ims
def test_voice_answers_the_coded_parts_question_after_the_alerts_1(tmp_path, monkeypatch):
    """The live miss of 8 Dec: the owner's 1 booked the visit, Dhadkan asked "order the part? 1 Q4B7 / 2 Q4B7", the
    owner sent a voice note and heard nothing back. Now: asked back once, then the coded yes; never silence.
    """
    from tests.test_repair_loop import make_world

    mp, (app, client, _live, rec) = make_world(tmp_path)
    try:
        brain = app.state.brain
        r = client.post("/api/alerts/reply", json={"phone": OWNER_A, "text": "1"})
        assert r.json()["choice"] == "book"
        q = brain.modules.replies.open_for(OWNER_A)[0]
        assert brain.store.approval(q["approval"])["status"] == "requested"
        got = _voice(client, rec, monkeypatch, "हाँ, मंगवा लो")[0]
        assert got["module_question"] == q["ref"] and got["voice_reply"] == "asked_option"
        assert q["ref"] in rec.sent[-1]["text"] and "मैंने सुना" in rec.sent[-1]["text"]
        assert (
            brain.store.approval(q["approval"])["status"] == "requested"
        )  # not ordered on a voice note alone
        got = _voice(client, rec, monkeypatch, "हाँ")[0]
        assert got["voice_reply"] == "approved" and got["answer"]["means"] == "approve"
        assert brain.store.approval(q["approval"])["status"] == "approved"
        # after that, a voice note that is only a sound description is said back, not met with silence
        n = len(rec.sent)
        got = _voice(client, rec, monkeypatch, "मोटर में खट-खट की आवाज़ है")[0]
        assert got["label"]["sound"] == "khat-khat" and len(rec.sent) == n + 1
        assert "खट-खट" in rec.sent[-1]["text"]
        monkeypatch.setattr(
            stt, "transcribe", lambda *a, **k: {"text": "", "heard": "hi", "engine": None, "tried": []}
        )
        got = client.post("/api/voice/try?lang=hi", content=b"RIFF").json()
        assert got["intent"] == "none" and got["preview"]["says"]
    finally:
        mp.undo()


@needs_ims
def test_voice_no_to_the_coded_parts_question_orders_nothing(tmp_path, monkeypatch):
    from tests.test_repair_loop import make_world

    mp, (app, client, _live, rec) = make_world(tmp_path)
    try:
        brain = app.state.brain
        client.post("/api/alerts/reply", json={"phone": OWNER_A, "text": "1"})
        q = brain.modules.replies.open_for(OWNER_A)[0]
        got = _voice(client, rec, monkeypatch, "नहीं, अभी नहीं")[0]
        assert (
            got["voice_reply"] == "declined" and brain.store.approval(q["approval"])["status"] == "rejected"
        )
    finally:
        mp.undo()


def test_try_endpoint_previews_without_sending(monkeypatch, tmp_path):
    u = voice_reply.understand("haan, kal bulao", "hi_latn")
    p = voice_reply.preview(u, "hi_latn", "Loom 4")
    assert "kal bulaun" in p["says"] and "Loom 4" in p["says"] and "yes" in p["does"]


@needs_ims
def test_a_hindi_answer_to_a_kannada_alert_is_heard_on_the_second_try(tmp_path, monkeypatch):
    """8 Dec: the judge picked one language and answered in another; the first hearing (in the alert's language)
    was nonsense and the reply only said "unclear". The note is now heard again as Hindi before giving up."""
    from tests.test_repair_loop import make_world

    def fake(path, lang=None, skip=()):
        if lang == "kn":
            return {"text": "ರಿಕನಡಿಂಿರಂ ರಮರೆ ಕಾರ್ತಚಲ", "heard": "kn", "engine": "whisper", "tried": []}
        return {"text": "haan, kal bulao", "heard": "hi", "engine": "whisper", "tried": []}

    mp, (_app, client, _live, _rec) = make_world(tmp_path)
    try:
        monkeypatch.setattr(stt, "transcribe", fake)
        got = client.post("/api/voice/try?lang=kn", content=b"RIFF").json()
        assert got["intent"] == "book" and got["when"] == "tomorrow"
    finally:
        mp.undo()
