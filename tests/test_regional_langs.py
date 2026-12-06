"""Owners in every other Indian language (server/regional_langs.yaml): every alert, reply button, reply word,
warranty line and onboarding question exists, keeps the English template's placeholders, and the language's
own text is in its own script. A block that leaves an entry out gets its fallback language's."""

import re
from pathlib import Path
from string import Formatter

import pytest

from server import coverage, diagnosis, onboard, owner_alerts, regional, voice
from server.notify import policy, service, whatsapp

NEW = regional.codes()
DEV, ARABIC = "ऀ-ॿ", "؀-ۿݐ-ݿ"
SCRIPT = {"ta": "஀-௿", "te": "ఀ-౿", "kn": "ಀ-೿", "ml": "ഀ-ൿ", "bn": "ঀ-৿", "pa": "਀-੿", "or": "଀-୿",
          "as": "ঀ-৿", "brx": DEV, "doi": DEV, "ks": ARABIC, "kok": DEV, "mai": DEV, "mni": "ꯀ-꯿", "ne": DEV,
          "sa": DEV, "sat": "᱐-᱿", "sd": ARABIC, "ur": ARABIC, "bho": DEV, "raj": DEV, "hne": DEV, "bgc": DEV,
          "tcy": "ಀ-೿", "kha": "a-zA-Zṭ", "lus": "a-zA-Zṭ"}  # fmt: skip
OWN_FAULTS = [c for c in NEW if "bearing_wear" in regional.load()[c]["faults"]]
OFFICIAL = {"as", "bn", "brx", "doi", "gu", "hi", "kn", "kok", "ks", "mai", "ml", "mni", "mr", "ne", "or", "pa", "sa",
            "sat", "sd", "ta", "te", "ur"}  # the 22 languages of the Eighth Schedule  # fmt: skip
MACHINE = {"id": "A-G1", "type": "gearbox", "status": "alarm", "days_at_fault": 0,
           "forecast": {"status": "estimate", "low": 3, "mid": 5, "high": 9, "crossings": [3, 5, 9]}}  # fmt: skip


def fields(s: str) -> set[str]:
    return {f for _, f, _, _ in Formatter().parse(s) if f}


def test_every_eighth_schedule_language_is_an_owner_language():
    assert set(diagnosis.LANGS) >= OFFICIAL and set(SCRIPT) == set(NEW)
    assert {c for c in NEW if regional.load()[c]["group"] == "official"} == OFFICIAL - {"hi", "mr", "gu"}
    for c in NEW:
        assert regional.chain(c)[-1] in regional.BASE  # every fallback chain ends in a complete language


def test_the_web_picker_lists_the_same_languages():
    web = (Path(__file__).parents[1] / "web" / "src" / "langs.ts").read_text(encoding="utf-8")
    assert re.findall(r'code: "(\w+)"', web) == list(diagnosis.LANGS)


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
def test_alert_has_reply_choices_in_every_language(lang, fault):
    c = diagnosis.card(MACHINE, "A", fault, 2, 1.5, lang)
    text = diagnosis.message(c, "Loom 1", 3, lang)
    assert "{" not in text and "1 = " in text and "2 = " in text and "3 = " in text
    assert re.search(f"[{SCRIPT[lang]}]", text)  # the language's own frame, around a fallback's fault names


@pytest.mark.parametrize("lang", OWN_FAULTS)
@pytest.mark.parametrize("fault", [*diagnosis.load()["faults"], None])
def test_alert_is_in_the_owners_script(lang, fault):
    c = diagnosis.card(MACHINE, "A", fault, 2, 1.5, lang)
    text = diagnosis.message(c, "Loom 1", 3, lang)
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
    assert (
        service.parse_choice("ہاں۔") == "book" and service.parse_choice("نہیں") == "later"
    )  # Urdu, full stop
    assert (
        service.parse_choice("پوءِ") == "later" and service.parse_choice("ᱛᱟᱭᱚᱢ") == "later"
    )  # Sindhi, Santali
    assert service.parse_choice("ꯃꯇꯨꯡꯗ꯫") == "later" and service.parse_choice("बाद में।") == "later"


@pytest.mark.parametrize("lang", NEW)
def test_warranty_line_and_details_labels_are_translated(lang):
    cov = {"verdict": "claimable", "saves_inr": [0, 2400], "dont_open": True,
           "best": {"kind": "warranty", "provider": "SGL", "filename": "w.pdf", "end": "2027-03-31",
                    "contact": {"phone": "1800-000-4471"}, "claim_within_hours": 48}}  # fmt: skip
    words = coverage.alert_text(cov, lang)
    assert "1800-000-4471" in words and "31-03-2027" in words and "4 =" in words
    if regional.chain(lang)[-1] != "en":  # (Manipuri, Khasi, Mizo fall back to the English lines for now)
        assert not any(w in words for w in ("covers this", "likely claimable", "before any repair"))
    assert set(owner_alerts.DETAIL_LABELS[lang]) == set(owner_alerts.DETAIL_LABELS["en"])


def test_onboarding_offers_the_new_languages():
    menu = onboard.Q["language"]["en"]
    for i, lang in enumerate(NEW, 6):
        assert onboard.LANG_MENU[str(i)] == lang and f"{i} {regional.load()[lang]['native']}" in menu
    assert (
        onboard.LANG_NAMES["urdu"] == onboard.LANG_NAMES["اردو"] == "ur"
        and onboard.LANG_NAMES["bhojpuri"] == "bho"
    )
    assert onboard.presets()["district_language"]["coimbatore"] == "ta"


@pytest.mark.parametrize("lang", [c for c in NEW if regional.load()[c]["tts"]])
def test_voice_note_text_has_no_symbols_or_bare_digits(lang):
    assert voice.engine_for(lang) == f"mms-{lang}" and voice.CHOICE[lang] in voice.MMS
    said = voice.speakable(voice.spoken("~₹1,200-2,400 · 6205", lang), lang, voice.CHOICE[lang])
    assert not re.search(r"[~₹·\d]", said), said
