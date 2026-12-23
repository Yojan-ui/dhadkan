"""Spoken questions, the whole way, on THIS machine: a question is spoken by the language's voice (server/voice.py), sent
in as an owner's WhatsApp voice note, heard (server/stt.py) and answered (server/ask).

    python -m scripts.ask_voice_eval                  every language (.\\dev.ps1 ask-voice-eval)
    python -m scripts.ask_voice_eval hi ta bn         only these
    python -m scripts.ask_voice_eval --noise 5 hi     with a running machine 5 dB below the voice
    python -m scripts.ask_voice_eval --set 2          other questions (kb/ask/eval_spoken.yaml), also about Pump 2
    python -m scripts.ask_voice_eval --set 3          the last set (kb/ask/eval_spoken_last.yaml), not used to improve anything
    python -m scripts.ask_voice_eval --again X.json   only what the run X did not get right

Nothing is sent and nothing of the running app is touched: a demo factory in a temporary folder, no keys, a recorder in
place of WhatsApp. The questions of sets 1 and 2 are ones the chat answers correctly when typed, so a miss there is a miss
of the hearing.
SYNTHETIC: a computer voice in a quiet room (or with a recorded machine under it), not owners on a factory floor. The
record goes to data/tts/ask_voice_eval/<UTC>.json with every transcript.
"""

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from edge.config import ROOT

OUT = ROOT / "data" / "tts" / "ask_voice_eval"
PHONE = "+910000000001"  # no such number, and nothing is sent
KEEP = ("HF_TOKEN", "DHADKAN_STT_", "DHADKAN_VOICE", "DHADKAN_TTS_")  # the only .env lines this run may see
BASE = {  # the four base languages; the other 27 come from kb/ask/eval_langs_last.yaml
    "hi": {"why|status": ["लूम 4 को लेकर अलर्ट किस बात का है"], "cost_fix": ["लूम 4 की मरम्मत का अंदाज़न ख़र्च"],
           "run_until|do_now": ["लूम 4 को एक दिन और चलाऊँ या नहीं"], "grease_how_much": ["बेयरिंग में कितना ग्रीस डालें?"],
           "worst|alerts": ["पहले कौन सी मशीन ठीक करवाऊँ?"], "none": ["कल बारिश होगी क्या?"]},
    "mr": {"why|status": ["लूम 4 मध्ये नेमका काय दोष आहे"], "cost_fix": ["लूम 4 ठीक करायला मिस्त्री किती पैसे घेईल"],
           "run_until|time_left": ["लूम 4 सोमवारपर्यंत टिकेल का"], "warranty": ["लूम 4 चं वॉरंटी कार्ड अजून चालू आहे का"]},
    "en": {"why|status|trend": ["what did you notice in loom 4 today"], "run_until": ["could loom 4 keep going until Monday"],
           "part": ["name the part that loom 4 needs"], "cost_fix": ["tell me the price of repairing loom 4"]},
}  # fmt: skip


def asked(langs: list[str], which: int = 1, again: str | None = None) -> list[dict[str, Any]]:
    from server.ask.evaluate import DIR, yaml

    if again:
        was = json.loads(Path(again).read_text(encoding="utf-8"))["rows"]
        return [{k: r[k] for k in ("lang", "said", "want")} for r in was
                if r.get("grade", "right") != "right" and (not langs or r["lang"] in langs)]  # fmt: skip
    if which > 1:
        name = "eval_spoken.yaml" if which == 2 else "eval_spoken_last.yaml"
        sets = yaml.safe_load((DIR / name).read_text(encoding="utf-8"))
    else:
        sets = BASE | yaml.safe_load((DIR / "eval_langs_last.yaml").read_text(encoding="utf-8"))
    return [
        {"lang": lang, "said": q, "want": want.split("|")}
        for lang, topics in sets.items()
        if not langs or lang in langs
        for want, qs in topics.items()
        for q in qs
    ]


