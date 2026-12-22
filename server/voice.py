"""Voice notes: owner alerts and digests also go out as a short WhatsApp voice note (OGG / Opus, sent as a
push-to-talk note), read aloud in the owner's own language from the SAME template text (never from free LLM
text), for owners who listen rather than read.

    v = voice.note("alert_repair", {"machine": "A-G1", "body": text}, "hi", text)
    -> {"path": ".../cache/<key>.ogg", "seconds": 18.4, "engine": "parler-hi", "cached": False}

Each language has a chain of engines, tried in order until one speaks (voice.chain(lang)); docs/VOICE_NOTES.md
has the table for all 31 owner languages and says honestly which sound natural and which do not:

  1. Indic Parler-TTS (AI4Bharat, Apache-2.0, local, no paid key): a natural, human-sounding voice for
     21 languages officially (as bn brx doi en gu hi kn kok mai ml mni mr ne or sa sat sd ta te ur) and
     3 unofficially (hne ks pa). Bhojpuri, Rajasthani and Haryanvi are read by its Hindi voice and Tulu by its
     Kannada voice (same script, a borrowed accent). The model is gated on Hugging Face: accept its terms
     once, put HF_TOKEN in .env, then `.\\dev.ps1 voice-models`. About 0.9B parameters: slow on a CPU, so
     every note is cached and the server can pre-render (scripts/voice_samples.py).
  2. Optional cloud voices, only when their key is in .env (paid after free credits): Sarvam Bulbul v3
     (SARVAM_API_KEY; hi en bn gu kn mr pa ta te ml or) and Google Chirp 3 HD (GOOGLE_TTS_API_KEY; the same
     plus ur). DHADKAN_VOICE_PREFER=cloud puts them before Parler.
  3. The older local voices, robotic but small: Piper (Hindi, sherpa-onnx) and Meta MMS-TTS (VITS; its
     license is CC-BY-NC-4.0, non-commercial) for the languages in server/regional_langs.yaml `tts`.
  4. Nothing covers Khasi and Mizo yet: those owners get the text alert only.

Override a language with DHADKAN_TTS_<LANG> (an engine name, e.g. DHADKAN_TTS_HI=mms-hi), choose the voice
with DHADKAN_VOICE_GENDER=female|male, or switch voice notes off with DHADKAN_VOICE=0.

To sound like a person and not a machine reading a form: the note opens with a short greeting in the owner's
language (`voice_intro`, a fixed template line: "Namaste ji, this is Dhadkan, about your machine"), amounts
are said as people say them ("बारह सौ से चौबीस सौ रुपये", not "one two zero zero") while part numbers stay
digit by digit, Parler is asked for a warm, calm, close-up voice at a moderate pace, and sentences get a
natural pause between them.

A voice note is at most MAX_SECONDS: when the template text reads longer, trailing sentences are dropped
(the text message carries everything). Cached per (template, values, language, engine): a repeated alert is
a file read. Any failure moves to the next engine; if none speaks, the text alert still goes out.
"""

import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

import numpy as np

from . import regional
from .config import ROOT
from .notify import env

CACHE = ROOT / "data" / "tts" / "cache"
MODELS = ROOT / "data" / "tts" / "models"
MAX_SECONDS = 30.0
GAP_S = 0.35  # pause between sentences, as a person takes a breath
VERSION = 4  # bump when the spoken form of the templates changes, so old cached notes are not reused
VOICE_LANG = {"hi_latn": "hi"}  # the Roman-script owner hears the Hindi rendering of the same template
# The older local voices (step 3), chosen per language by scripts/tts_eval.py on the Windows laptop
# (docs/runs/tts_20261120T053436Z.json): Hindi Piper "priyamvada" (round-trip CER 0.19, RTF 0.08); Marathi /
# Gujarati / English MMS-TTS (CER 0.33 / 0.61 / 0.16). Tamil and the regional MMS voices were not evaluated.
CHOICE = {"hi": "piper-hi-priyamvada", "mr": "mms-mr", "gu": "mms-gu", "ta": "mms-ta", "en": "mms-en"}
CHOICE.update({c: e for c, e in regional.own("tts").items() if e})  # null = no small local voice
CHOICE_NOTE = "docs/runs/tts_20261120T053436Z.json"
_engines: dict[str, Any] = {}
_broken: dict[str, str] = {}  # engine -> why it could not load (not retried until the server restarts)
_lock = threading.Lock()


