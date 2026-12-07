"""A pretrained general-audio network as a feature extractor: YAMNet (Google, trained on AudioSet, Apache 2.0).

    python -m edge.pretrained fetch     -> edge/models/pretrained/ (git-ignored; ~15 MB)

YAMNet maps 16 kHz audio to one 1,024-number embedding per 0.48 s; a clip is the mean and the standard
deviation of those (2,048 numbers). It has never heard these machines: it knows sounds in general, so
it is a "different eye" next to the models trained here. Two sources, tried in order:
  1. the TensorFlow 2 SavedModel from Kaggle Models (google/yamnet/tensorFlow2/yamnet/1): embeddings.
  2. MediaPipe's yamnet.tflite: only the 521 AudioSet class scores, used the same way when 1 is unreachable.
Which one was used is written into every record that uses it.
"""

import io
import sys
import tarfile
import urllib.request
from functools import cache
from typing import Any

import numpy as np

from .config import MODELS

DIR = MODELS / "pretrained"
SOURCES = (
    ("yamnet_savedmodel", "https://www.kaggle.com/api/v1/models/google/yamnet/tensorFlow2/yamnet/1/download"),
    (
        "yamnet_tflite",
        "https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite",
    ),
)
UA = {"User-Agent": "dhadkan-model-fetch"}


def fetch() -> str | None:
    DIR.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES:
        dest = DIR / name
        if dest.exists():
            return name
        try:
            data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read()
        except Exception as e:  # unreachable: try the next source
            print(f"{name}: {e!r}")
            continue
        if name == "yamnet_savedmodel":
            dest.mkdir()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                tf.extractall(dest, filter="data")
        else:
            dest.write_bytes(data)
        print(f"{name}: saved to {dest}")
        return name
    return None


def available() -> str | None:
    for name, _ in SOURCES:
        if (DIR / name).exists():
            return name
    return None


@cache
def _model() -> tuple[str, Any]:
    name = available()
    if name is None:
        raise FileNotFoundError("no pretrained model: python -m edge.pretrained fetch")
    if name == "yamnet_savedmodel":
        import tensorflow as tf

        return name, tf.saved_model.load(str(DIR / name))
    from ai_edge_litert.interpreter import Interpreter

    it = Interpreter(model_path=str(DIR / name))
    return name, it


def frames(audio: np.ndarray) -> np.ndarray:
    """Frame-level outputs for one 16 kHz clip: (n, 1024) embeddings or (n, 521) class scores."""
    name, m = _model()
    a = np.asarray(audio, dtype=np.float32)
    if name == "yamnet_savedmodel":
        _scores, emb, _spec = m(a)
        return np.asarray(emb)
    inp, out = m.get_input_details()[0], m.get_output_details()[0]
    n = int(inp["shape"][-1])  # the MediaPipe model takes fixed 0.975 s windows
    rows = []
    for s in range(0, max(1, len(a) - n + 1), n // 2):
        w = a[s : s + n]
        if len(w) < n:
            break
        m.set_tensor(inp["index"], w.reshape(inp["shape"]).astype(np.float32))
        m.invoke()
        rows.append(np.asarray(m.get_tensor(out["index"])).ravel())
    return np.stack(rows)


def clip_embedding(audio: np.ndarray) -> np.ndarray:
    f = frames(audio)
    return np.concatenate([f.mean(axis=0), f.std(axis=0)]).astype(np.float32)


def main() -> None:
    if sys.argv[1:2] == ["fetch"]:
        got = fetch()
        print(f"pretrained model: {got or 'none reachable'}")
        sys.exit(0 if got else 1)
    print(available() or "none")


if __name__ == "__main__":
    main()
