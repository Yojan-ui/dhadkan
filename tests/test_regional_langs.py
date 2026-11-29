"""Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi and Odia owners (server/regional_langs.yaml): every
alert, reply button, reply word, warranty line and onboarding question exists, keeps the English template's
placeholders, and is written in the language's own script."""

import re
from string import Formatter

import pytest

from server import coverage, diagnosis, onboard, owner_alerts, regional, voice
from server.notify import policy, service, whatsapp

NEW = regional.codes()
SCRIPT = {"ta": "஀-௿", "te": "ఀ-౿", "kn": "ಀ-೿", "ml": "ഀ-ൿ", "bn": "ঀ-৿", "pa": "਀-੿", "or": "଀-୿"}
MACHINE = {"id": "A-G1", "type": "gearbox", "status": "alarm", "days_at_fault": 0,
           "forecast": {"status": "estimate", "low": 3, "mid": 5, "high": 9, "crossings": [3, 5, 9]}}  # fmt: skip


def fields(s: str) -> set[str]:
    return {f for _, f, _, _ in Formatter().parse(s) if f}


def test_the_seven_languages_are_owner_languages():
    assert NEW == ("ta", "te", "kn", "ml", "bn", "pa", "or")
    assert set(NEW) <= set(diagnosis.LANGS) and set(SCRIPT) == set(NEW)


DETAILS = [
    {k: v[key] for k, v in owner_alerts.DETAIL_LABELS.items()} for key in owner_alerts.DETAIL_LABELS["en"]
]
TABLES = [diagnosis.TEMPLATE, diagnosis.RISING, diagnosis.IGNORE, diagnosis.IGNORE_DAYS, diagnosis.UNKNOWN,
          owner_alerts.PAPER_ACK, owner_alerts.PAPER_UNREAD, owner_alerts.ESCALATE_HEAD, coverage.CLAIM_HEAD,
          coverage.TILL, policy.DIGEST_HEAD, *coverage.LINES.values(), *DETAILS,
          *[onboard.Q[s] for s in onboard.STEPS if s != "language"]]  # fmt: skip


@pytest.mark.parametrize("table", TABLES)
def test_every_template_keeps_the_english_placeholders(table):
    for lang in NEW:
        assert fields(table[lang]) == fields(table["en"]), (lang, table[lang])


@pytest.mark.parametrize("lang", NEW)
@pytest.mark.parametrize("fault", [*diagnosis.load()["faults"], None])
def test_alert_is_in_the_owners_script_with_reply_choices(lang, fault):
    c = diagnosis.card(MACHINE, "A", fault, 2, 1.5, lang)
    text = diagnosis.message(c, "Loom 1", 3, lang)
    assert "{" not in text and "1 = " in text and "2 = " in text and "3 = " in text
    assert not re.search(
        r"\b(Reply|Fixable|mechanic|later|details)\b", text
    ), text  # no English template words
    letters = re.findall(r"[^\W\d_]", text.replace("Loom", ""))
    native = re.findall(f"[{SCRIPT[lang]}]", text)
    assert len(native) > 0.9 * len(letters), text  # (V-belt, AMC and the machine's name may stay Latin)


@pytest.mark.parametrize("lang", NEW)
def test_buttons_fit_whatsapp_and_round_trip_as_choices(lang):
    buttons = policy.BUTTONS[lang]
    assert len(buttons) == 3 and all(len(b) <= 20 for b in buttons)
    assert [service.parse_choice(b) for b in buttons] == ["book", "later", "details"]
    assert lang in whatsapp.META_LANG


def test_digits_and_words_in_every_script_are_replies():
    assert [service.parse_choice(d) for d in "১২৩৪"] == [
        "book",
        "later",
        "details",
        "claim",
    ]  # Bengali digits
    assert service.parse_choice("੨") == "later" and service.parse_choice("୩") == "details"
    assert service.parse_choice("ஆம்") == "book" and service.parse_choice("ಬೇಡ") == "later"
    assert service.parse_choice("ക്ലെയിം") == "claim" and service.parse_choice("రేపు") == "later"
    assert service.parse_choice("1 ਜਾਂ 2") is None  # two choices: ask again, never guess
    words = [w for v in service.CHOICES.values() for w in v]
    assert len(words) == len(set(words)), "a reply word must mean one choice only"


@pytest.mark.parametrize("lang", NEW)
def test_warranty_line_and_details_labels_are_translated(lang):
    cov = {"verdict": "claimable", "saves_inr": [0, 2400], "dont_open": True,
           "best": {"kind": "warranty", "provider": "SGL", "filename": "w.pdf", "end": "2027-03-31",
                    "contact": {"phone": "1800-000-4471"}, "claim_within_hours": 48}}  # fmt: skip
    words = coverage.alert_text(cov, lang)
    assert "1800-000-4471" in words and "31-03-2027" in words and "4 =" in words
    assert not any(w in words for w in ("covers this", "likely claimable", "before any repair"))
    assert set(owner_alerts.DETAIL_LABELS[lang]) == set(owner_alerts.DETAIL_LABELS["en"])


def test_onboarding_offers_the_new_languages():
    menu = onboard.Q["language"]["en"]
    for i, lang in enumerate(NEW, 6):
        assert onboard.LANG_MENU[str(i)] == lang and f"{i} {regional.load()[lang]['native']}" in menu
    assert onboard.presets()["district_language"]["coimbatore"] == "ta"


@pytest.mark.parametrize("lang", NEW)
def test_voice_note_text_has_no_symbols_or_bare_digits(lang):
    assert voice.engine_for(lang) == f"mms-{lang}" and voice.CHOICE[lang] in voice.MMS
    said = voice.speakable(voice.spoken("~₹1,200-2,400 · 6205", lang), lang, voice.CHOICE[lang])
    assert not re.search(r"[~₹·\d]", said), said
