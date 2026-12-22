"""The owner's phone as the sensor: no hardware in the shed, a 10-second check from the phone instead.

    GET  /api/phone/machines             the machines a phone can check, with their phone state
    POST /api/phone/session              {machine, device, token}: a signing key for this phone and machine
    GET  /api/phone/stickers             one QR sticker per machine (owner or Demo mode)
    GET  /api/phone/checks/{machine}     the latest phone checks of one machine
    GET  /api/phone/trial/{trial}        the fan trial's checks and what they add up to (tools/fan_trial.py)
    GET  /api/phone/link                 the site's "Record with phone" panel: https link (tunnel), QR, WhatsApp target
    POST /api/phone/alert-to             {to, lang}: who hears each check's verdict, in which language
    POST /api/phone/send                 {machine, to, lang}: the latest check as a full alert (text, clip, picture,
                                         voice note, buttons), like Demo mode, to this number now
    GET  /api/phone/reminder             today's reminder, without sending it (owner or Demo mode)
    POST /api/phone/reminder             send today's reminder now (owner or Demo mode)

The check itself is POST /api/ingest/reading with a "phone" block (server/ingest.py), signed like every other
device with the key /api/phone/session gives. A sticker carries a token (HMAC of the machine id with this
server's sticker secret) in the URL fragment, so the token never reaches a server log.

What one check does (PhoneChecks.check):
  * the first 3 clean checks on a machine are its normal, learned from that phone's microphone
    (LiveFeed.start with source "phone"). Each 10 s check is cut into five 2 s windows, one reading each,
    so 3 checks give the detector 15 rows (edge/detectors.MIN_ROWS is 10). After that a check's score is the
    median of its windows' scores against that normal (1.0 = the machine's alarm level);
  * a check from another phone than the one that learned the normal is scored but marked "other_phone";
  * the accelerometer (DeviceMotion) is used only to refuse a check where the phone moved. Phone browsers
    report it at roughly 60-200 Hz, far too slow for bearing or gear tones: it is never part of the score;
  * every check says in plain words what it found (verdict(): still learning and how many more, sounds normal,
    or sounds off with the likely fault from the band that changed, said to be a guess), on the page and on
    WhatsApp in the chosen language (tell()); a recording can also be uploaded (the page decodes it);
  * on a machine with an open case the score goes to the planner as owner_voice_note, so a fresh recording
    the planner asked for (request_rerecord) lifts the hold on the visit question.

Once a day after DHADKAN_REMINDER_HOUR (server local time, default 9) the owner of each factory gets one
message listing that factory's phone-checked machines that are flagged, with their check links. Machines the
simulator feeds never cause a real message.
"""

import hashlib
import hmac
import itertools
import json
import secrets
import threading
import time
import urllib.request
from datetime import datetime
from typing import Any
from urllib.parse import quote

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, field_validator

from edge import adapt

from . import auth, diagnosis, public, regional
from .devicekeys import KEYS
from .notify import env