def enabled() -> bool:
    return env.get("DHADKAN_VOICE") != "0"


# ---------------------------------------------------------------------- which voice speaks which language
# Indic Parler-TTS: the speakers its model card recommends per language (first = the default). Where the card
# names none, the voice is described without a name. `how`: native = trained on this language; unofficial =
# the model card lists it as unofficially supported; borrowed = a related language's voice reads this script.
PARLER = {
    "as": (["Sita", "Amit"], "native"),
    "bn": (["Aditi", "Arjun"], "native"),
    "brx": (["Maya", "Bikram"], "native"),
    "doi": (["Karan"], "native"),
    "en": (["Mary", "Thoma"], "native"),
    "gu": (["Neha", "Yash"], "native"),
    "hi": (["Divya", "Rohit"], "native"),
    "kn": (["Anu", "Suresh"], "native"),
    "kok": ([], "native"),
    "mai": ([], "native"),
    "ml": (["Anjali", "Harish"], "native"),
    "mni": (["Laishram", "Ranjit"], "native"),
    "mr": (["Sunita", "Sanjay"], "native"),
    "ne": (["Amrita"], "native"),
    "or": (["Debjani", "Manas"], "native"),
    "sa": (["Aryan"], "native"),
    "sat": ([], "native"),
    "sd": ([], "native"),
    "ta": (["Jaya"], "native"),
    "te": (["Lalitha", "Prakash"], "native"),
    "ur": ([], "native"),
    "hne": (["Champa", "Bhanu"], "unofficial"),
    "ks": ([], "unofficial"),
    "pa": (["Divjot", "Gurpreet"], "unofficial"),
    "bho": (["Divya", "Rohit"], "borrowed"),  # Hindi voice, Devanagari text
    "raj": (["Divya", "Rohit"], "borrowed"),
    "bgc": (["Divya", "Rohit"], "borrowed"),
    "tcy": (["Anu", "Suresh"], "borrowed"),  # Kannada voice, Kannada-script Tulu
}
MALE = {"Amit", "Arjun", "Bikram", "Karan", "Thoma", "Yash", "Rohit", "Suresh", "Harish", "Laishram", "Ranjit",
        "Sanjay", "Manas", "Aryan", "Prakash", "Bhanu"}  # fmt: skip
PARLER_REPO = "ai4bharat/indic-parler-tts"
# Sarvam Bulbul v3 and Google Chirp 3 HD: BCP-47 codes they take (Odia is od-IN at Sarvam)
SARVAM = {"hi": "hi-IN", "en": "en-IN", "bn": "bn-IN", "gu": "gu-IN", "kn": "kn-IN", "mr": "mr-IN", "pa": "pa-IN",
          "ta": "ta-IN", "te": "te-IN", "ml": "ml-IN", "or": "od-IN"}  # fmt: skip
GOOGLE = {"hi": "hi-IN", "en": "en-IN", "bn": "bn-IN", "gu": "gu-IN", "kn": "kn-IN", "mr": "mr-IN", "pa": "pa-IN",
          "ta": "ta-IN", "te": "te-IN", "ml": "ml-IN", "ur": "ur-IN"}  # fmt: skip
NATURAL = ("parler", "sarvam", "google")  # engine families that sound like a person


def _gender() -> str:
    return "male" if (env.get("DHADKAN_VOICE_GENDER") or "").lower() == "male" else "female"