def aloud(text: str, lang: str) -> str:
    """The machine's number as the owner says it, a word of their language: a voice may read a bare "4" as anything."""
    from server import voice
    from server.ask import langs

    said = {
        n: w
        for w, n in reversed((langs.words_of(lang) or langs.Words(lang)).numbers.items())
        if not w.isascii()
    }
    words = voice.DIGITS.get(lang, "").split()
    said |= dict(enumerate(words))
    return re.sub(r"\d", lambda m: said.get(int(m.group(0)), m.group(0)), text)


def speak(rows: list[dict[str, Any]], d: Path) -> None:
    import soundfile as sf

    from scripts.voice_reply_eval import synth

    for i, r in enumerate(rows):
        got = synth(aloud(r["said"], r["lang"]), r["lang"])
        if got is None:
            print(f"{r['lang']}: no voice on this machine", flush=True)
            continue
        wav, sr, r["voice"] = got
        r["wav"] = f"{i:03d}_{r['lang']}.wav"
        sf.write(str(d / r["wav"]), wav, sr)
        print(f"spoken {i + 1}/{len(rows)} {r['lang']} {r['voice']} {len(wav) / sr:.1f} s", flush=True)


def noisy(path: Path, db: float) -> None:
    """A demo machine running under the voice, `db` decibels below it."""
    import librosa
    import soundfile as sf

    wav, sr = sf.read(str(path), dtype="float32")
    clip = min((ROOT / "data" / "demo_clips").rglob("*normal*.wav"))
    hum = np.resize(librosa.load(str(clip), sr=sr, mono=True)[0], len(wav))
    rms = [float(np.sqrt(np.mean(x**2))) + 1e-9 for x in (wav, hum)]
    out = wav + hum * (rms[0] / rms[1]) * 10 ** (-db / 20)
    sf.write(str(path), out / max(1.0, float(np.abs(out).max())), sr)


def voice_note(path: Path) -> bytes:
    """The recording as WhatsApp sends one: Opus, one channel, 16 kHz."""
    import librosa
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, librosa.load(str(path), sr=16_000, mono=True)[0], 16_000, format="OGG", subtype="OPUS")
    return out.getvalue()


class Recorder:
    """In place of WhatsApp: keeps what would have been sent."""

    name = "whatsapp_meta"

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send(self, to: str, text: str, media: list[Any], lang: str = "en", **kw: Any) -> dict[str, Any]:
        self.sent.append({"text": text, "media": [m.mime for m in media], "lang": lang})
        return {"provider": self.name, "ids": [f"eval.{len(self.sent)}"]}


def fresh(live: Any, lang: str = "hi") -> None:
    """The alert of Loom 4 is open again, in this language, and nothing was asked yet: every question stands on its own."""
    from server.ask.chat import Chat
    from server.voice_reply import VoiceReplies

    live.alerts.chat = Chat()
    VoiceReplies(live.alerts)  # makes its table
    db = live.alerts.notifier.db
    first = db.execute("SELECT MIN(id) FROM alerts WHERE kind='alert'").fetchone()[0]
    db.execute("DELETE FROM voice_pending")
    db.execute("DELETE FROM alerts WHERE id>?", (first,))
    db.execute("UPDATE alerts SET reply=NULL, last_reply=NULL, lang=? WHERE id=?", (lang, first))
    db.commit()


def about(live: Any, r: dict[str, Any]) -> str | None:
    """The one machine that the question names, or None."""
    from server.ask import engine, reader

    got, _ = engine.World(live, "viewer", "A").find(reader.read(r["said"], r["lang"]))
    return got[0] if len(got) == 1 else None


def grade(r: dict[str, Any], topic: str, machine: str | None, named: str | None) -> str:
    """right | not sure | wrong; the right question about another machine is wrong."""
    if topic in ("none", "which", "no_machine", "not_heard", "no_ears", "asked_again"):
        return "right" if topic in r["want"] else "not sure"
    return "right" if topic in r["want"] and (named is None or machine in (None, named)) else "wrong"


