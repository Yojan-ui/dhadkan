"""What speech-to-text gets wrong about a workshop's own words, and what server/ask/heard.py puts right."""

import re

import pytest

from server import stt
from server.ask import answer, evaluate, reader, words
from server.ask.heard import alike, mend
from tests.conftest import OWNER_A, ims_world, needs_ims
from tests.test_voice_reply import _voice

LOOM_4 = [  # as IndicConformer wrote down a computer voice that said "Loom 4"
    ("hi", "लूमचार को लेकर अलर्ट किस बात का है"),
    ("hi", "लूंग चार की मरम्मत का अंदाजन खर्च"),
    ("ta", "லூம் நாளுக்கு இப்போ என்ன செய்யலாம்"),
    ("ta", "லோங் மாளுக்கு இப்போ என்ன செய்யலாம்"),
    ("bn", "লোংচার নিয়ে এখন কী করা যায়"),
    ("kn", "ನೂನ್ ನಾಲ್ಕಕ್ಕೆ ಈಗ ಏನು ಮಾಡೋಣ"),
    ("ur", "لونگ چار کا اب کیا جائے"),
    ("ks", "لونٛگ چال خٲطرٕ وُن کیٛاہ کرو"),
    ("kok", "लुंगचाराचें आतां कितें करप"),
    ("sat", "ᱞᱩᱢ ᱪᱟᱞ ᱞᱟᱹᱜᱤᱫ ᱱᱤᱛᱚᱜ ᱪᱮᱫᱞᱮ ᱪᱤᱠᱟᱹᱭᱟ"),
    ("hi", "लूम फोर में क्या दिक्कत है"),
]


def named(text: str, lang: str) -> list[tuple[str, int | None]]:
    return [k[:2] for k in reader.read(text, lang).kinds]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("DHADKAN_LLM", "0")
    yield ims_world(tmp_path_factory.mktemp("askheard"), mp)
    mp.undo()


@pytest.mark.parametrize("lang, text", LOOM_4)
def test_loom_4_is_found_where_it_was_heard_badly(lang, text):
    assert ("loom", 4) not in named(text, lang) or lang == "ta"
    assert named(mend(text, lang), lang) == [("loom", 4)]


def test_a_part_and_a_noise_get_their_own_spelling_back():
    assert "bearing" in reader.read(mend("ஸ்பேரிங்ல எவ்வளவு கிரீஸ் வைக்கணும்", "ta"), "ta").concepts
    assert "sound" in reader.read(mend("லூம் 4 ஏன் இவ்வளவு சட்டம் போடுது", "ta"), "ta").concepts
    assert mend("ਲੂਮ 4 ਐਨਾਰੌਲਾ ਕਿਉਂ ਪਾ ਰਿਹਾ", "pa") == "ਲੂਮ 4 ਐਨਾ ਰੌਲਾ ਕਿਉਂ ਪਾ ਰਿਹਾ"


@pytest.mark.parametrize(
    "lang, text",
    [
        ("mr", "लूम दालमध्ये नेमका काय दोष आहे"),  # "loom, in the lentils": too far from a number to guess
        ("hi", "लूम चालू है क्या"),
        ("hi", "लूम चल रहा है क्या"),
        ("hi", "लूम एक दिन और चलाऊं"),
        ("mr", "लूम चालत नाही"),
        ("gu", "લૂમ ચાલે છે કે નહીં"),
        ("pa", "ਲੂਮ ਚੱਲ ਰਿਹਾ ਹੈ"),
        ("bn", "লুম চলছে তো"),
        ("ur", "لوم چل رہا ہے کیا"),
        ("bho", "लूम चलत बा नू"),
        ("raj", "लूम चाल रियो है कांई"),
        ("ta", "லூம் நாளைக்கு ஓடுமா"),  # tomorrow, not Loom 4
        ("ta", "நாளைக்கு மழை வருமா"),  # rain, not evening
        ("tcy", "ಲೂಮ್ ನನ ಏತ್ ದಿನ ಓಡುಂಡು"),  # "how many more days"
        ("or", "ମୋର ବ୍ୟାଙ୍କ ଲୋନ ଦରକାର"),  # a bank loan is no fan
        ("en", "the loan for my car"),
    ],
)
def test_no_number_and_no_part_is_made_up(lang, text):
    assert mend(text, lang) == text


def test_a_question_heard_well_keeps_its_meaning_and_gets_no_number():
    for name in evaluate.LANG_SETS:
        for q in evaluate.questions(name):
            text, lang = q["q"], q["group"]
            was, now = reader.read(text, lang), reader.read(mend(text, lang), lang)
            assert [k[:2] for k in was.kinds] == [k[:2] for k in now.kinds], text
            assert was.concepts == now.concepts, text
            bare = re.sub(r"(?<=\s)\d+(?=\D)", "", text)
            assert bare == text or not re.search(r"\d", mend(bare, lang)), bare


def test_letters_that_sound_alike_are_near():
    assert alike("car", "car") == 1 and alike("cal", "car") > alike("dal", "car") > alike("mat", "car")


