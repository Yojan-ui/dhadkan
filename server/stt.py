"""Speech-to-text for owners' WhatsApp voice notes, in their own language.

Engines, tried in this order for each language (the first that gives words wins):

1. AI4Bharat IndicConformer 600M (local, MIT, 22 Eighth Schedule languages; gated on Hugging Face, HF_TOKEN in
   .env). Trained on Indian speech, so it hears "haan, kal bulao" far better than Whisper small. Needs torch,
   torchaudio and onnxruntime (requirements-voice.txt). Off unless installed; DHADKAN_STT_INDIC=0 turns it off.
2. faster-whisper small (local, the engine voice notes always used, server/folk.transcribe). English, and the
   languages IndicConformer lacks (Khasi, Mizo) by language detection.
3. Sarvam Saaras (cloud, India), only when the owner's operator opts in: SARVAM_API_KEY and DHADKAN_STT_CLOUD=1.
   The audio then leaves the machine, so it is never the default. Used when the local engines give nothing, or
   when what they heard could not be understood (server/voice_reply asks for a second opinion).

Every result says which engine heard it, so a transcript is never passed off as better than it is.
Languages that have no Indian-trained model here are listed in docs/VOICE_REPLIES.md.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from . import folk
from .notify import env

# IndicConformer's language codes (its model card), and the owner languages that are spoken in one of them
INDIC = frozenset(
    [
        "as",
        "bn",
        "brx",
        "doi",
        "gu",
        "hi",
        "kn",
        "kok",
        "ks",
        "mai",
        "ml",
        "mni",
        "mr",
        "ne",
        "or",
        "pa",
        "sa",
        "sat",
        "sd",
        "ta",
        "te",
        "ur",
    ]
)
SPOKEN_AS = {"hi_latn": "hi", "bho": "hi", "raj": "hi", "hne": "hi", "bgc": "hi", "tcy": "kn"}
# Sarvam Saaras language codes (docs.sarvam.ai, speech-to-text)
SARVAM = {"hi": "hi-IN", "en": "en-IN", "bn": "bn-IN", "gu": "gu-IN", "kn": "kn-IN", "mr": "mr-IN", "pa": "pa-IN",
          "ta": "ta-IN", "te": "te-IN", "ml": "ml-IN", "or": "od-IN", "as": "as-IN", "ur": "ur-IN", "ne": "ne-IN",
          "kok": "kok-IN", "ks": "ks-IN", "sd": "sd-IN", "sa": "sa-IN", "sat": "sat-IN", "mni": "mni-IN",
          "brx": "brx-IN", "mai": "mai-IN", "doi": "doi-IN"}  # fmt: skip
INDIC_MODEL = "ai4bharat/indic-conformer-600m-multilingual"

_lock = threading.Lock()
_indic: dict[str, Any] = {}  # the loaded model, or {"error": ...} once loading failed


def spoken(lang: str | None) -> str | None:
    """The language the owner speaks (hi_latn owners speak Hindi; Tulu speakers' notes go to Kannada)."""
    return SPOKEN_AS.get(lang or "", lang) if lang else None


def cloud_ok() -> bool:
    return bool(env.get("SARVAM_API_KEY")) and env.get("DHADKAN_STT_CLOUD") == "1"


def engines(lang: str | None) -> list[str]:
    """The engines that will be tried for this owner language, in order."""
    s = spoken(lang)
    out = []
    if s in INDIC and env.get("DHADKAN_STT_INDIC") != "0":
        out.append("indic-conformer")
    if folk.whisper_on():
        out.append("whisper")
    if cloud_ok():
        out.append("sarvam")
    return out


def _load_indic() -> Any:
    with _lock:
        if "model" in _indic or "error" in _indic:
            return _indic.get("model")
        try:
            from transformers import AutoModel

            token = env.get("HF_TOKEN") or None
            _indic["model"] = AutoModel.from_pretrained(INDIC_MODEL, trust_remote_code=True, token=token)
        except (
            Exception
        ) as e:  # not installed, no access to the gated model, offline: the next engine hears it
            _indic["error"] = f"{type(e).__name__}: {str(e)[:160]}"
        return _indic.get("model")


def _indic_conformer(path: Path, lang: str) -> str:
    model = _load_indic()
    if model is None:
        raise RuntimeError(_indic.get("error", "IndicConformer unavailable"))
    import librosa
    import torch

    audio, _ = librosa.load(str(path), sr=16_000, mono=True)
    wav = torch.from_numpy(audio).unsqueeze(0)
    out = model(wav, lang, "rnnt")
    return str(out[0] if isinstance(out, list | tuple) else out).strip()


def _whisper(path: Path, lang: str | None) -> tuple[str, str]:
    return folk.transcribe(str(path), language=lang)


def _sarvam(path: Path, lang: str | None) -> tuple[str, str]:
    import httpx

    code = SARVAM.get(lang or "", "unknown")
    with path.open("rb") as f:
        r = httpx.post("https://api.sarvam.ai/speech-to-text", timeout=30,
                       headers={"api-subscription-key": env.get("SARVAM_API_KEY") or ""},
                       data={"model": env.get("SARVAM_STT_MODEL") or "saaras:v4", "language_code": code},
                       files={"file": (path.name, f)})  # fmt: skip
    r.raise_for_status()
    j = r.json()
    back = (j.get("language_code") or "").split("-")[0] or (lang or "")
    return str(j.get("transcript") or "").strip(), {"od": "or"}.get(back, back)


def babble(text: str) -> bool:
    """The same few letters again and again: what Whisper writes when it does not know the language it hears (seen with
    Malayalam). Nobody said that, so it counts as not heard."""
    return bool(re.search(r"(.{1,6}?)\1{7,}", re.sub(r"\s+", " ", text)))


def transcribe(path: str | Path, lang: str | None = None, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    """-> {text, heard (language code), engine, tried: [{engine, error?}]}. Empty text when nothing heard it.

    `lang` is the owner's language (from the alert or the factory); `skip` leaves engines out (a second opinion).
    """
    path, s = Path(path), spoken(lang)
    tried: list[dict[str, Any]] = []
    for eng in engines(lang):
        if eng in skip:
            continue
        try:
            if eng == "indic-conformer":
                text, heard = _indic_conformer(path, s), s or ""  # type: ignore[arg-type]
            elif eng == "whisper":
                text, heard = _whisper(path, lang)
            else:
                text, heard = _sarvam(path, s)
        except Exception as e:
            tried.append({"engine": eng, "error": f"{type(e).__name__}: {str(e)[:120]}"})
            continue
        tried.append({"engine": eng, "chars": len(text)})
        if babble(text):
            tried[-1]["error"] = "babble"
        elif text.strip():
            from .ask.heard import mend

            raw, said_in = text.strip(), lang or heard or "hi"
            return {"text": mend(raw, said_in), "raw": raw, "lang": said_in, "heard": heard or (s or ""), "engine": eng,
                    "tried": tried}  # fmt: skip  # "लूंग चार" is Loom 4
    return {"text": "", "heard": s or "", "engine": None, "tried": tried}


def second_opinion(path: str | Path, lang: str | None) -> dict[str, Any] | None:
    """When the first hearing could not be understood: the cloud engine if the operator opted in, else the note heard
    again as Hindi (owners and judges often answer a Kannada or Bengali alert in Hindi), or as English for a
    Hindi owner. None when there is nothing else to try."""
    if cloud_ok():
        return transcribe(path, lang, skip=("indic-conformer", "whisper"))
    other = "en" if spoken(lang) == "hi" else "hi"
    return transcribe(path, other)


def can_hear(lang: str | None) -> bool:
    """Is any speech-to-text for this language on this machine (or opted in)? Loads nothing."""
    st = status()
    ready = {
        "indic-conformer": st["indic_conformer"]["installed"] and not st["indic_conformer"]["load_error"],
        "whisper": st["whisper"]["installed"] and st["whisper"]["enabled"],
        "sarvam": st["sarvam"]["enabled"],
    }
    return any(ready[e] for e in engines(lang))


def status() -> dict[str, Any]:
    """For /api/voice/status and the docs: which engines this machine can use."""
    import importlib.util

    have = {m: importlib.util.find_spec(m) is not None for m in ("faster_whisper", "transformers", "torch",
                                                                   "onnxruntime")}  # fmt: skip
    return {
        "indic_conformer": {
            "installed": have["transformers"] and have["torch"] and have["onnxruntime"],
            "enabled": env.get("DHADKAN_STT_INDIC") != "0",
            "hf_token": bool(env.get("HF_TOKEN")),
            "load_error": _indic.get("error"),
        },
        "whisper": {"installed": have["faster_whisper"], "enabled": folk.whisper_on()},
        "sarvam": {"enabled": cloud_ok(), "key": bool(env.get("SARVAM_API_KEY"))},
    }