def hear(rows: list[dict[str, Any]], d: Path) -> None:
    from server import owner_alerts, stt
    from server.ask import evaluate
    from server.notify import env

    mine = env._dotenv()
    env._dotenv = lambda: {k: v for k, v in mine.items() if k.startswith(KEEP)}  # type: ignore[assignment]
    owner_alerts.ALERT_DIR = d / "alerts"
    os.environ["DHADKAN_PHONE_A"] = PHONE
    os.environ["DHADKAN_VOICE"] = "0"  # the answer's own voice is not what is measured
    live = evaluate.world(d)
    rec = Recorder()
    live.alerts = owner_alerts.OwnerAlerts(live, d / "node.db", providers=(rec, rec))
    real = stt.transcribe
    heard: list[dict[str, Any]] = []

    def listen(*a: Any, **k: Any) -> dict[str, Any]:
        heard.append(real(*a, **k))
        return heard[-1]

    stt.transcribe = listen
    for r in rows:
        if "wav" not in r:
            continue
        lang = r["lang"]
        live.alerts._language_of = lambda phone, owner, lang=lang: lang
        fresh(live, lang)
        heard.clear()
        n, t = len(rec.sent), time.time()
        got = live.alerts.on_voice(PHONE, voice_note(d / r["wav"]), "audio/ogg") or {}
        topic = got.get("asked") or got.get("voice_reply") or "noted as a sound"
        first = heard[0] if heard else {}
        r |= {"heard": first.get("raw", ""), "understood": first.get("text", ""), "heard_by": first.get("engine"),
              "again": [h["text"] for h in heard[1:]], "topic": topic, "machine": got.get("machine"),
              "seconds": round(time.time() - t, 1), "reply": rec.sent[-1]["text"] if len(rec.sent) > n else ""}  # fmt: skip
        r["grade"] = grade(r, topic, got.get("machine"), about(live, r))
        print(
            f"{lang} {r['grade']:8} {r['seconds']:5.1f} s said={r['said']!r} heard={r['heard']!r} "
            f"understood={r['understood']!r} -> {topic} {r['machine'] or ''}",
            flush=True,
        )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("langs", nargs="*")
    ap.add_argument("--noise", type=float, help="a machine this many dB below the voice")
    ap.add_argument("--set", type=int, choices=(1, 2, 3), default=1, help="which questions")
    ap.add_argument("--again", help="the record of an earlier run: only what it did not get right")
    ap.add_argument("--speak-into", help=argparse.SUPPRESS)
    a = ap.parse_args()
    rows = asked(a.langs, a.set, a.again)
    if (
        a.speak_into
    ):  # the voices run in a process of their own, so their memory is free again before the hearing
        d = Path(a.speak_into)
        speak(rows, d)
        (d / "rows.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        d = Path(t)
        subprocess.run(
            [sys.executable, "-m", "scripts.ask_voice_eval", "--speak-into", t, "--set", str(a.set),
             *(["--again", str(Path(a.again).resolve())] if a.again else []), *a.langs],
            cwd=ROOT,
            check=True,
        )  # fmt: skip
        rows = json.loads((d / "rows.json").read_text(encoding="utf-8"))
        if a.noise is not None:
            for r in rows:
                if "wav" in r:
                    noisy(d / r["wav"], a.noise)
        hear(rows, d)
    table: dict[str, dict[str, int]] = {}
    for r in rows:
        k = table.setdefault(r["lang"], {"right": 0, "not sure": 0, "wrong": 0, "no voice": 0})
        k[r.get("grade", "no voice")] += 1
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps({"set": a.again or a.set, "noise_db": a.noise, "summary": table, "rows": rows}, ensure_ascii=False, indent=1),
                    encoding="utf-8")  # fmt: skip
    for lang, k in table.items():
        print(lang, k)
    print({g: sum(k[g] for k in table.values()) for g in ("right", "not sure", "wrong", "no voice")}, path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