def parler_speaker(lang: str) -> str | None:
    names = PARLER.get(lang, ([], ""))[0]
    want_male = _gender() == "male"
    return next((n for n in names if (n in MALE) == want_male), names[0] if names else None)


def _parler_ready() -> bool:
    if importlib.util.find_spec("parler_tts") is None:
        return False
    return (MODELS / "indic-parler-tts" / "config.json").exists() or bool(env.get("HF_TOKEN"))


def _available(engine: str) -> bool:
    fam = engine.split("-")[0]
    if engine in _broken:
        return False
    if fam == "parler":
        return _parler_ready()
    if fam == "sarvam":
        return bool(env.get("SARVAM_API_KEY"))
    if fam == "google":
        return bool(env.get("GOOGLE_TTS_API_KEY"))
    return True  # local Piper / MMS: tried, and a missing model is reported as the engine's error


def chain(lang: str) -> list[str]:
    """Every engine that could speak this language, best first (not yet checked for keys or models)."""
    lang = VOICE_LANG.get(lang, lang)
    forced = env.get(f"DHADKAN_TTS_{lang.upper()}")
    parler = [f"parler-{lang}"] if lang in PARLER else []
    cloud = [f"sarvam-{lang}"] * (lang in SARVAM) + [f"google-{lang}"] * (lang in GOOGLE)
    local = [CHOICE[lang]] if lang in CHOICE else []
    order = cloud + parler if (env.get("DHADKAN_VOICE_PREFER") or "").lower() == "cloud" else parler + cloud
    out = ([forced] if forced else []) + order + local
    return list(dict.fromkeys(out))


def engines_for(lang: str) -> list[str]:
    """The chain, keeping only engines whose key or model is present."""
    return [e for e in chain(lang) if _available(e)]


def engine_for(lang: str) -> str | None:
    """The engine that will speak first for this language now, or None (text only)."""
    return next(iter(engines_for(lang)), None)


def quality(engine: str | None) -> str:
    """natural (a human-sounding neural voice), robotic (the small local voices) or none."""
    if not engine:
        return "none"
    return "natural" if engine.split("-")[0] in NATURAL else "robotic"


def coverage() -> list[dict[str, Any]]:
    """For every owner language: what could speak it, what speaks it on this machine now, and how it sounds."""
    from .diagnosis import LANGS

    rows = []
    for lang in LANGS:
        v = VOICE_LANG.get(lang, lang)
        best = chain(lang)
        now = engine_for(lang)
        rows.append({"lang": lang, "voice_lang": v, "possible": best, "best": quality(best[0] if best else None),
                     "now": now, "sounds": quality(now), "parler": PARLER.get(v, (None, None))[1],
                     "speaker": parler_speaker(v)})  # fmt: skip
    return rows


