"""Ask Dhadkan in the owner's own language, typed or spoken: the 27 languages with their own word lists (kb/ask/langs),
the general answers in nine of them (kb/ask/cards), a question asked by voice note, and the spoken answer."""

import re
from string import Formatter

import pytest

from server import stt, voice, voice_reply
from server.ask import Chat, answer, checks, evaluate, langs, notes, reader, search
from server.ask import live as said
from tests.conftest import OWNER_A, ims_world, needs_ims
from tests.test_voice_reply import _voice

OTHERS = [x for x in langs.ALL if x not in langs.BASE]
FULL = (
    "gu",
    "ta",
    "te",
    "kn",
    "ml",
    "bn",
    "pa",
    "or",
    "ur",
    "as",
    "ne",
)  # have every sentence an owner's answer needs
CARDS = ("gu", "ta", "te", "kn", "ml", "bn", "pa", "or", "ur")
COST = {  # "how much to repair Loom 4?", the same question in each script
    "gu": "લૂમ 4 ઠીક કરવામાં કેટલો ખર્ચ થશે?",
    "ta": "லூம் 4 சரி செய்ய எவ்வளவு செலவாகும்?",
    "te": "లూమ్ 4 బాగు చేయడానికి ఎంత ఖర్చు అవుతుంది?",
    "bn": "লুম 4 ঠিক করতে কত খরচ হবে?",
    "ur": "لوم 4 ٹھیک کرنے میں کتنا خرچ آئے گا؟",
    "sat": "ᱞᱩᱢ 4 ᱵᱮᱥ ᱞᱟᱹᱜᱤᱫ ᱛᱤᱱᱟᱹᱜ ᱠᱷᱚᱨᱚᱪ?",
}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("DHADKAN_LLM", "0")
    yield ims_world(tmp_path_factory.mktemp("asklangs"), mp)
    mp.undo()


@pytest.fixture(scope="module")
def live(world):
    return world[2]


def slots(s: str) -> set[str]:
    return {f for _, f, _, _ in Formatter().parse(s) if f}


