"""Round trip for voice-note replies on THIS machine: a spoken reply is synthesised (the language's voice from
server/voice.py), heard by each speech-to-text engine (server/stt.py), and understood (server/voice_reply.py).

    python -m scripts.voice_reply_eval                 every language below (.\\dev.ps1 voice-reply-eval)
    python -m scripts.voice_reply_eval hi ta bn        only these

SYNTHETIC: the voices are text-to-speech, in a quiet room, not owners on a factory floor. A pass here shows the
pipeline works in that language; it does not show real-world accuracy, which needs recordings of real owners
(docs/VOICE_REPLIES.md). The record goes to docs/runs/voice_reply_<UTC>.json with every transcript.
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime

import numpy as np

from edge.config import ROOT

OUT = ROOT / "data" / "tts" / "voice_reply_eval"
# (what the owner says, intent, when): everyday replies, not the words the lists were written from one by one
PHRASES = {
    "hi": [("हाँ, कल मिस्त्री बुलाओ", "book", "tomorrow"), ("नहीं, अभी मत बुलाओ", "later", None),
           ("मशीन बंद कर दो", "stop", None), ("ठीक है, भेज दो", "book", None)],
    "en": [("Yes, call the mechanic tomorrow", "book", "tomorrow"), ("No, not now", "later", None),
           ("Stop the machine", "stop", None), ("Okay, send someone today", "book", "today")],
    "mr": [("हो, उद्या मिस्त्री बोलवा", "book", "tomorrow"), ("नको, आत्ता नको", "later", None),
           ("मशीन बंद करा", "stop", None)],
    "gu": [("હા, કાલે મિસ્ત્રી બોલાવો", "book", "tomorrow"), ("ના, હમણાં નહીં", "later", None),
           ("મશીન બંધ કરો", "stop", None)],
    "ta": [("ஆமா, நாளைக்கு மெக்கானிக்கை கூப்பிடுங்க", "book", "tomorrow"), ("வேண்டாம், அப்புறம் பார்க்கலாம்", "later", None),
           ("மெஷினை நிறுத்துங்க", "stop", None)],
    "te": [("అవును, రేపు మెకానిక్‌ని పిలవండి", "book", "tomorrow"), ("వద్దు, తర్వాత చూద్దాం", "later", None),
           ("మెషిన్ ఆపండి", "stop", None)],
    "kn": [("ಹೌದು, ನಾಳೆ ಮೆಕ್ಯಾನಿಕ್ ಕರೆಸಿ", "book", "tomorrow"), ("ಬೇಡ, ಆಮೇಲೆ ನೋಡೋಣ", "later", None),
           ("ಮೆಷಿನ್ ನಿಲ್ಲಿಸಿ", "stop", None)],
    "ml": [("ശരി, നാളെ മെക്കാനിക്കിനെ വിളിക്കൂ", "book", "tomorrow"), ("വേണ്ട, പിന്നെ നോക്കാം", "later", None),
           ("മെഷീൻ നിർത്തൂ", "stop", None)],
    "bn": [("হ্যাঁ, কাল মিস্ত্রি ডাকুন", "book", "tomorrow"), ("না, এখন না", "later", None),
           ("মেশিন বন্ধ করুন", "stop", None)],
    "pa": [("ਹਾਂ ਜੀ, ਕੱਲ੍ਹ ਮਿਸਤਰੀ ਬੁਲਾਓ", "book", "tomorrow"), ("ਨਹੀਂ, ਹੁਣ ਨਹੀਂ", "later", None),
           ("ਮਸ਼ੀਨ ਬੰਦ ਕਰੋ", "stop", None)],
    "or": [("ହଁ, କାଲି ମିସ୍ତ୍ରୀଙ୍କୁ ଡାକନ୍ତୁ", "book", "tomorrow"), ("ନାହିଁ, ପରେ", "later", None),
           ("ମେସିନ ବନ୍ଦ କରନ୍ତୁ", "stop", None)],
    "ur": [("ہاں، کل مستری بلاؤ", "book", "tomorrow"), ("نہیں، ابھی نہیں", "later", None),
           ("مشین بند کرو", "stop", None)],
    "ne": [("हजुर, भोलि मिस्त्री बोलाउनुहोस्", "book", "tomorrow"), ("पर्दैन, पछि", "later", None)],
    "as": [("হয়, কাইলৈ মিস্ত্ৰী মাতি আনক", "book", "tomorrow"), ("নালাগে, পিছত", "later", None)],
}  # fmt: skip


def synth(text: str, lang: str) -> tuple[np.ndarray, int, str] | None:
    from server import voice

    for eng in voice.engines_for(lang):
        try:
            got = voice._speak(eng, text, lang, greet=False)  # the reply alone, as an owner says it
        except Exception as e:
            print(f"  {eng}: {type(e).__name__}: {e}"[:160], flush=True)
            continue
        if got:
            return np.concatenate([p["wav"] for p in got["parts"]]), got["sr"], eng
    return None


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("langs", nargs="*")
    args = ap.parse_args()
    import soundfile as sf

    from server import stt, voice_reply

    langs = args.langs or list(PHRASES)
    OUT.mkdir(parents=True, exist_ok=True)
    rows, t0 = [], time.time()
    for lang in langs:
        for i, (text, intent, when) in enumerate(PHRASES[lang]):
            s = synth(text, lang)
            if s is None:
                rows.append({"lang": lang, "said": text, "expect": intent, "tts": None, "error": "no voice"})
                continue
            wav, sr, eng = s
            path = OUT / f"{lang}_{i}.wav"
            sf.write(str(path), wav, sr)
            for asr in stt.engines(lang):
                if asr == "sarvam":
                    continue
                t = time.time()
                got = stt.transcribe(
                    path, lang, skip=tuple(e for e in ("indic-conformer", "whisper") if e != asr)
                )
                u = voice_reply.understand(got["text"], lang, got["heard"])
                ok = u["intent"] == intent
                rows.append({"lang": lang, "said": text, "expect": intent, "expect_when": when, "tts": eng, "stt": asr,
                             "heard": got["text"], "intent": u["intent"], "when": u["when"], "ok": ok,
                             "when_ok": u["when"] == when, "stt_error": next((x.get("error") for x in got["tried"]
                                                                            if x.get("error")), None),
                             "seconds": round(time.time() - t, 2)})  # fmt: skip
                print(
                    f"{lang} {asr:16} {'OK ' if ok else 'MISS'} said={text!r} heard={got['text']!r} -> "
                    f"{u['intent']}",
                    flush=True,
                )
    summary: dict[str, dict[str, str]] = {}
    for r in rows:
        if "stt" in r:
            k = summary.setdefault(r["lang"], {})
            n_ok = sum(x["ok"] for x in rows if x.get("stt") == r["stt"] and x["lang"] == r["lang"])
            n = sum(1 for x in rows if x.get("stt") == r["stt"] and x["lang"] == r["lang"])
            k[r["stt"]] = f"{n_ok}/{n}"
    run = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    rec = {"run_id": run, "mode": "synthetic-tts",
           "note": "TTS voices in a quiet room, not real owners: shows the pipeline works per language, not "
                   "real-world accuracy", "minutes": round((time.time() - t0) / 60, 1),
           "engines": stt.status(), "summary": summary, "rows": rows}  # fmt: skip
    path = ROOT / "docs" / "runs" / f"voice_reply_{run}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