def cache_key(template: str, values: dict[str, Any], lang: str, engine: str) -> str:
    raw = json.dumps(
        [VERSION, template, values, lang, engine, _gender()], ensure_ascii=False, sort_keys=True, default=str
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def cache_path(template: str, values: dict[str, Any], lang: str, engine: str) -> Path:
    return CACHE / f"{cache_key(template, values, lang, engine)}.ogg"


# ---------------------------------------------------------------------- speaking the template text
SPOKEN = {  # symbols the voices do not read: the same words, spelled out (still the template's own content)
    "hi": [("~", "लगभग "), ("₹", " रुपये "), ("–", ", "), ("·", ". "), ("=", " ")],
    "mr": [("~", "सुमारे "), ("₹", " रुपये "), ("–", ", "), ("·", ". "), ("=", " ")],
    "gu": [("~", "લગભગ "), ("₹", " રૂપિયા "), ("–", ", "), ("·", ". "), ("=", " ")],
    "ta": [("~", "சுமார் "), ("₹", " ரூபாய் "), ("–", ", "), ("·", ". "), ("=", " ")],
    "en": [("~", "about "), ("₹", " rupees "), ("–", ", "), ("·", ". "), ("=", " ")],
}
SPOKEN.update({c: [("~", w["approx"]), ("₹", w["rupee"]), ("–", ", "), ("·", ". "), ("=", " ")]
               for c, w in regional.own("spoken").items()})  # fmt: skip
TO_WORD = {"hi": " से ", "mr": " ते ", "gu": " થી ", "en": " to "} | {
    c: w["to"] for c, w in regional.own("spoken").items()
}
# The greeting a voice note opens with, so it sounds like a person calling and the listener knows at once what
# it is about. A fixed template line per language (server/regional_langs.yaml `voice_intro` for the others);
# drafts, not yet reviewed by native speakers. No intro for a language means the note starts with the alert.
INTRO = {
    "hi": "नमस्ते जी, धड़कन से बोल रहे हैं। आपकी मशीन के बारे में एक ज़रूरी बात है।",
    "mr": "नमस्कार, धडकनमधून बोलतोय. तुमच्या मशीनबद्दल एक महत्त्वाची गोष्ट आहे.",
    "gu": "નમસ્તે, ધડકનમાંથી બોલીએ છીએ. તમારા મશીન વિશે એક જરૂરી વાત છે.",
    "en": "Hello, this is Dhadkan. There is an important message about your machine.",
}
INTRO.update(regional.own("voice_intro"))


def intro(lang: str) -> str | None:
    return INTRO.get(VOICE_LANG.get(lang, lang))


def spoken(text: str, lang: str) -> str:
    """The template text as it is read aloud: symbols as words, '1,200-2,400' as '1200 to 2400'."""
    to = TO_WORD.get(lang, " - ")
    t = re.sub(r"(\d),(\d)", r"\1\2", text)
    t = re.sub(
        r"₹\s*(\d+(?:\s*[-–]\s*\d+)?)", r"\1 ₹", t
    )  # the currency word after the amount, as it is said
    t = re.sub(r"(\d)\s*-\s*(\d)", lambda m: f"{m.group(1)}{to}{m.group(2)}", t)
    for a, b in SPOKEN.get(lang, SPOKEN["en"]):
        t = t.replace(a, b)
    t = re.sub(r"\s*\(([^)]*)\)([,،.।۔]?)", lambda m: f", {m.group(1)}{m.group(2) or '.'}", t)
    return re.sub(r"\s+(?=[ ,،.।۔])", "", t).strip()


def sentences(text: str) -> list[str]:
    # . । ! ? and the full stops of Urdu / Sindhi / Kashmiri (۔), Meitei Mayek (꯫) and Ol Chiki (᱾)
    return [s for s in re.split(r"(?<=[.।!?۔꯫᱾])\s+", text) if s.strip()]


# MMS-TTS has (almost) no digits in its vocabulary: a number would be skipped, so it is read digit by digit
# with these words (Piper reads numbers itself, through espeak-ng). English gets proper number words.
DIGITS = {
    "hi": "शून्य एक दो तीन चार पाँच छह सात आठ नौ",
    "mr": "शून्य एक दोन तीन चार पाच सहा सात आठ नऊ",
    "gu": "શૂન્ય એક બે ત્રણ ચાર પાંચ છ સાત આઠ નવ",
    "ta": "பூஜ்ஜியம் ஒன்று இரண்டு மூன்று நான்கு ஐந்து ஆறு ஏழு எட்டு ஒன்பது",
}
DIGITS.update(regional.own("digits"))  # the same words, for the regional languages that have a voice
ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
# Hindi 0-99: every number has its own word, so a table (the same words serve Bhojpuri, Rajasthani, Haryanvi
# and Chhattisgarhi owners, who hear prices in Hindi numbers in the market)
HI_0_99 = (  # noqa: SIM905  (one line per decade group reads better than 100 quoted words)
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस "
    "पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस "
    "सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ "
    "बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर "
    "छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी "
    "नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
HINDI_NUMBERS = {"hi", "bho", "raj", "bgc", "hne"}


def english_number(n: int) -> str:
    """Indian grouping, as Indian English says it: 1,56,960 -> one lakh fifty six thousand nine hundred sixty."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    for size, word in ((10_000_000, "crore"), (100_000, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return f"{english_number(n // size)} {word}" + (f" {english_number(rest)}" if rest else "")
    return str(n)


def hindi_number(n: int) -> str:
    """1200 -> बारह सौ (as a price is said), 315 -> तीन सौ पंद्रह, 156960 -> एक लाख छप्पन हज़ार नौ सौ साठ."""
    if n < 100:
        return HI_0_99[n]
    if 1000 < n < 10000 and n % 100 == 0 and n % 1000:
        return f"{HI_0_99[n // 100]} सौ"
    for size, word in ((10_000_000, "करोड़"), (100_000, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= size:
            rest = n % size
            return f"{hindi_number(n // size)} {word}" + (f" {hindi_number(rest)}" if rest else "")
    return str(n)


def say_numbers(text: str, lang: str, word: Any, digit: str, point: str) -> str:
    """Amounts and small counts as number words, 11.9 as "eleven point nine"; a long number that is not money (a part
    number like 6205) digit by digit, as a person reads it off the part."""
    rupee = dict(SPOKEN.get(lang, SPOKEN["en"])).get("₹", "").strip()
    to = TO_WORD.get(lang, " - ").strip()
    digits = digit.split()
    text = re.sub(r"(\d)\.(\d)(?!\d)", rf"\1 {point} \2", text)

    def num(m: re.Match[str]) -> str:
        return word(int(m.group(0)))

    if rupee:
        money = rf"\d+(?:\s*{re.escape(to)}\s*\d+)?\s*{re.escape(rupee)}"
        text = re.sub(money, lambda m: re.sub(r"\d+", num, m.group(0)), text)
    return re.sub(
        r"\d+",
        lambda m: (
            word(int(m.group(0))) if len(m.group(0)) <= 3 else " ".join(digits[int(d)] for d in m.group(0))
        ),
        text,
    )


def speakable(text: str, lang: str, engine: str) -> str:
    """Numbers in a form this engine will say well: Hindi-belt and English owners hear amounts as words;
    MMS gets every other number digit by digit (it has no digits); Piper, Parler and the cloud voices read the
    remaining digits themselves."""
    if lang in HINDI_NUMBERS and not engine.startswith("piper"):
        return say_numbers(text, lang, hindi_number, "ज़ीरो" + DIGITS["hi"][len("शून्य") :], "पॉइंट")
    if lang == "en":
        return say_numbers(text, lang, english_number, " ".join(ONES[:10]), "point")
    if not engine.startswith("mms"):
        return text
    words = DIGITS.get(lang)
    if not words:
        return text
    w = words.split()
    return re.sub(r"\d+", lambda m: " ".join(w[int(d)] for d in m.group(0)), text)


def keep_within(parts: list[dict[str, Any]], limit: float) -> list[dict[str, Any]]:
    """Which sentences fit in `limit` seconds, in their order. The first sentence (what is wrong) and the
    disclaimer (prices are typical, confirm with the dealer) are kept; the reply options go first (the text
    message carries them), then other sentences from the end."""
    keep = list(parts)
    total = lambda xs: sum(p["seconds"] for p in xs)  # noqa: E731
    for p in [p for p in keep if p["reply"]]:
        if total(keep) <= limit:
            break
        keep.remove(p)
    for p in reversed(list(keep)):
        if total(keep) <= limit:
            break
        if p is not keep[0] and not p["disclaimer"]:
            keep.remove(p)
    while total(keep) > limit and len(keep) > 1:  # still too long: the disclaimer alone stays with the first
        keep.remove(next(p for p in reversed(keep) if p is not keep[0] and not p["disclaimer"]) if any(
            p is not keep[0] and not p["disclaimer"] for p in keep) else keep[-1])  # fmt: skip
    return keep


def tidy(wav: np.ndarray, sr: int) -> np.ndarray:
    """Trim the silence a model leaves at either end and bring every sentence to the same loudness, so the
    note flows like one person speaking rather than clips glued together."""
    wav = np.asarray(wav, dtype=np.float32).reshape(-1)
    if not len(wav):
        return wav
    loud = np.flatnonzero(np.abs(wav) > 0.02 * (float(np.max(np.abs(wav))) or 1.0))
    if len(loud):
        pad = int(0.04 * sr)
        wav = wav[max(0, loud[0] - pad) : loud[-1] + pad]
    peak = float(np.max(np.abs(wav))) or 1.0
    return (wav / peak * 0.85).astype(np.float32)


# ---------------------------------------------------------------------- engines
def _piper(name: str) -> Any:
    import sherpa_onnx

    d = MODELS / name
    onnx = next(d.glob("*.onnx"))
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
        vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=str(onnx), tokens=str(d / "tokens.txt"),
                                                   data_dir=str(d / "espeak-ng-data")),
        num_threads=max(1, (os.cpu_count() or 4) // 2))))  # fmt: skip

    def say(text: str) -> tuple[np.ndarray, int]:
        a = tts.generate(text, sid=0, speed=1.0)
        return np.asarray(a.samples, dtype=np.float32), int(a.sample_rate)

    return say


def local_or(repo: str) -> str:
    """A model fetched by scripts/fetch_voice_models (data/tts/models/<name>), else the hub id."""
    d = MODELS / repo.split("/")[-1]
    return str(d) if d.exists() else repo


def _mms(repo: str) -> Any:
    import torch
    from transformers import AutoTokenizer, VitsModel

    path = local_or(repo)
    model, tok = VitsModel.from_pretrained(path), AutoTokenizer.from_pretrained(path)

    def say(text: str) -> tuple[np.ndarray, int]:
        with torch.no_grad():
            out = model(**tok(text, return_tensors="pt")).waveform
        return out[0].numpy().astype(np.float32), int(model.config.sampling_rate)

    return say


def describe(lang: str) -> str:
    """Parler's voice description: who speaks and how. Asked for warmth, calm and a close, clean recording,
    which is what makes it sound like a person on the phone rather than an announcement."""
    name = parler_speaker(lang)
    how = ("voice is warm, calm and friendly, slightly expressive, at a moderate speed and pitch, like someone "
           "explaining something kindly to a neighbour. The recording is of very high quality, very clear and "
           "close up, with no background noise.")  # fmt: skip
    return f"{name}'s {how}" if name else f"A {_gender()} speaker's {how}"


_parler_model: dict[str, Any] = {}


def _parler_load() -> dict[str, Any]:
    with _lock:
        if _parler_model:
            return _parler_model
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer

    token = env.get("HF_TOKEN")
    path = local_or(PARLER_REPO)
    dev = env.get("DHADKAN_TTS_DEVICE") or (
        "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    )
    model = ParlerTTSForConditionalGeneration.from_pretrained(path, token=token).to(dev).eval()
    tok = AutoTokenizer.from_pretrained(path, token=token)
    enc = local_or(model.config.text_encoder._name_or_path)  # the description tokenizer (flan-t5)
    with _lock:
        _parler_model.update(model=model, tok=tok, desc=AutoTokenizer.from_pretrained(enc), dev=dev)
        return _parler_model


def _parler(lang: str) -> Any:
    import torch

    m = _parler_load()
    description = describe(lang)

    def say(text: str) -> tuple[np.ndarray, int]:
        torch.manual_seed(7)  # the same speaker sound in every sentence and every note
        d = m["desc"](description, return_tensors="pt").to(m["dev"])
        p = m["tok"](text, return_tensors="pt").to(m["dev"])
        with torch.no_grad():
            out = m["model"].generate(input_ids=d.input_ids, attention_mask=d.attention_mask,
                                      prompt_input_ids=p.input_ids, prompt_attention_mask=p.attention_mask)  # fmt: skip
        return out.cpu().numpy().astype(np.float32).reshape(-1), int(m["model"].config.sampling_rate)

    return say


def _wav(data: bytes) -> tuple[np.ndarray, int]:
    import soundfile as sf

    wav, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    return wav.mean(axis=1), int(sr)


def _sarvam(lang: str) -> Any:
    """Sarvam Bulbul v3 (cloud, India): only with SARVAM_API_KEY in .env. Template text only, as everywhere."""
    import httpx

    key = env.get("SARVAM_API_KEY") or ""
    speaker = env.get("SARVAM_SPEAKER") or ("shubh" if _gender() == "male" else "priya")

    def say(text: str) -> tuple[np.ndarray, int]:
        r = httpx.post("https://api.sarvam.ai/text-to-speech", timeout=30, headers={"api-subscription-key": key},
                       json={"text": text, "language_code": SARVAM[lang], "target_language_code": SARVAM[lang],
                             "model": env.get("SARVAM_TTS_MODEL") or "bulbul:v3", "speaker": speaker,
                             "pace": 0.95, "speech_sample_rate": 24000})  # fmt: skip
        r.raise_for_status()
        return _wav(base64.b64decode(r.json()["audios"][0]))

    return say


def _google(lang: str) -> Any:
    """Google Cloud Text-to-Speech, Chirp 3 HD voices: only with GOOGLE_TTS_API_KEY in .env."""
    import httpx

    key = env.get("GOOGLE_TTS_API_KEY") or ""
    voice = env.get("GOOGLE_TTS_VOICE") or ("Charon" if _gender() == "male" else "Aoede")

    def say(text: str) -> tuple[np.ndarray, int]:
        r = httpx.post("https://texttospeech.googleapis.com/v1/text:synthesize", params={"key": key}, timeout=30,
                       json={"input": {"text": text},
                             "voice": {"languageCode": GOOGLE[lang], "name": f"{GOOGLE[lang]}-Chirp3-HD-{voice}"},
                             "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}})  # fmt: skip
        r.raise_for_status()
        return _wav(base64.b64decode(r.json()["audioContent"]))

    return say


PIPER = {"piper-hi-pratham": "vits-piper-hi_IN-pratham-medium", "piper-hi-priyamvada": "vits-piper-hi_IN-priyamvada-medium",
         "piper-hi-rohan": "vits-piper-hi_IN-rohan-medium"}  # fmt: skip
MMS = {"mms-hi": "facebook/mms-tts-hin", "mms-mr": "facebook/mms-tts-mar", "mms-gu": "facebook/mms-tts-guj",
       "mms-ta": "facebook/mms-tts-tam", "mms-en": "facebook/mms-tts-eng", "mms-te": "facebook/mms-tts-tel",
       "mms-kn": "facebook/mms-tts-kan", "mms-ml": "facebook/mms-tts-mal", "mms-bn": "facebook/mms-tts-ben",
       "mms-pa": "facebook/mms-tts-pan", "mms-or": "facebook/mms-tts-ory"}  # fmt: skip


def load(engine: str) -> Any:
    with _lock:
        if engine in _engines:
            return _engines[engine]
    fam, _, lang = engine.partition("-")
    if engine in PIPER:
        say = _piper(PIPER[engine])
    elif engine in MMS:
        say = _mms(MMS[engine])
    elif fam == "parler" and lang in PARLER:
        say = _parler(lang)
    elif fam == "sarvam" and lang in SARVAM:
        say = _sarvam(lang)
    elif fam == "google" and lang in GOOGLE:
        say = _google(lang)
    else:
        raise KeyError(f"unknown voice engine {engine}")
    with _lock:
        return _engines.setdefault(engine, say)


def to_ogg(wav: np.ndarray, sr: int) -> bytes:
    """OGG / Opus mono, what WhatsApp plays as a voice note (PyAV)."""
    import av

    rate = 48000
    if sr != rate:
        import librosa

        wav = librosa.resample(wav.astype(np.float32), orig_sr=sr, target_sr=rate)
    pcm = (np.clip(wav, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with av.open(buf, "w", format="ogg") as out:
        st = out.add_stream("libopus", rate=rate, layout="mono")
        st.bit_rate = 24000
        for i in range(0, len(pcm), 960 * 50):
            frame = av.AudioFrame.from_ndarray(pcm[None, i : i + 960 * 50], format="s16", layout="mono")
            frame.sample_rate = rate
            for p in st.encode(frame):
                out.mux(p)
        for p in st.encode(None):
            out.mux(p)
    return buf.getvalue()


def _speak(engine: str, text: str, vlang: str, greet: bool = True) -> dict[str, Any] | None:
    """Synthesise this text with one engine: {"wav", "sr", "parts", "of", "intro"}. Raises on failure.
    greet=False leaves out the opening line (a short answer in a conversation already going on)."""
    say = load(engine)
    parts, sr = [], 16000
    for s in sentences(text):  # the template's own sentences, marked before they are spelled out
        words = speakable(spoken(s, vlang), vlang, engine)
        if not words.strip(" .,"):
            continue
        wav, sr = say(words)
        wav = tidy(wav, sr)
        parts.append({"text": words, "wav": wav, "seconds": len(wav) / sr + GAP_S,
                      "reply": bool(re.search(r"\b1\s*=", s)), "disclaimer": s.strip().startswith("(")})  # fmt: skip
    if not parts:
        return None
    hello = []
    if greet and (line := intro(vlang)):
        wav, r = say(speakable(line, vlang, engine))
        if r == sr:
            hello = [{"text": line, "wav": tidy(wav, sr), "seconds": len(wav) / sr + GAP_S}]
    room = MAX_SECONDS - sum(p["seconds"] for p in hello)
    kept = keep_within(parts, room)  # the text message carries anything left out
    return {"parts": hello + kept, "sr": sr, "of": len(parts), "sentences": len(kept), "intro": bool(hello)}


def note(
    template: str, values: dict[str, Any], lang: str, text: str, engine: str | None = None, greet: bool = True
) -> dict[str, Any] | None:
    """The voice note for this template text, from the cache or synthesised now, by the first engine of the
    language's chain that works. None when switched off or when nothing covers the language (text only);
    {"path": None, "error": ...} when every engine failed (the text alert goes out regardless)."""
    if not enabled() or not text.strip():
        return None
    vlang = VOICE_LANG.get(lang, lang)
    tried = [engine] if engine else engines_for(vlang)
    if not tried:
        return None
    errors = []
    for eng in tried:
        path = cache_path(template, values, vlang, eng)
        meta = path.with_suffix(".json")
        if path.exists() and meta.exists():
            return {**json.loads(meta.read_text(encoding="utf-8")), "path": str(path), "cached": True}
        try:
            got = _speak(eng, text, vlang, greet)
        except Exception as e:  # a voice that cannot be made must never block the alert: try the next one
            errors.append(f"{eng}: {type(e).__name__}: {e}"[:200])
            if not isinstance(e, OSError | TimeoutError) and eng.split("-")[0] in ("parler", "piper", "mms"):
                _broken.setdefault(eng, errors[-1])  # a model that will not load: skip it from now on
            continue
        if got is None:
            return None
        sr = got["sr"]
        gap = np.zeros(int(GAP_S * sr), np.float32)
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(to_ogg(np.concatenate([x for p in got["parts"] for x in (p["wav"], gap)]), sr))
        info = {"seconds": round(sum(p["seconds"] for p in got["parts"]), 1), "engine": eng, "lang": vlang,
                "sounds": quality(eng), "sentences": got["sentences"], "of": got["of"], "intro": got["intro"],
                "template": template, "spoken": " ".join(p["text"] for p in got["parts"])}  # fmt: skip
        meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        return {**info, "path": str(path), "cached": False}
    return {"error": " | ".join(errors)[:400], "engine": tried[-1], "path": None}