CHECK_S = 10.0
MIN_CHECK_S = 8.0  # a shorter upload is refused (the page records 10 s)
WINDOW_S = 2.0  # edge/summary.MIN_SECONDS
WINDOWS = int(CHECK_S // WINDOW_S)
BASELINE_CHECKS = 3
LIVE_PHONE = "LIVE (phone)"
ACCEL_NOTE = ("the phone's accelerometer reports about 60-200 Hz through the browser (rate measured per check): it only "
              "checks that the phone stayed still; the score comes from the microphone")  # fmt: skip
FLAGGED = ("measure_again", "monitor", "inspect", "maintenance", "urgent_owner_attention")
REMINDER_HOUR = 9
CONFIRM_WINDOW_S = 30 * 60  # "sounds off" needs a second flagged check, re-placed, within 30 minutes
SEND_WINDOW_S = 15 * 60  # a phone without the owner code sends only the check it made in the last 15 minutes
SEND_PER_HOUR = 5
WA_OFF_PUBLIC = (
    "WhatsApp verdicts run on the owner's own computer; this public site shows the verdict on screen only."
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, machine TEXT, device TEXT, seq INTEGER, ts REAL, state TEXT, risk REAL,
  flagged INTEGER, window_risks TEXT, quality TEXT, motion TEXT, other_phone INTEGER, trial TEXT, phase TEXT,
  n INTEGER, UNIQUE(device, seq));
CREATE TABLE IF NOT EXISTS phone_meta (k TEXT PRIMARY KEY, v TEXT);
"""

REMIND = regional.fill({
    "en": "Dhadkan daily check: please check these machines with your phone today, 10 seconds each.",
    "hi": "धड़कन रोज़ की जाँच: आज इन मशीनों को फ़ोन से जाँचें, हर एक 10 सेकंड।",
    "hi_latn": "Dhadkan roz ki jaanch: aaj in machines ko phone se check karo, har ek 10 second.",
    "mr": "धडकन रोजची तपासणी: आज या मशीन फोनने तपासा, प्रत्येकी 10 सेकंद.",
    "gu": "ધડકન રોજની તપાસ: આજે આ મશીનો ફોનથી તપાસો, દરેક 10 સેકન્ડ.",
})  # fmt: skip
OPEN_LINK = regional.fill({
    "en": "Or open this link and hold the phone on the motor:",
    "hi": "या यह लिंक खोलें और फ़ोन मोटर पर रखें:",
    "hi_latn": "Ya yeh link kholo aur phone motor par rakho:",
    "mr": "किंवा ही लिंक उघडा आणि फोन मोटरवर ठेवा:",
    "gu": "અથવા આ લિંક ખોલો અને ફોન મોટર પર રાખો:",
})  # fmt: skip

# What one check says, in plain words (the page and the WhatsApp message). Regional languages: server/regional_langs.yaml
# (phone.*), else their fallback language. {m} machine, {fault} a fault name from server/faults.yaml.
SAY_OK = regional.extend({
    "en": "{m}: sounds normal, like its own normal sound. Nothing to do.",
    "hi": "{m}: आवाज़ सामान्य है, अपनी रोज़ की आवाज़ जैसी। कुछ करने की ज़रूरत नहीं।",
    "mr": "{m}: आवाज सामान्य आहे, नेहमीसारखा. काही करायची गरज नाही.",
    "hi_latn": "{m}: aawaz normal hai, apni roz ki aawaz jaisi. Kuch karne ki zarurat nahi.",
    "gu": "{m}: અવાજ સામાન્ય છે, રોજ જેવો. કંઈ કરવાની જરૂર નથી.",
}, "phone", "normal")  # fmt: skip
SAY_OFF = regional.extend({
    "en": "{m}: sounds off, different from its own normal sound.",
    "hi": "{m}: आवाज़ गड़बड़ है, अपनी रोज़ की आवाज़ से अलग।",
    "mr": "{m}: आवाज बिघडलेला आहे, नेहमीपेक्षा वेगळा.",
    "hi_latn": "{m}: aawaz gadbad hai, roz ki aawaz se alag.",
    "gu": "{m}: અવાજ ગડબડ છે, રોજના અવાજથી અલગ.",
}, "phone", "sounds_off")  # fmt: skip
SAY_LIKELY = regional.extend({
    "en": "Likely: {fault} (a guess from the sound, not confirmed).",
    "hi": "संभावित: {fault} (आवाज़ से अनुमान, पक्का नहीं)।",
    "mr": "शक्यता: {fault} (आवाजावरून अंदाज, नक्की नाही).",
    "hi_latn": "Shayad: {fault} (aawaz se andaaza, pakka nahi).",
    "gu": "સંભવિત: {fault} (અવાજ પરથી અંદાજ, પાકું નથી).",
}, "phone", "likely")  # fmt: skip
SAY_LEARNING = regional.extend({
    "en": "{m}: learning its normal sound, {done} of {target} recordings saved. After {target}, every recording gets a verdict.",
    "hi": "{m}: इसकी सामान्य आवाज़ सीख रहे हैं, {target} में से {done} रिकॉर्डिंग सेव। {target} के बाद हर रिकॉर्डिंग पर नतीजा मिलेगा।",
    "mr": "{m}: याचा नेहमीचा आवाज शिकत आहोत, {target} पैकी {done} रेकॉर्डिंग सेव्ह. {target} नंतर प्रत्येक रेकॉर्डिंगवर निकाल मिळेल.",
    "hi_latn": "{m}: iski normal aawaz seekh rahe hain, {target} mein se {done} recording save. {target} ke baad har recording par nateeja milega.",
    "gu": "{m}: તેનો સામાન્ય અવાજ શીખી રહ્યા છીએ, {target} માંથી {done} રેકોર્ડિંગ સેવ. {target} પછી દરેક રેકોર્ડિંગ પર પરિણામ મળશે.",
}, "phone", "learning")  # fmt: skip
SAY_CONFIRM = regional.extend({
    "en": "{m}: sounds different from its normal. Not sure yet: it could be the phone's position or shed noise. "
          "Lift the phone, put it back on the same spot (the sticker) and check once more.",
    "hi": "{m}: आवाज़ रोज़ से अलग है। अभी पक्का नहीं: फ़ोन की जगह या शेड का शोर भी हो सकता है। "
          "फ़ोन उठाकर उसी जगह (स्टिकर पर) वापस रखें और एक बार फिर जाँचें।",
    "hi_latn": "{m}: aawaz roz se alag hai. Abhi pakka nahi: phone ki jagah ya shed ka shor bhi ho sakta hai. "
               "Phone utha kar usi jagah (sticker par) wapas rakhein aur ek baar phir check karein.",
    "mr": "{m}: आवाज नेहमीपेक्षा वेगळा आहे. अजून नक्की नाही: फोनची जागा किंवा शेडचा आवाज असू शकतो. फोन उचलून त्याच जागी (स्टिकरवर) परत ठेवा आणि पुन्हा एकदा तपासा.",
    "gu": "{m}: અવાજ રોજ કરતાં અલગ છે. હજી પાકું નથી: ફોનની જગ્યા કે શેડનો અવાજ પણ હોઈ શકે. ફોન ઉપાડીને એ જ જગ્યાએ (સ્ટિકર પર) પાછો મૂકો અને ફરી એકવાર તપાસો.",
}, "phone", "confirm")  # fmt: skip
SAY_NOISE = regional.extend({
    "en": "The whole sound got louder or quieter evenly: that is usually the phone's position or the shed, not a fault.",
    "hi": "पूरी आवाज़ बराबर तेज़ या धीमी हुई है: ऐसा अक्सर फ़ोन की जगह या शेड के शोर से होता है, ख़राबी से नहीं।",
    "hi_latn": "Poori aawaz barabar tez ya dheemi hui hai: aisa aksar phone ki jagah ya shed ke shor se hota hai, kharabi se nahi.",
    "mr": "संपूर्ण आवाज सारखाच मोठा किंवा कमी झाला आहे: हे बहुतेक फोनच्या जागेमुळे किंवा शेडमुळे होते, बिघाडामुळे नाही.",
    "gu": "આખો અવાજ સરખો વધ્યો કે ઘટ્યો છે: આવું મોટેભાગે ફોનની જગ્યા કે શેડના કારણે થાય છે, ખરાબીથી નહીં.",
}, "phone", "even_change")  # fmt: skip
SAY_EVEN_TWICE = regional.extend({
    "en": "The whole sound changed alike, twice: if the shed is louder than usual today (a generator, a new machine), check again when it is quiet before calling a mechanic.",
    "hi": "पूरी आवाज़ दो बार एक जैसी बदली है: अगर आज शेड में रोज़ से ज़्यादा शोर है (जनरेटर, नई मशीन), तो मिस्त्री बुलाने से पहले शांत समय में फिर जाँचें।",
    "mr": "संपूर्ण आवाज दोनदा सारखाच बदलला आहे: आज शेडमध्ये नेहमीपेक्षा जास्त आवाज असेल (जनरेटर, नवी मशीन), तर मिस्त्री बोलावण्याआधी शांत वेळी पुन्हा तपासा.",
    "hi_latn": "Poori aawaz do baar ek jaisi badli hai: agar aaj shed mein roz se zyada shor hai (generator, nayi machine), to mistri bulane se pehle shant samay mein phir check karein.",
    "gu": "આખો અવાજ બે વાર સરખો બદલાયો છે: જો આજે શેડમાં રોજ કરતાં વધુ અવાજ હોય (જનરેટર, નવું મશીન), તો મિસ્ત્રીને બોલાવતા પહેલાં શાંત સમયે ફરી તપાસો.",
}, "phone", "even_twice")  # fmt: skip
SAY_REPLACE = regional.extend({
    "en": "Between these recordings, lift the phone and put it back on the same spot, so small changes in position "
          "become part of its normal.",
    "hi": "इन रिकॉर्डिंग के बीच फ़ोन उठाकर उसी जगह वापस रखें, ताकि जगह के छोटे बदलाव भी सामान्य आवाज़ में शामिल हों।",
    "hi_latn": "In recordings ke beech phone utha kar usi jagah wapas rakhein, taaki jagah ke chhote badlav bhi normal "
               "aawaz mein shaamil ho jayein.",
    "mr": "या रेकॉर्डिंगच्या मध्ये फोन उचलून त्याच जागी परत ठेवा, म्हणजे जागेतले छोटे बदलही नेहमीच्या आवाजात येतील.",
    "gu": "આ રેકોર્ડિંગ વચ્ચે ફોન ઉપાડીને એ જ જગ્યાએ પાછો મૂકો, જેથી જગ્યાના નાના ફેરફાર પણ સામાન્ય અવાજમાં આવી જાય.",
}, "phone", "replace")  # fmt: skip
SAY_MECHANIC = regional.extend({
    "en": "Get a mechanic to check it.",
    "hi": "मिस्त्री से जाँच करवाएँ।",
    "mr": "मिस्त्रीकडून तपासून घ्या.",
    "hi_latn": "Mistri se check karwayein.",
    "gu": "મિસ્ત્રી પાસે તપાસ કરાવો.",
}, "phone", "mechanic")  # fmt: skip
SHOW_MECHANIC = regional.extend({
    "en": "The sound has changed but the fault is not named yet. A mechanic should look at it.",
    "hi": "आवाज़ बदली है, पर खराबी का नाम अभी पता नहीं। मिस्त्री को दिखाएँ।",
    "mr": "आवाज बदलला आहे, पण बिघाड अजून कळलेला नाही. मिस्त्रीला दाखवा.",
    "hi_latn": "Aawaz badli hai, par kharabi ka naam abhi pata nahi. Mistri ko dikhayein.",
    "gu": "અવાજ બદલાયો છે, પણ ખામીનું નામ હજુ ખબર નથી. મિસ્ત્રીને બતાવો.",
}, "alert", "unknown_text")  # fmt: skip
# Which band changed -> the faults a mechanic's rule of thumb points to (server/sound_words.json says the same in
# words). A guess from the sound, never a diagnosis: the verdict says so.
BAND_FAULTS = {
    "low rumble": ("imbalance", "looseness"),
    "deep hum": ("misalignment", "belt_slip"),
    "high-pitched whine": ("bearing_wear",),
    "hiss or squeal": ("bearing_wear",),
    "quieter": ("belt_slip",),
}
PUMP_FAULTS = {"hiss or squeal": ("cavitation", "bearing_wear"), "quieter": ("cavitation", "belt_slip")}
TUNNEL_API = "http://127.0.0.1:4040/api/tunnels"  # ngrok's local API (scripts/tunnel.py starts ngrok)
_tunnel_seen: dict[str, Any] = {"at": 0.0, "url": None}


def tunnel_url() -> str | None:
    """The https URL of an ngrok tunnel running on this computer, if any (asked at most every 20 s)."""
    now = time.time()
    if now - _tunnel_seen["at"] < 20:
        return _tunnel_seen["url"]
    url = None
    try:
        with urllib.request.urlopen(TUNNEL_API, timeout=0.5) as r:
            for t in json.loads(r.read().decode("utf-8")).get("tunnels", []):
                if str(t.get("public_url", "")).startswith("https://"):
                    url = t["public_url"]
                    break
    except (OSError, ValueError):
        url = None
    _tunnel_seen.update(at=now, url=url)
    return url


def public_base() -> str | None:
    """Where a phone reaches this server over https: PUBLIC_BASE_URL, else a running ngrok tunnel."""
    got = env.get("PUBLIC_BASE_URL") or tunnel_url()
    return got.rstrip("/") if got else None


def mel_hz() -> list[float]:
    import librosa

    from edge.config import N_MELS, SR

    return [float(x) for x in librosa.mel_frequencies(n_mels=N_MELS + 2, fmin=0, fmax=SR / 2)[1:-1]]


def sound_change(
    band_z: list[float] | None, mtype: str, band_db: list[float] | None = None
) -> dict[str, Any] | None:
    """The band furthest from this machine's own normal, in plain words, and the faults it often means."""
    from . import explain

    if not band_z:
        return None
    hz = mel_hz()
    up = explain.changed_band(band_z)
    down = explain.changed_band([-z for z in band_z])
    if up is None and down is None:
        return None
    score = lambda b, zs: sum(zs[b[0] : b[1] + 1]) if b else 0.0  # noqa: E731
    louder = score(up, band_z) >= score(down, [-z for z in band_z])
    lo, hi = up if louder else down  # type: ignore[misc]
    word = explain.pitch_word(float(np.sqrt(hz[lo] * hz[hi])))
    key = word if louder else "quieter"
    faults = (PUMP_FAULTS if mtype == "pump" else {}).get(key) or BAND_FAULTS[key]
    hint = explain.words()["louder"][word] if louder else explain.words()["quieter"]
    db = round(float(np.mean(band_db[lo : hi + 1])), 1) if band_db else None
    return {"word": word, "louder": louder, "lo_hz": round(hz[lo]), "hi_hz": round(hz[hi]), "hint": hint,
            "db": db, "faults": list(faults), "bands": [int(lo), int(hi)]}  # fmt: skip


def why_text(why: dict[str, Any]) -> str:
    """Why the verdict, in numbers: the band that moved (Hz, dB against this machine's own normal), the detector's
    score and the classifier's second opinion. Numbers and model names only, the same in every language."""
    parts = []
    ch = why.get("change")
    if ch:
        khz = lambda x: f"{x / 1000:.1f} kHz" if x >= 1000 else f"{x} Hz"  # noqa: E731
        db = f" {ch['db']:+.0f} dB" if ch.get("db") is not None else ""
        parts.append(f"{khz(ch['lo_hz'])}-{khz(ch['hi_hz'])}{db}")
    if why.get("risk") is not None:
        r = why["risk"]
        parts.append(f"detector {r:.2f}×" if r < 100 else "detector >100×")
    c = why.get("classifier")
    if c:
        parts.append(f"classifier: {c['says']} {round(c['p_faulty'] * 100)}%")
    return " · ".join(parts)


def verdict(name: str, mtype: str, risk: float | None, flagged: bool, done: int, target: int,
            band_z: list[float] | None, lang: str, band_db: list[float] | None = None,
            classifier: dict[str, Any] | None = None, confirmed: bool = True) -> dict[str, Any]:  # fmt: skip
    """What a check says: still learning (honest about how many more), sounds normal, not sure yet (check once more
    from the same spot), or sounds off (likely X).

    A phone in a shed moves a little between checks and the shed's noise changes, so ONE flagged check is never
    "sounds off": the owner is asked to lift the phone, put it back and check again (confirmed=False). Only when
    that second check is also flagged does the verdict say "sounds off". A fault stays when the phone is put back;
    a bad placement or a passing noise does not. A change that is the same in every band (louder or quieter
    evenly, edge/adapt.noisy_shed in either direction) is named as possibly the position or the shed; if it stays
    after the phone is put back, the verdict is "sounds off" with a note to check again when the shed is quiet.
    """
    kb = diagnosis.load()
    say = lambda t: t.get(lang) or t["en"]  # noqa: E731
    if risk is None:
        left = max(0, target - done)
        text = say(SAY_LEARNING).format(m=name, done=done, target=target)
        if left > 0:
            text += " " + say(SAY_REPLACE)
        return {"kind": "learning", "left": left, "done": done, "target": target, "text": text}
    change = sound_change(band_z, mtype, band_db)
    clf = {k: classifier[k] for k in ("says", "p_faulty", "confidence")} if classifier else None
    why = {"risk": round(risk, 2), "change": change, "classifier": clf}
    if not flagged:
        return {"kind": "normal", "risk": round(risk, 2), "text": say(SAY_OK).format(m=name),
                "why": {**why, "change": None}, "why_text": why_text({**why, "change": None})}  # fmt: skip
    even = band_db is not None and (adapt.noisy_shed(band_db) or adapt.noisy_shed([-d for d in band_db]))
    if not confirmed:
        text = say(SAY_CONFIRM).format(m=name) + (" " + say(SAY_NOISE) if even else "")
        return {"kind": "confirm", "risk": round(risk, 2), "even_change": even, "text": text,
                "why": why, "why_text": why_text(why)}  # fmt: skip
    faults = (change or {}).get("faults") or []
    names = [kb["faults"][f]["name"].get(lang) or kb["faults"][f]["name"]["en"] for f in faults]
    lines = [say(SAY_OFF).format(m=name)]
    if even:  # twice, from a re-placed phone: still say it, but a louder shed can do this too
        lines.append(say(SAY_EVEN_TWICE))
    if names:  # a guess, said to be one, then who confirms it
        lines += [say(SAY_LIKELY).format(fault=" / ".join(names)), say(SAY_MECHANIC)]
    else:
        lines.append(say(SHOW_MECHANIC))
    return {"kind": "off", "risk": round(risk, 2), "even_change": even, "change": change, "likely": faults, "likely_names": names,
            "text": " ".join(lines), "why": why, "why_text": why_text(why)}  # fmt: skip


HEALTH_WORD = {  # server/health.py STATUS_FOR, in plain words
    "en": {"normal": "healthy", "watch": "watch it", "inspect": "get it inspected", "repair_soon": "repair soon",
           "urgent": "urgent: get it checked today", "learning": "learning its normal"},
    "hi": {"normal": "ठीक", "watch": "नज़र रखें", "inspect": "जाँच करवाएँ", "repair_soon": "जल्दी मरम्मत करवाएँ",
           "urgent": "ज़रूरी: आज ही जाँच करवाएँ", "learning": "सामान्य आवाज़ सीख रहे हैं"},
}  # fmt: skip
HEALTH_HEAD = {"en": "Machine health", "hi": "मशीन की सेहत"}


def health_line(health: dict[str, Any], risk: float | None, lang: str) -> str | None:
    """One line on the machine's health after this check: its status in words and the detector against its alarm."""
    st = health.get("status")
    if not st:
        return None
    lg = "hi" if lang == "hi" else "en"
    word = HEALTH_WORD[lg].get(str(st), str(st))
    score = f" · {risk:.2f}× alarm" if risk is not None and risk < 100 else " · >100× alarm" if risk else ""
    return f"{HEALTH_HEAD[lg]}: {word}{score}"


ACTIVE: "PhoneChecks | None" = None  # this process's phone checks, for link_for (the planner's tools)


class Motion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    available: bool = False  # false: no motion sensor, or permission refused (iOS asks)
    rate_hz: float | None = Field(default=None, ge=0, le=2000)  # measured on the phone, not assumed
    n: int = Field(default=0, ge=0, le=100_000)
    rms: float | None = Field(default=None, ge=0, le=200)  # m/s^2, gravity removed
    moved: bool = False


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    phase: str = Field(pattern="^(learn|healthy|coin)$")
    n: int = Field(default=0, ge=0, le=50)


class PhoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motion: Motion = Motion()
    trial: Trial | None = None


class SessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine: str = Field(min_length=1, max_length=64)
    device: str = Field(min_length=1, max_length=64)
    token: str | None = Field(default=None, max_length=128)


def base_url(request: Request | None = None) -> str | None:
    """Where a phone reaches this server: PUBLIC_BASE_URL or a running ngrok tunnel, else the request's."""
    got = public_base()
    if got:
        return got.rstrip("/")
    if request is None:
        return None
    base = str(request.base_url).rstrip("/")
    if request.headers.get("x-forwarded-proto") == "https" and base.startswith("http://"):
        base = "https://" + base[7:]  # a tunnel (cloudflared, ngrok) ends TLS before it reaches this server
    return base


def link_for(mid: str) -> str | None:
    """The machine's check link for a message (needs PUBLIC_BASE_URL or a tunnel: a phone cannot open 127.0.0.1)."""
    base = public_base()
    if ACTIVE is None or not base or mid not in ACTIVE.b.c.machines:
        return None
    return ACTIVE.link(mid, base)


def windows(audio: np.ndarray, sr: int) -> list[np.ndarray]:
    n = int(WINDOW_S * sr)
    return [audio[i * n : (i + 1) * n] for i in range(len(audio) // n)][:WINDOWS]


class LockedDB:
    """The brain's one SQLite connection, shared by every request thread: each statement runs and is read to the
    end under the brain's lock, so two requests at once (the phone's check and the 3D view's refresh) can never
    interleave on it ("bad parameter or other API misuse", rows cut short)."""

    class _Done:
        def __init__(self, rows: list[Any], lastrowid: int | None) -> None:
            self.rows, self.lastrowid = rows, lastrowid

        def fetchone(self) -> Any:
            return self.rows[0] if self.rows else None

        def fetchall(self) -> list[Any]:
            return self.rows

        def __iter__(self) -> Any:
            return iter(self.rows)

    def __init__(self, db: Any, lock: Any) -> None:
        self.db, self.lock = db, lock

    def execute(self, sql: str, params: Any = ()) -> "LockedDB._Done":
        with self.lock:
            cur = self.db.execute(sql, params)
            return self._Done(cur.fetchall(), cur.lastrowid)

    def executescript(self, sql: str) -> None:
        with self.lock:
            self.db.executescript(sql)

    def commit(self) -> None:
        with self.lock:
            self.db.commit()


class PhoneChecks:
    def __init__(self, brain: Any) -> None:
        global ACTIVE
        self.b = brain
        self.lock = getattr(brain, "lock", None) or threading.RLock()
        self.db = LockedDB(brain.store.db, self.lock)
        self.db.executescript(SCHEMA)
        self.db.commit()
        self.evidence: dict[str, dict[str, Any]] = {}  # machine -> the last check's band dB and classifier
        ACTIVE = self

    # ------------------------------------------------------------------ stickers
    def _meta(self, k: str) -> str | None:
        r = self.db.execute("SELECT v FROM phone_meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None

    def _set_meta(self, k: str, v: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO phone_meta (k, v) VALUES (?,?)", (k, v))
        self.db.commit()

    def secret(self) -> bytes:
        """DHADKAN_STICKER_SECRET from .env, else one made once and kept in this server's database (printed
        stickers keep working after a restart)."""
        got = env.get("DHADKAN_STICKER_SECRET") or self._meta("sticker_secret")
        if not got:
            got = secrets.token_hex(32)
            self._set_meta("sticker_secret", got)
        return got.encode()

    def token(self, mid: str) -> str:
        return hmac.new(self.secret(), f"sticker:{mid}".encode(), hashlib.sha256).hexdigest()[:32]

    def token_ok(self, mid: str, token: str | None) -> bool:
        return bool(token) and hmac.compare_digest(self.token(mid), str(token))

    def link(self, mid: str, base: str) -> str:
        return f"{base}/record?m={quote(mid)}#t={self.token(mid)}"

    def app_link(self, mid: str, base: str) -> str:
        """The whole app on the phone, with the "Record with phone" panel open on this machine."""
        return f"{base}/?panel=record&rm={quote(mid)}#t={self.token(mid)}"

    def stickers(self, base: str) -> list[dict[str, Any]]:
        import segno

        out = []
        for mid, m in self.b.c.machines.items():
            url = self.link(mid, base)
            svg = segno.make(url, error="m").svg_inline(scale=4, dark="#000", light="#fff", border=2)
            out.append({"id": mid, "name": m["name"], "name_local": m.get("name_local"), "factory": m["factory"],
                        "type": m["type"], "url": url, "qr_svg": svg})  # fmt: skip
        return out

    # ------------------------------------------------------------------ state
    def is_phone(self, mid: str) -> bool:
        f = self.b.feed
        return f.is_live(mid) and (f.rows.get(mid) or {}).get("source") == "phone"

    def state(self, mid: str) -> dict[str, Any]:
        f = self.b.feed
        if not self.is_phone(mid):
            return {"phone": False, "checks": {"done": 0, "target": BASELINE_CHECKS}}
        try:
            st = f.status(mid)
        except KeyError:  # its normal is being set up (or the demo just restarted): not checked by phone yet
            return {"phone": False, "checks": {"done": 0, "target": BASELINE_CHECKS}}
        done = (
            min(BASELINE_CHECKS, st["progress"]["clips"] // WINDOWS)
            if st["state"] == "learning"
            else BASELINE_CHECKS
        )
        last = self.history(mid, last=1)
        return {"phone": True, "state": st["state"], "checks": {"done": done, "target": BASELINE_CHECKS},
                "device": st["device"], "learn_label": st["label"], "urgency": st["urgency"],
                "last": last[-1] if last else None}  # fmt: skip

    def machines(self) -> list[dict[str, Any]]:
        c = self.b.c
        return [{"id": mid, "name": m["name"], "name_local": m.get("name_local"), "factory": m["factory"],
                 "type": m["type"], "recorder": self.b.feed.is_live(mid) and not self.is_phone(mid),
                 **self.state(mid)} for mid, m in c.machines.items()]  # fmt: skip

    def history(self, mid: str, last: int = 20) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM phone_checks WHERE machine=? ORDER BY id DESC LIMIT ?", (mid, last)
        ).fetchall()
        return [self._row(r) for r in reversed(rows)]

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        d = dict(r)
        for k in ("window_risks", "quality", "motion"):
            d[k] = json.loads(d[k] or "null")
        d["flagged"], d["other_phone"] = bool(d["flagged"]), bool(d["other_phone"])
        return d

    # ------------------------------------------------------------------ one check
    def check(self, mid: str, audio: np.ndarray, sr: int, device: str, seq: int, ts: float | None,
              phone: PhoneIn) -> dict[str, Any]:  # fmt: skip
        out = self._check(mid, audio, sr, device, seq, ts, phone)
        if not out["duplicate"]:
            self.keep_audio(mid, audio, learning=out["check"]["risk"] is None)
        if not out["duplicate"] and not public.on():  # the public site sends no WhatsApp (server/public.py)
            out["whatsapp"] = self.tell(mid, out)
        return out

    def _check(self, mid: str, audio: np.ndarray, sr: int, device: str, seq: int, ts: float | None,
               phone: PhoneIn) -> dict[str, Any]:  # fmt: skip
        b, f = self.b, self.b.feed
        if mid not in b.c.machines:
            raise KeyError(mid)
        if phone.motion.moved:
            raise ValueError("the phone moved during the check: place it on the motor and check again")
        if len(audio) < MIN_CHECK_S * sr:
            raise ValueError(f"a phone check is {CHECK_S:.0f} seconds; this one was {len(audio) / sr:.1f}")
        dup = self.db.execute("SELECT * FROM phone_checks WHERE device=? AND seq=?", (device, seq)).fetchone()
        if dup is not None:
            return self._out(mid, self._row(dup), duplicate=True)
        if f.is_live(mid) and not self.is_phone(mid):
            raise PermissionError("the live recorder feeds this machine; stop it there first")
        if not f.is_live(mid):
            f.start(mid, device, quick=True, target=BASELINE_CHECKS * WINDOWS, source="phone")
        learned_by = f.rows[mid].get("device")
        res = f.readings(mid, windows(audio, sr), device, seq, ts=ts)
        self.evidence[mid] = {"band_db": self.band_db(mid, audio),
                              "classifier": (b.health.get(mid) or {}).get("classifier")}  # fmt: skip
        st = f.status(mid)
        risk = (
            res.get("risk") if st["state"] == "monitoring" and res.get("observation") != "learning" else None
        )
        flagged = risk is not None and risk >= 1.0
        tr = phone.trial
        cur = self.db.execute(
            "INSERT INTO phone_checks (machine, device, seq, ts, state, risk, flagged, window_risks, quality, motion,"
            " other_phone, trial, phase, n) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, device, seq, time.time(), res.get("observation"), risk, int(flagged),
             json.dumps(res.get("window_risks") or []), json.dumps(res.get("quality")),
             json.dumps(phone.motion.model_dump()), int(learned_by != device),
             tr.id if tr else None, tr.phase if tr else None, tr.n if tr else None),
        )  # fmt: skip
        self.db.commit()
        row = self._row(self.db.execute("SELECT * FROM phone_checks WHERE id=?", (cur.lastrowid,)).fetchone())
        self.evidence[mid]["confirmed"] = self.confirmed(mid, row) if flagged else True
        if risk is not None and b.store.open_case(mid):  # the planner's fresh recording, or new evidence
            b.ingest("owner_voice_note", machine=mid, factory=b.c.machines[mid]["factory"], source="phone",
                     payload={"text": "", "risk": round(float(risk), 3), "channel": "phone_check", "check": row["id"]},
                     idem=f"phone_check:{device}:{seq}")  # fmt: skip
        return self._out(mid, row, duplicate=False)

    def confirmed(self, mid: str, row: dict[str, Any]) -> bool:
        """Was the scored check before this one, within CONFIRM_WINDOW_S, also flagged? (verdict(): one flagged
        check asks for a re-placed second check; two in a row say "sounds off".)"""
        prev = self.db.execute(
            "SELECT flagged, ts FROM phone_checks WHERE machine=? AND id<? AND risk IS NOT NULL ORDER BY id DESC LIMIT 1",
            (mid, row["id"]),
        ).fetchone()
        return prev is not None and bool(prev["flagged"]) and row["ts"] - prev["ts"] <= CONFIRM_WINDOW_S

    def _out(self, mid: str, row: dict[str, Any], duplicate: bool) -> dict[str, Any]:
        h = self.b.health.get(mid, {})
        say = {lang: self.say(mid, row["risk"], row["flagged"], lang) for lang in ("en", "hi")}
        return {"verdict": say["en"], "verdict_hi": say["hi"], "duplicate": duplicate, "check": row, "machine": mid, "name": self.b.c.machines[mid]["name"],
                "risk": row["risk"], "flagged": row["flagged"], "other_phone": row["other_phone"],
                "health": {k: h.get(k) for k in ("status", "urgency", "confidence")},
                "label": LIVE_PHONE, "accel_note": ACCEL_NOTE, **self.state(mid)}  # fmt: skip

    def band_db(self, mid: str, audio: np.ndarray) -> list[float] | None:
        """Per mel band: this check's loudness minus the machine's learned normal, in dB."""
        from edge import features
        from edge.summary import S

        v = self.b.base.versions(mid)
        if not v:
            return None
        learned = np.median(self.b.base.vectors(v[-1]["reading_ids"])[:, S.mel_mean], axis=0)
        now = features.log_mel(audio).mean(axis=1)
        return np.round(10.0 * (now - learned), 1).tolist()

    def say(self, mid: str, risk: float | None, flagged: bool, lang: str) -> dict[str, Any]:
        m = self.b.c.machines[mid]
        st = self.state(mid)
        ev = self.evidence.get(mid) or {}
        return verdict(self.name_in(mid, lang), m["type"], risk, flagged, st["checks"]["done"], st["checks"]["target"],
                       (self.b.live.cache.get(mid) or {}).get("band_z"), lang, ev.get("band_db"),
                       ev.get("classifier"), confirmed=ev.get("confirmed", True))  # fmt: skip

    # ------------------------------------------------------------------ the verdict on WhatsApp
    def name_in(self, mid: str, lang: str) -> str:
        """The machine's local name (in its factory's language) only for that language, else its name."""
        m = self.b.c.machines[mid]
        local = m.get("name_local")
        flang = self.b.c.factories[m["factory"]].get("language")
        same = lang == flang or (lang in ("hi", "hi_latn") and flang in ("hi", "hi_latn"))
        return local if local and same and lang != "hi_latn" else m["name"]

    def alert_to(self) -> dict[str, Any]:
        """Who hears about a phone check: the number and language set on the site's "Record with phone" panel,
        else Demo mode's number and language."""
        got = json.loads(self._meta("alert_to") or "{}")
        alerts = self.b.live.alerts
        demo_to = next(iter(alerts.contact_override.values()), None) or env.get("DHADKAN_DEMO_TO")
        demo_lang = next(iter(alerts.lang_override.values()), None)
        return {"to": got.get("to") or demo_to, "lang": got.get("lang") or demo_lang,
                "set_here": bool(got.get("to"))}  # fmt: skip

    def set_alert_to(self, to: str | None, lang: str | None) -> dict[str, Any]:
        self._set_meta("alert_to", json.dumps({"to": (to or "").strip() or None, "lang": lang or None}))
        return self.alert_to()

    def tell(self, mid: str, out: dict[str, Any], to: str | None = None, lang: str | None = None
             ) -> dict[str, Any] | None:  # fmt: skip
        """Send the check on WhatsApp the way Demo mode sends an alert, in the chosen language (all 31).

        `to` given: the owner pressed "Send on WhatsApp" on the panel; this check goes to that number now.
        Otherwise (after every check, automatically): to the number set for every check on the panel; with none
        set, only a check that sounds off, to the owner on file. Demo mode's number is not used here: a phone
        check is not part of the demo. Nothing is sent when no number is known. See package() for what goes.
        """
        alerts = self.b.live.alerts
        m = self.b.c.machines[mid]
        target = self.alert_to()
        off = out["verdict"]["kind"] == "off"
        if to is None:
            to = target["to"] if target["set_here"] else None
            lang = lang or (target["lang"] if target["set_here"] else None)
            if not to:
                if not off:
                    return None
                from .wa_loops import owner_phone

                to = owner_phone(alerts, m["factory"], mid)
        lang = lang or alerts.owner_lang(mid)
        lang = lang if lang in diagnosis.LANGS else "en"
        pkg = self.package(mid, out, lang)
        a = alerts.notifier.send(machine=mid, factory=m["factory"], severity=pkg["severity"], to=to, lang=lang,
                                 body=pkg["body"], media=pkg["media"] + (pkg["voice"] or []),
                                 message_id=pkg["message_id"], kind=pkg["kind"], template=pkg["template"],
                                 buttons=pkg["buttons"])  # fmt: skip
        if pkg["voice"] is None and pkg["voice_wait"] is not None:  # the voice note follows on its own

            def follow() -> None:
                pkg["voice_wait"].join()
                if got := pkg["voice_wait"].result:
                    alerts.notifier.send(machine=mid, factory=m["factory"], severity=pkg["severity"], to=to,
                                         lang=lang, body="", media=got, kind="voice", parent=a.get("id"))  # fmt: skip

            threading.Thread(target=follow, daemon=True).start()
        self.b.live.event("phone_check_sent", machine=mid, verdict=pkg["verdict"], status=a.get("status"))
        return {"to": to, "lang": lang, "status": a.get("status"), "id": a.get("id"), "body": pkg["body"],
                "kind": pkg["kind"], "media": [x.get("mime") for x in pkg["media"]],
                "voice": bool(pkg["voice"]) or pkg["voice_wait"] is not None, "buttons": pkg["buttons"],
                "message_id": pkg["message_id"]}  # fmt: skip

    def package(self, mid: str, out: dict[str, Any], lang: str) -> dict[str, Any]:
        """What Demo mode's alert carries, built from this real recording instead of the simulator:
        the alert text in the owner's language (diagnosis card when it sounds off: fault, part, ₹ from
        server/faults.yaml, the disclaimer), why in numbers and the machine's health; the before (its learned
        normal) / now clip and the spectrogram picture; the voice note; and, when it sounds off, the reply
        buttons with an approval question logged, so "1" books the mechanic through the same path."""
        from .notify import policy

        alerts = self.b.live.alerts
        m = self.b.c.machines[mid]
        v = self.say(mid, out["risk"], out["flagged"], lang)
        off = v["kind"] == "off"
        card = self.card(mid, v, lang) if off else None
        sev = card["severity"]["level"] if card else "phone_check"
        lines = [f"Dhadkan · {LIVE_PHONE}", v["text"]]
        spoken = [v["text"]]
        if card is not None and card.get("fault"):
            msg = diagnosis.message(card, self.name_in(mid, lang), 0, lang)
            lines.append(msg)
            spoken.append(msg)
        if v.get("why_text"):
            lines.append(f"({v['why_text']})")
        if hl := health_line(out.get("health") or {}, out["risk"], lang):
            lines.append(hl)
        if off and (link := link_for(mid)):
            lines.append(f"{OPEN_LINK.get(lang, OPEN_LINK['en'])} {link}")
        template = (policy.TEMPLATES.get(sev) or "alert") if card else f"phone_{v['kind']}"
        voice, wait = alerts._voice_in_time(template, mid, lang, "\n".join(spoken))
        return {"verdict": v["kind"], "severity": sev, "body": "\n".join(lines), "media": self.media(mid, v),
                "voice": voice, "voice_wait": wait, "kind": "alert" if card else "phone_check",
                "template": policy.TEMPLATES.get(sev) if card else None,
                "buttons": policy.BUTTONS.get(lang) if card else None,
                "message_id": self.ask(mid, m["factory"], lang, "\n".join(lines)) if card else None}  # fmt: skip

    def card(self, mid: str, v: dict[str, Any], lang: str) -> dict[str, Any] | None:
        """Demo mode's diagnosis card for a check that sounds off. The fault is named only when the band that
        changed points to one fault; two candidates stay unnamed (the card says a mechanic should look)."""
        m = self.b.c.machines[mid]
        likely = v.get("likely") or []
        fault = likely[0] if len(likely) == 1 else None
        row = {"id": mid, "type": m["type"], "status": "alarm", "known_fault": None, "forecast": {},
               "days_at_fault": 0.0}  # fmt: skip
        hours = self.b.c.cfg.get("service_hours", {}).get(m["type"], 2000)
        return diagnosis.card(row, m["factory"], fault, m.get("motor_hp", 2), hours, lang)

    def latest_card(self, mid: str, lang: str) -> dict[str, Any] | None:
        """The card of the machine's latest check, when it sounds off (reply 3 = details, the repair loop)."""
        rows = self.history(mid, 1)
        if not rows or not rows[-1]["flagged"]:
            return None
        lang = lang if lang in diagnosis.LANGS else "en"
        c = self.card(mid, self.say(mid, rows[-1]["risk"], True, lang), lang)
        if c is not None:
            c["coverage"] = self.b.live.alerts.coverage(mid, c)
        return c

    def ask(self, mid: str, factory: str, lang: str, body: str) -> int:
        """The owner's approval question for this alert, logged like the agent's (messages table): "1" approves
        a mechanic's visit and nothing else; the repair loop starts only from that logged yes."""
        from .agent import DAYS

        db = LockedDB(self.b.c.db, self.lock)
        cur = db.execute(
            "INSERT INTO messages (run_id, ts, factory, language, body, ask) VALUES (?,?,?,?,?,?)",
            (
                "phone_check",
                self.b.c.now().isoformat(timespec="minutes"),
                factory,
                lang,
                body,
                f"{mid}|{DAYS[0]}",
            ),
        )
        db.commit()
        return int(cur.lastrowid or 0)

    # ------------------------------------------------------------------ the recording itself
    @staticmethod
    def _audio_path(mid: str, which: str) -> Any:
        from .owner_alerts import ALERT_DIR

        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in mid)
        return ALERT_DIR / "phone" / f"{safe}_{which}.npy"

    def keep_audio(self, mid: str, audio: np.ndarray, learning: bool) -> None:
        """Keep the first learning check (the machine's normal, for "before") and the latest check ("now")."""
        try:
            normal = self._audio_path(mid, "normal")
            normal.parent.mkdir(parents=True, exist_ok=True)
            x = np.asarray(audio, np.float32)
            if learning and not normal.exists():
                np.save(normal, x)
            np.save(self._audio_path(mid, "now"), x)
        except OSError:  # a full disk must not lose the check itself
            pass

    def forget_audio(self, mid: str) -> None:
        for which in ("normal", "now"):
            self._audio_path(mid, which).unlink(missing_ok=True)

    def media(self, mid: str, v: dict[str, Any]) -> list[dict[str, Any]]:
        """The before/now clip (its learned normal, then this recording) and the spectrogram picture, the band
        that changed tinted, as Demo mode sends them."""
        from .notify import media
        from .owner_alerts import ALERT_DIR

        normal, now = self._audio_path(mid, "normal"), self._audio_path(mid, "now")
        if not (normal.exists() and now.exists()):
            return []
        try:
            before, latest = np.load(normal), np.load(now)
            stem = ALERT_DIR / f"phone_{normal.stem.removesuffix('_normal')}_{int(time.time())}"
            clip, png = stem.with_suffix(".ogg"), stem.with_suffix(".png")
            clip.write_bytes(media.before_now_clip(before, latest, 1.0))
            bands = (v.get("change") or {}).get("bands")
            png.write_bytes(media.spectrogram_png(before, latest, tuple(bands) if bands else None))
        except (OSError, ValueError):
            return []
        base = env.get("PUBLIC_BASE_URL") or public_base()
        return [
            {"path": str(clip), "mime": "audio/ogg", "caption": "",
             "public_url": f"{base}/api/alert-media/{clip.name}" if base else None},
            {"path": str(png), "mime": "image/png", "caption": "before | now",
             "public_url": f"{base}/api/alert-media/{png.name}" if base else None},
        ]  # fmt: skip

    # ------------------------------------------------------------------ fan trial
    def trial(self, trial_id: str) -> dict[str, Any]:
        rows = [self._row(r) for r in self.db.execute(
            "SELECT * FROM phone_checks WHERE trial=? ORDER BY id", (trial_id,))]  # fmt: skip
        return summarise_trial(trial_id, rows)

    # ------------------------------------------------------------------ the daily reminder
    def flagged(self) -> dict[str, list[str]]:
        """Phone-checked machines that need another look, by factory."""
        out: dict[str, list[str]] = {}
        for mid, m in self.b.c.machines.items():
            if not self.is_phone(mid):
                continue
            urg = (self.b.health.get(mid) or {}).get("urgency")
            case = self.b.store.open_case(mid)
            asked = ((case or {}).get("context", {}).get("rerecord") or {}).get("status") == "asked"
            if urg in FLAGGED or asked:
                out.setdefault(m["factory"], []).append(mid)
        return out

    def reminder(self, base: str | None) -> list[dict[str, Any]]:
        """The messages today's reminder would send: one per factory with flagged phone-checked machines."""
        from .wa_loops import owner_phone

        alerts = self.b.live.alerts
        out = []
        for fac, mids in self.flagged().items():
            lang = alerts.owner_lang(mids[0])
            lines = [REMIND.get(lang, REMIND["en"])]
            for mid in mids:
                name = self.b.c.machines[mid].get("name_local") or self.b.c.machines[mid]["name"]
                lines.append(f"- {name}: {self.link(mid, base)}" if base else f"- {name}")
            out.append({"factory": fac, "machines": mids, "lang": lang, "to": owner_phone(alerts, fac, mids[0]),
                        "body": "\n".join(lines)})  # fmt: skip
        return out

    def send_reminder(self, base: str | None, now: float | None = None) -> list[dict[str, Any]]:
        alerts = self.b.live.alerts
        day = datetime.fromtimestamp(now if now is not None else time.time()).date().isoformat()
        sent = []
        for msg in self.reminder(base):
            a = alerts.notifier.send(machine=msg["machines"][0], factory=msg["factory"], severity="reminder",
                                     to=msg["to"], lang=msg["lang"], body=msg["body"], kind="phone_reminder")  # fmt: skip
            self._set_meta(f"reminded:{msg['factory']}", day)
            sent.append({**msg, "alert": a.get("id"), "status": a.get("status")})
        self.b.live.event("phone_reminder", factories=[m["factory"] for m in sent])
        return sent

    def tick(self, now: float | None = None) -> list[dict[str, Any]]:
        """Called about once a minute (server/app.Hub.loop): the day's reminder once its hour has come."""
        t = now if now is not None else time.time()
        d = datetime.fromtimestamp(t)
        try:
            hour = int(env.get("DHADKAN_REMINDER_HOUR") or REMINDER_HOUR)
        except ValueError:
            hour = REMINDER_HOUR
        if hour < 0 or d.hour < hour:  # a negative hour switches the reminder off
            return []
        day = d.date().isoformat()
        due = [f for f in self.flagged() if self._meta(f"reminded:{f}") != day]
        if not due:
            return []
        return [m for m in self.send_reminder(public_base(), now=t) if m["factory"] in due]


def summarise_trial(trial_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Catch rate (coin checks flagged) and false alarms (healthy checks flagged). Learning checks are not
    scored. Counts only, from the stored checks; nothing is filled in when a phase has no checks."""
    scored = {p: [r for r in rows if r["phase"] == p and r["risk"] is not None] for p in ("healthy", "coin")}
    caught = sum(r["flagged"] for r in scored["coin"])
    false = sum(r["flagged"] for r in scored["healthy"])

    def said_off(
        xs: list[dict[str, Any]],
    ) -> int:  # flagged twice in a row: what the owner is told is "sounds off"
        return sum(1 for a, b in itertools.pairwise(xs) if a["flagged"] and b["flagged"])

    return {"trial": trial_id, "checks": rows,
            "learn": sum(1 for r in rows if r["phase"] == "learn"),
            "healthy": {"n": len(scored["healthy"]), "flagged": false,
                        "risks": [round(r["risk"], 3) for r in scored["healthy"]]},
            "coin": {"n": len(scored["coin"]), "flagged": caught, "risks": [round(r["risk"], 3) for r in scored["coin"]]},
            "catch_rate": f"{caught}/{len(scored['coin'])}" if scored["coin"] else None,
            "said_off": {p: said_off(scored[p]) for p in ("healthy", "coin")},
            "false_alarms": f"{false}/{len(scored['healthy'])}" if scored["healthy"] else None,
            "machine": rows[0]["machine"] if rows else None,
            "devices": sorted({r["device"] for r in rows}),
            "accel_rate_hz": sorted({round(r["motion"]["rate_hz"]) for r in rows
                                     if r["motion"] and r["motion"].get("rate_hz")})}  # fmt: skip


def router(brain: Any) -> APIRouter:
    r = APIRouter(prefix="/api/phone")
    ph: PhoneChecks = brain.phone

    def known(mid: str) -> None:
        if mid not in brain.c.machines:
            raise HTTPException(404, "unknown machine")

    @r.get("/machines")
    def machines() -> dict[str, Any]:
        return {"machines": ph.machines(), "baseline_checks": BASELINE_CHECKS, "check_s": CHECK_S,
                "label": LIVE_PHONE, "accel_note": ACCEL_NOTE}  # fmt: skip

    @r.post("/session")
    def session(body: SessionIn, request: Request) -> dict[str, Any]:
        known(body.machine)
        if not ph.token_ok(body.machine, body.token):
            try:
                auth.owner_or_demo(request)
            except HTTPException as e:
                raise HTTPException(401, "scan the machine's sticker (its link carries the key)") from e
        return {**KEYS.issue(body.device, body.machine), "machine": body.machine,
                "name": brain.c.machines[body.machine]["name"], **ph.state(body.machine)}  # fmt: skip

    @r.get("/stickers", dependencies=[Depends(auth.owner_or_demo)])
    def stickers(request: Request) -> dict[str, Any]:
        base = base_url(request) or ""
        return {"base": base, "public": bool(public_base()), "stickers": ph.stickers(base)}

    class AlertToIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        to: str | None = Field(default=None, max_length=32)
        lang: str | None = Field(default=None, max_length=16)

    @r.get("/link", dependencies=[Depends(auth.owner_or_demo)])
    def link(request: Request, machine: str | None = None) -> dict[str, Any]:
        """The "Record with phone" panel: the https link a phone can open (a tunnel), its QR code, and who hears
        the verdict on WhatsApp."""
        import segno

        local = base_url(request) or ""
        # the public website is already https: its own address is the phone's link (no tunnel, no computer)
        base = public_base() or (local if public.on() and local.startswith("https://") else None)
        mids = [m for m in ph.machines() if not m["recorder"]]
        mid = machine if machine in brain.c.machines else (next(iter(brain.live.alerts.contact_override), None)
                                                            or (mids[0]["id"] if mids else None))  # fmt: skip
        url = ph.app_link(mid, base) if base and mid else None
        qr = (
            segno.make(url, error="m").svg_inline(scale=5, dark="#111", light="#fff", border=2)
            if url
            else None
        )
        alert = ph.alert_to()
        if auth.current(request)["role"] != "owner":  # a visitor's browser never gets the number set here
            alert = {**alert, "to": None}
        return {"public": base, "https": bool(base and base.startswith("https://")), "local": local,
                "machine": mid, "url": url, "qr_svg": qr, "alert": alert, "site_public": public.on(),
                "machines": [{k: m.get(k) for k in ("id", "name", "factory", "type", "phone", "state", "checks")}
                             for m in mids],
                "how": "no https link: run the tunnel on this computer (make tunnel / .\\dev.ps1 tunnel)"
                if not base else None}  # fmt: skip

    @r.post("/alert-to")
    def alert_to(body: AlertToIn, request: Request) -> dict[str, Any]:
        # who hears every check: the owner only once an owner code is set (a visitor's phone must not redirect it)
        auth.require(request, "owner") if auth.public_owner_key() else auth.owner_or_demo(request)
        if public.on():
            raise HTTPException(503, WA_OFF_PUBLIC)
        if body.lang and body.lang not in diagnosis.LANGS:
            raise HTTPException(422, "unknown language")
        return ph.set_alert_to(body.to, body.lang)

    class SendIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        machine: str = Field(min_length=1, max_length=64)
        to: str = Field(min_length=8, max_length=32, pattern=r"^[+0-9 ()-]+$")
        lang: str | None = Field(default=None, max_length=16)

        @field_validator("to", mode="before")
        @classmethod
        def bare_number(cls, v: Any) -> Any:
            # the number box is seeded from the number on file, which may be stored as "whatsapp:+91..."
            return v.strip().removeprefix("whatsapp:").strip() if isinstance(v, str) else v

    sends: dict[str, list[float]] = {}  # device -> when it sent (the recording phone's own sends)

    def may_send(request: Request, raw: bytes, mid: str, row: dict[str, Any]) -> None:
        """The owner sends any check. Another phone (no owner code) may send only the check it just recorded:
        the request is signed with that phone's session key, the check is that phone's and at most
        SEND_WINDOW_S old, and one phone sends at most SEND_PER_HOUR times an hour. Everything else stays
        owner-only (the number box for every check, papers, bookings)."""
        try:
            auth.require(request, "owner")
            return
        except HTTPException as e:
            if e.status_code not in (401, 403) or not request.headers.get("X-Dhadkan-Sig"):
                raise
        dev = KEYS.verify(request.headers, raw, mid)
        if row["device"] != dev:
            raise HTTPException(403, "only the phone that made this recording can send it")
        if time.time() - float(row["ts"]) > SEND_WINDOW_S:
            raise HTTPException(403, "this recording is too old to send from this phone: record again")
        now = time.time()
        recent = [t for t in sends.get(dev, []) if now - t < 3600]
        if len(recent) >= SEND_PER_HOUR:
            raise HTTPException(429, f"this phone has sent {SEND_PER_HOUR} times this hour: try again later")
        sends[dev] = [*recent, now]

    @r.post("/send")
    async def send(request: Request) -> dict[str, Any]:
        """ "Send on WhatsApp" under a check: the machine's latest check, as a full alert, to this number."""
        if public.on():
            raise HTTPException(503, WA_OFF_PUBLIC)
        raw = await request.body()
        try:
            body = SendIn.model_validate_json(raw)
        except ValueError as e:
            raise HTTPException(422, "bad request: machine, to (a phone number) and lang") from e
        known(body.machine)
        if sum(ch.isdigit() for ch in body.to) < 10:
            raise HTTPException(422, "a WhatsApp number has at least 10 digits")
        if body.lang and body.lang not in diagnosis.LANGS:
            raise HTTPException(422, "unknown language")
        rows = ph.history(body.machine, 1)
        if not rows:
            raise HTTPException(409, "record the machine first")
        may_send(request, raw, body.machine, rows[-1])
        return await run_in_threadpool(send_now, body, rows[-1])

    def send_now(body: SendIn, row: dict[str, Any]) -> dict[str, Any]:
        out = ph._out(body.machine, row, duplicate=False)
        got = ph.tell(body.machine, out, to=body.to.strip(), lang=body.lang)
        return {"sent": got}

    @r.get("/checks/{machine}")
    def checks(machine: str, last: int = 20) -> dict[str, Any]:
        known(machine)
        rows = ph.history(machine, max(1, min(last, 200)))
        return {
            "machine": machine,
            **ph.state(machine),
            "checks": rows,
            "verdict": (last := ph._out(machine, rows[-1], duplicate=False) if rows else None)
            and last["verdict"],
            "health": last["health"] if last else None,
        }

    @r.get("/trial/{trial_id}")
    def trial(trial_id: str) -> dict[str, Any]:
        return ph.trial(trial_id[:32])

    @r.get("/reminder", dependencies=[Depends(auth.owner_or_demo)])
    def reminder_preview() -> dict[str, Any]:
        return {"messages": ph.reminder(public_base())}

    @r.post("/reminder", dependencies=[Depends(auth.owner_or_demo)])
    def reminder_send() -> dict[str, Any]:
        return {"sent": ph.send_reminder(public_base())}

    return r