@pytest.mark.parametrize(
    "text, want",
    [
        ("लूम एक में क्या दिक्कत है", ("loom", 1)),
        ("लूम दो का खर्च कितना आएगा", ("loom", 2)),
        ("लूम नंबर दो कैसा है", ("loom", 2)),
        ("पंप दो में क्या खराबी है", ("pump", 2)),
        ("लूम चारमध्ये काय बिघाड आहे", ("loom", 4)),
        ("लूम एकला काय झालं", ("loom", 1)),
        ("loom do ka kharcha", ("loom", 2)),
        ("लूम दो दिन चलेगा क्या", ("loom", None)),  # two days
        ("लूम एक बार देख लो", ("loom", None)),  # once
        ("what does the loom do", ("loom", None)),
        ("loom do din chalega", ("loom", None)),
    ],
)
def test_one_and_two_are_numbers_right_after_a_machine(text, want):
    """ "लूम दो" was read as "the loom", and the owner got the answer about the loom on alert."""
    assert [k[:2] for k in words.parse(text).kinds] == [want]


def _alerts(live):
    return [tuple(r) for r in live.alerts.notifier.db.execute("SELECT id, reply, choice FROM alerts WHERE kind='alert' ORDER BY id")]  # fmt: skip


ALL_WELL = [  # "is everything fine in the factory today?" as it was heard; each was once taken for a yes to the alert
    ("kn", "ಇವತ್ತು ಫ್ಯಾಕ್ಟರಿಯಲ್ಲಿ ಎಲ್ಲ ಸರಿಯಾಗಿದೆಯಾ"),
    ("kok", "आयस फॅक्ट्रींत सगळें बरें आसा मू"),
    ("bho", "आज फैक्ट्री में सब ठीक बनू"),
    ("raj", "Today's factory is all right."),
    ("bgc", "आज फैक्ट्री मब ठीक से न"),
]


@needs_ims
@pytest.mark.parametrize("lang, text", ALL_WELL)
def test_all_is_fine_in_the_factory_is_no_yes(world, monkeypatch, lang, text):
    _, client, live, sent = world
    monkeypatch.setattr(live.alerts, "_language_of", lambda phone, owner: lang)
    live.alerts.chat.talks.clear()
    before = _alerts(live)
    assert _voice(client, sent, monkeypatch, text, lang)[0]["asked"] == "alerts"
    assert _alerts(live) == before


@needs_ims
@pytest.mark.parametrize(
    "lang, text", [("gu", "પંપ 1 બરાબર ચાલે છે ને"), ("ml", "പമ്പ് 1 ശരിക്ക് ഓടുന്നുണ്ടോ"), ("ne", "पम्प 1 राम्ररी चलिरहेको छ"), ("mr", "ब्लोअर 1 ठीक चालू आहे का")]
)  # fmt: skip
def test_how_another_machine_runs_is_answered_with_that_machine(world, monkeypatch, lang, text):
    _, _, live, _ = world
    monkeypatch.setattr(live.alerts, "_language_of", lambda phone, owner: lang)
    live.alerts.chat.talks.clear()
    before = _alerts(live)
    got = live.alerts.on_message(OWNER_A, text)
    assert got["asked"] == "status" and got["machine"] in ("A-P1", "A-F1")
    assert _alerts(live) == before


def test_the_words_that_were_heard_badly_once(world):
    """The misses of the first spoken run: 23 of 44 are answered right now, and what is still garbled gets no answer."""
    live, right, wrong = world[2], 0, []
    for lang, topics in evaluate.yaml.safe_load((evaluate.DIR / "eval_heard.yaml").read_text(encoding="utf-8")).items():  # fmt: skip
        for want, qs in topics.items():
            for q in qs:
                got = answer(live, mend(q, lang), lang, {"machine": "A-G1"}, client=False)["topic"]
                right += got in want.split("|")
                wrong += [(q, got)] if got not in (*want.split("|"), "none", "which") else []
    assert right >= 23 and len(wrong) <= 2, wrong


def test_the_questions_to_be_spoken_are_understood_when_typed(world):
    raw = evaluate.yaml.safe_load((evaluate.DIR / "eval_spoken.yaml").read_text(encoding="utf-8"))
    for lang, topics in raw.items():
        for want, qs in topics.items():
            for q in qs:
                got = answer(world[2], q, lang, client=False, factory="A")["topic"]
                assert got in want.split("|"), (lang, q, got)


def test_the_transcript_keeps_what_was_heard(tmp_path, monkeypatch):
    monkeypatch.setattr(stt, "engines", lambda lang: ["whisper"])
    monkeypatch.setattr(stt, "_whisper", lambda path, lang: ("लूमचार ठीक है क्या", "hi"))
    got = stt.transcribe(tmp_path / "x.ogg", "hi")
    assert got["text"] == "लूम 4 ठीक है क्या" and got["raw"] == "लूमचार ठीक है क्या"
