"""Make the alert voice note in every owner language on THIS machine, and record how it went.

    python -m scripts.voice_samples                    every language (.\\dev.ps1 voice-samples)
    python -m scripts.voice_samples hi ta ur           only these
    python -m scripts.voice_samples --publish hi ta    also copy them to docs/voice-samples/ for the README / PR

Each note is the real thing: the bearing-wear alert rendered by server/diagnosis.message in that language,
read by server/voice.note (the language's engine chain, greeting first, the 30 s cap). Written to
data/tts/samples/<lang>.ogg (git-ignored); the record goes to docs/runs/voice_<UTC>.json: engine, how it
sounds (natural / robotic / none), seconds, synthesis time and real-time factor, and the spoken text.

Quality has no native listener here: the record says which voice spoke, not whether a native speaker finds it
natural. docs/VOICE_NOTES.md asks for that review per language.
"""

import argparse
import json
import shutil
import sys
import time
from datetime import UTC, datetime

from edge.config import ROOT

SAMPLES = ROOT / "data" / "tts" / "samples"
PUBLISH = ROOT / "docs" / "voice-samples"
MACHINE = {"id": "A-G1", "type": "gearbox", "status": "alarm", "known_fault": "bearing",
           "forecast": {"status": "estimate", "low": 6, "high": 12, "crossings": [4, 6, 8, 9, 12, 30]}}  # fmt: skip
LOCAL_NAME = {"hi": "लूम 1", "mr": "लूम 1"}  # as server/owner_alerts.text names machines


def alert_text(lang: str) -> str:
    from server import diagnosis

    c = diagnosis.card(MACHINE, "A", "bearing_wear", hp=2, service_h=1.5, lang=lang)
    return diagnosis.message(c, LOCAL_NAME.get(lang, "Loom 1"), 3, lang)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from server import diagnosis, voice

    ap = argparse.ArgumentParser()
    ap.add_argument("langs", nargs="*", help="language codes (default: all 31)")
    ap.add_argument("--publish", action="store_true", help="copy the notes to docs/voice-samples/")
    args = ap.parse_args()
    langs = args.langs or list(diagnosis.LANGS)
    bad = [x for x in langs if x not in diagnosis.LANGS]
    if bad:
        print("unknown language:", ", ".join(bad))
        return 2
    voice.CACHE = SAMPLES / "cache"  # never mixes with the server's own cache
    SAMPLES.mkdir(parents=True, exist_ok=True)
    rows = {}
    for lang in langs:
        text = alert_text(lang)
        t0 = time.perf_counter()
        v = voice.note("sample_alert", {"lang": lang}, lang, text)
        took = round(time.perf_counter() - t0, 1)
        row = {"chain": voice.chain(lang), "text": text, "synth_s": took}
        if v and v.get("path"):
            out = SAMPLES / f"{lang}.ogg"
            shutil.copyfile(v["path"], out)
            row |= {k: v[k] for k in ("engine", "sounds", "seconds", "sentences", "of", "intro", "spoken")}
            row["rtf"] = round(took / v["seconds"], 2) if v["seconds"] and not v.get("cached") else None
            row["file"] = str(out.relative_to(ROOT))
            if args.publish:
                PUBLISH.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(out, PUBLISH / f"alert_{lang}.ogg")
            print(f"{lang:8} {v['engine']:22} {v['sounds']:8} {v['seconds']:5.1f}s  synth {took}s")
        else:
            row |= {"engine": None, "sounds": "none", "error": (v or {}).get("error", "no voice: text only")}
            print(f"{lang:8} {'-':22} none      {row['error'][:90]}")
        rows[lang] = row
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    rec = ROOT / "docs" / "runs" / f"voice_{stamp}.json"
    rec.write_text(json.dumps({"when": stamp, "platform": sys.platform, "langs": rows}, ensure_ascii=False,
                              indent=1), encoding="utf-8")  # fmt: skip
    print(f"record: {rec.relative_to(ROOT)}; notes in {SAMPLES.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