def figures(s: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", s))


# ---------------------------------------------------------------- the files
def test_all_31_languages_are_there():
    assert len(langs.ALL) == 31 == len(OTHERS) + len(langs.BASE)
    assert all(langs.file(x)["say"] and langs.file(x)["words"] for x in OTHERS)


@pytest.mark.parametrize("lang", OTHERS)
def test_a_translated_sentence_takes_the_same_figures(lang):
    """No sentence asks for a figure that English does not have, and none has a ₹ amount of its own."""
    english = said.sentences("en")
    for key, text in said.sentences(lang).items():
        if (
            key not in english
        ):  # the weekdays in one line, one wording for two, and the causes that faults.yaml has in English
            assert slots(text) <= {"fault"} and "₹" not in text, (key, text)
            continue
        en = english[key]
        assert slots(text) <= slots(en), (key, text)
        assert not {
            s for s in slots(en) - slots(text) if s in ("rs", "price", "days", "lo", "hi", "total")
        }, (key, text)
        assert "₹" not in re.sub(r"\{\w+\}", "", text), (key, text)


@pytest.mark.parametrize("lang", CARDS)
def test_a_translated_card_says_what_its_note_says(lang):
    """Each number, price and part in it is in the notes the English card cites; nothing in it orders a machine about."""
    got = langs.cards(lang)
    assert set(got) == set(langs.cards("ta")) and set(got) <= set(search.cards())
    for cid in got:
        text, cites = notes.card_text(cid, lang)
        assert "{" not in text and figures(got[cid]) == figures(
            re.sub(r"\{.*?\}", "", search.cards()[cid]["en"])
        ), cid
        found = [f"{search.section(c)['title']} {search.section(c)['text']}" for c in cites]
        assert checks.review(text, found) == [], (cid, text)


# ---------------------------------------------------------------- typed questions
@pytest.mark.parametrize("lang", OTHERS)
def test_a_question_in_each_language_is_understood_and_answered_in_it(live, lang):
    """The practice questions, asked by an owner whose language is known, as on WhatsApp."""
    qs = [q for q in evaluate.questions("langs_dev") if q["group"] == lang]
    missed = []
    for q in qs:
        out = answer(live, q["q"], lang)
        if evaluate.grade(q, out) != "right" or (out["known"] and out["lang"] != lang):
            missed.append((q["q"], out["topic"], out["lang"]))
        assert out["said_in"] in langs.nearest(lang), q["q"]
    assert not missed


@pytest.mark.parametrize("lang", FULL)
def test_the_figures_do_not_change_with_the_language(live, lang):
    for topic in ("cost_fix", "cost_wait", "time_left", "why"):
        ctx = {"context": {"machine": "A-G1"}, "pick": topic}
        en, own = answer(live, "?", "en", **ctx), answer(live, "?", lang, say_in=lang, **ctx)
        assert own["said_in"] == lang and figures(own["reply"]) <= figures(en["reply"]) | {"6205"}, (
            topic,
            own["reply"],
        )
        money = lambda s: set(re.findall(r"₹\d[\d,]*\d(?:-[\d,]*\d)?", s))  # noqa: E731
        assert money(own["reply"]) == money(en["reply"]), topic


def test_the_chosen_language_wins_over_the_language_of_the_question(live):
    out = answer(live, "How much to repair Loom 4?", say_in="ta")
    assert out["said_in"] == "ta" and re.search("[஀-௿]", out["reply"]) and "₹" in out["reply"]


def test_a_general_answer_that_a_language_lacks_says_so_and_comes_in_the_nearest(live):
    out = answer(live, "How much grease in a bearing?", say_in="ne")
    assert out["topic"] == "grease_how_much" and out["said_in"] == "hi" and "50%" in out["reply"]


def test_the_name_dhadkan_is_known_in_every_script(live):
    for text in ("தட்கன் இயந்திரத்தை நிறுத்துமா?", "ਕੀ ਧੜਕਨ ਮਸ਼ੀਨ ਬੰਦ ਕਰ ਸਕਦਾ ਹੈ?"):
        assert answer(live, text)["topic"] == "can_it_stop", text


# ---------------------------------------------------------------- on WhatsApp
def _alerts(live):
    return [tuple(r) for r in live.alerts.notifier.db.execute("SELECT id, reply, choice FROM alerts WHERE kind='alert' ORDER BY id")]  # fmt: skip


@needs_ims
@pytest.mark.parametrize("lang", COST)
def test_a_typed_question_needs_no_number_and_books_nothing(world, lang):
    _, _, live, sent = world
    before = _alerts(live)
    got = live.alerts.on_message(OWNER_A, COST[lang])
    assert got["asked"] == "cost_fix" and "₹" in sent.sent[-1]["text"] == got["reply"]
    assert _alerts(live) == before


@needs_ims
@pytest.mark.parametrize(
    "text", ["Loom 1", "loom 1 theek hai", "is Loom 1 ok?", "लूम 1 ठीक है", "Pump 1 kaisa hai"]
)
def test_the_number_in_a_machines_name_is_no_yes(world, text):
    """ "Loom 1" once booked a mechanic for Loom 4: its 1 was read as the reply 1."""
    _, _, live, _ = world
    before = _alerts(live)
    live.alerts.on_message(OWNER_A, text)
    assert _alerts(live) == before


@needs_ims
def test_a_spoken_question_gets_the_typed_answer(world, monkeypatch):
    _, client, live, sent = world
    before = _alerts(live)
    typed = live.alerts.on_message(OWNER_A, COST["ta"])["reply"]
    got = _voice(client, sent, monkeypatch, COST["ta"], "ta")[0]
    assert got["asked"] == "cost_fix" and typed in sent.sent[-1]["text"]
    assert COST["ta"].rstrip("?") in sent.sent[-1]["text"]  # what was heard is said back
    assert _alerts(live) == before


@needs_ims
def test_without_speech_to_text_the_owner_is_told_to_type(world, monkeypatch):
    _, _, live, sent = world
    monkeypatch.setattr(sent, "download", lambda audio: b"OggS-fake", raising=False)
    monkeypatch.setattr(stt, "transcribe", lambda path, lang=None, skip=(): {
        "text": "", "heard": None, "engine": None, "tried": [{"engine": "whisper", "error": "not installed"}]})  # fmt: skip
    before, n = _alerts(live), len(sent.sent)
    assert live.alerts.on_voice(OWNER_A, b"OggS-fake")["voice_reply"] == "no_ears"
    assert len(sent.sent) == n + 1 and _alerts(live) == before


@needs_ims
def test_a_small_host_asks_to_type_and_leaves_listening_to_the_browser(world, monkeypatch):
    _, client, live, sent = world
    monkeypatch.setenv("DHADKAN_STT_WHISPER", "0")
    before, n = _alerts(live), len(sent.sent)
    assert live.alerts.on_voice(OWNER_A, b"OggS-fake")["voice_reply"] == "no_ears"
    assert len(sent.sent) == n + 1 and _alerts(live) == before
    assert all(client.get(f"/api/agent/ask/start?lang={x}").json()["hears"] is False for x in ("en", "ta"))
    for path in ("/api/voice/try?lang=ta", "/api/agent/voice"):
        got = client.post(path, content=b"RIFF-fake")
        assert got.status_code == 503 and "type" in got.json()["detail"], path


def test_one_word_of_another_language_does_not_change_the_language_of_the_answer(live):
    for text, lang in (
        ("लूम 4 में क्या दोष है?", "hi"),
        ("लूम 4 मध्ये काय दोष आहे?", "mr"),
    ):  # "दोष" is Sanskrit too
        got = answer(live, text, lang, client=False)
        assert got["topic"] == "why" and got["lang"] == lang, text


UNMARKED = [  # speech has no question mark, and each of these holds a "yes", a "no" or nothing that asks in English
    ("bn", "আজ কারখানায় সব ঠিক আছে তো", {"alerts", "worst", "status"}),
    ("kn", "ಇವತ್ತು ಫ್ಯಾಕ್ಟರಿಯಲ್ಲಿ ಎಲ್ಲಾ ಸರಿಯಾಗಿದೆಯಾ", {"alerts", "worst", "status"}),
    ("te", "లూమ్ 4 లో సమస్య ఏమిటి", {"why", "status"}),
    ("ur", "لوم 4 میں کیا خرابی ہے", {"why", "status"}),
    ("ne", "अहिले मर्मत नगरे लूम 4 लाई के हुन्छ", {"cost_wait"}),
    ("te", "పంపులో గులకరాళ్ళ లాంటి శబ్దం వస్తోంది", {"pump_gravel", "pump_check"}),  # "pump" is no "send him"
    ("hi", "लूम 4 को एक दिन और चलाऊँ या नहीं", {"run_until", "do_now"}),
    ("hi_latn", "loom 4 theek karane ka kharcha", {"cost_fix"}),
]


@needs_ims
@pytest.mark.parametrize("lang,text,topics", UNMARKED)
def test_a_question_without_its_mark_is_no_answer_to_the_alert(world, monkeypatch, lang, text, topics):
    _, client, live, sent = world
    monkeypatch.setattr(live.alerts, "_language_of", lambda phone, owner: lang)
    live.alerts.chat.talks.clear()
    before = _alerts(live)
    assert live.alerts.on_message(OWNER_A, text)["asked"] in topics
    live.alerts.chat.talks.clear()
    assert _voice(client, sent, monkeypatch, text, lang)[0]["asked"] in topics
    assert _alerts(live) == before


PLAIN = [
    ("gu", "કાલે મિસ્ત્રી બોલાવો ને"),
    ("bn", "হ্যাঁ কাল মিস্ত্রি ডাকুন তো"),
    ("tcy", "ಹೌದು ಎಲ್ಲೆ ಲೆಪ್ಪುಲೆ"),
    ("hi_latn", "nahi abhi nahi baad mein dekhenge na"),
    ("pa", "ਨਹੀਂ ਹੁਣ ਨਹੀਂ ਬਾਅਦ ਵਿੱਚ ਨਾ"),
    ("te", "అవును రేపు మెకానిక్‌ని పంపండి"),
]


@pytest.mark.parametrize("lang,text", PLAIN)
def test_an_answer_that_ends_like_a_question_stays_an_answer(live, lang, text):
    assert Chat().reply(live, OWNER_A, text, "A", lang, "A-G1", waiting=True, spoken=True) is None
    assert voice_reply.understand(text, lang)["intent"] in ("book", "later")


def test_every_language_has_its_question_words():
    from server.ask import chat

    assert set(chat._asking()) == set(langs.ALL)
    for lang, words in chat._asking().items():
        assert words.get("sure") and set(words) <= {"sure", "maybe", "end"}, lang
        assert all(isinstance(x, str) and x.strip("=-") for v in words.values() for x in v), lang


def test_each_phone_has_its_own_conversation(live):
    chat = Chat()
    chat.reply(live, OWNER_A, "how is pump 1?", "A", "en", "A-G1")
    assert chat.talk("+910000000000").machine is None


# ---------------------------------------------------------------- on the site
def test_the_site_gets_first_questions_and_the_words_to_speak(world):
    _, client, _, _ = world
    for lang in langs.ALL:
        got = client.get(f"/api/agent/ask/start?lang={lang}").json()
        assert (
            got["suggestions"]
            and all(s["text"] for s in got["suggestions"])
            and isinstance(got["hears"], bool)
        ), lang
    out = client.post("/api/agent/ask", json={"text": "Loom 4 theek karne mein kitna kharcha?"}).json()
    assert (
        out["lang"] == "hi_latn" and out["say"]["lang"] == "hi"
    )  # Hinglish is read aloud from Hindi letters
    assert re.search("[ऀ-ॿ]", out["say"]["text"]) and "₹" not in out["say"]["text"]


def test_only_an_answer_given_here_can_be_read_aloud(world, monkeypatch, tmp_path):
    _, client, live, _ = world
    assert client.get("/api/agent/ask/voice/anything.ogg").status_code == 404
    key = client.post("/api/agent/ask", json={"text": "Why is Loom 4 red?"}).json()["say"]["id"]
    ogg = tmp_path / "a.ogg"
    ogg.write_bytes(b"OggS")
    monkeypatch.setattr(live.alerts, "voice_media", lambda *a: [{"path": str(ogg), "engine": "test"}])
    assert client.get(f"/api/agent/ask/voice/{key}.ogg").content == b"OggS"


def test_an_amount_is_read_as_words_and_a_decimal_stays_one_number():
    assert voice.spoken("₹2,300-4,100, 11.9 times.", "en") == "2300 to 4100 rupees, 11.9 times."


# ---------------------------------------------------------------- how a question is read
@pytest.mark.parametrize("text, lang", [("லூம் நாலுக்கு", "ta"), ("लूम चारको", "ne"), ("ಲೂಮ್ ನಾಲ್ಕಕ್ಕೆ", "kn"), ("লুম চার", "bn"), ("لوم چار", "ur")])  # fmt: skip
def test_a_machines_number_may_be_said_in_words(text, lang):
    assert [k[:2] for k in reader.read(text, lang).kinds] == [("loom", 4)]


@pytest.mark.parametrize(
    "text, lang",
    [("ಲೂಮ್ 4 ದಿನದಿಂದ ದಿನಕ್ಕೆ ಹಾಳಾಗ್ತಿದೆಯಾ?", "kn"), ("लूम 4 दिनोदिन खराब हो रियो है कांई?", "raj")],
)
def test_day_by_day_is_no_number_of_days(text, lang):
    q = reader.read(text, lang)
    assert q.day is None and "rising" in q.concepts and q.kinds[0][:2] == ("loom", 4)


def test_what_a_speech_model_wrote_down(live):
    """Questions spoken by a computer voice, half of them with a machine running, as Whisper heard them. A question it
    garbled gets no answer rather than another one's."""
    heard = {
        "मिस्त्वी कब आएगा लूम चार के लिए": ("hi", "visit"),
        "बेरिंग में कितनी ग्रीज डालनी चाहिए": ("hi", "grease_how_much"),
        "लूम चार अजे कती दिन चल्छ": ("ne", "time_left"),
        "दूम्चार ओजिक ती दिन चर्श": ("ne", "none"),
        "पुली पानी पर्सर": ("ne", "none"),
    }
    got = {t: answer(live, t, lang)["topic"] for t, (lang, _) in heard.items()}
    assert got == {t: topic for t, (_, topic) in heard.items()}


def test_a_did_you_mean_button_can_be_read_by_the_owner(live):
    assert not said.readable("compressor", "ml") and said.readable("cost_fix", "ml")
    assert said.readable("compressor", "kha") and said.readable("compressor", "en")


@pytest.mark.parametrize(
    "text",
    [
        "کل بارش ہوگی کیا؟",
        "भोलि पानी पर्छ?",
        "ಇವತ್ತು ಚಿನ್ನದ ಬೆಲೆ ಎಷ್ಟು?",
        "எனக்கு காய்ச்சல் என்ன மருந்து சாப்பிடலாம்?",
    ],
)
def test_rain_gold_and_fever_get_no_answer_about_a_machine(live, text):
    """Each of these, but the last, once got one."""
    out = answer(live, text)
    assert out["topic"] == "none" and "₹" not in out["reply"]
