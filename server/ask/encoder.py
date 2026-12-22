"""The all-MiniLM-L6-v2 sentence transformer in plain numpy: a whole question becomes one vector.

    encode(["will it last the weekend", "how many days are left"])  -> two unit vectors of 384 numbers

Why not onnxruntime or PyTorch: the free server has about 100 MB of memory left. The weights are kept as 8-bit numbers
(tools/ask_encoder.py makes the 22 MB file) and one matrix at a time is widened while it is used, so the model costs
about 25 MB and one question takes some 10 to 20 ms on one core. Against the original it scores cosine 0.99 or more
(the tool prints it). The model reads English; other languages come in as the English words of their concepts
(search.gloss). Where Ollama runs, granite-embedding helps to find notes as well.
"""

import re
import threading
import unicodedata
from functools import cache
from typing import Any

import numpy as np

from server.config import ROOT

FILE = ROOT / "kb" / "ask" / "encoder.npz"
MAX_TOKENS = 48
HEADS, LAYERS = 12, 6
_one = (
    threading.Lock()
)  # one question at a time: reading one widens a matrix to some 5 MB, and memory is short


def available() -> bool:
    return FILE.exists()


@cache
def _load() -> tuple[dict[str, Any], dict[str, int]]:
    z = np.load(FILE, allow_pickle=False)
    w = {k: z[k] for k in z.files if k not in ("vocab", "source", "sha256")}
    return w, {str(t): i for i, t in enumerate(z["vocab"])}


def tokenize(text: str) -> list[int]:
    """BERT word pieces, lower case, no accents, with the start and end marks."""
    ix = _load()[1]
    text = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    out = [ix["[CLS]"]]
    for word in re.findall(r"\w+|[^\w\s]", text):
        i, ids = 0, []
        while i < len(word):
            j = next((j for j in range(len(word), i, -1) if ("##" if i else "") + word[i:j] in ix), None)
            if j is None:
                ids = [ix["[UNK]"]]
                break
            ids.append(ix[("##" if i else "") + word[i:j]])
            i = j
        out += ids
    return [*out[: MAX_TOKENS - 1], ix["[SEP]"]]


def _erf(x: np.ndarray) -> np.ndarray:
    """Abramowitz and Stegun 7.1.26: right to 1.5e-7."""
    t = 1 / (1 + 0.3275911 * np.abs(x))
    y = 1 - t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429)))) * np.exp(-x * x)  # fmt: skip
    return np.sign(x) * y


def _dense(w: dict[str, Any], name: str, x: np.ndarray) -> np.ndarray:
    return x @ (w[name + ".w"].astype(np.float32) * w[name + ".s"]) + w[name + ".b"]


def _norm(w: dict[str, Any], name: str, x: np.ndarray) -> np.ndarray:
    m = x.mean(axis=-1, keepdims=True)
    return (x - m) / np.sqrt(x.var(axis=-1, keepdims=True) + 1e-12) * w[name + ".g"] + w[name + ".b"]


def _forward(ids: np.ndarray, mask: np.ndarray) -> np.ndarray:
    w = _load()[0]
    n, t = ids.shape
    x = w["tok.w"][ids].astype(np.float32) * w["tok.s"][ids][..., None] + w["pos"][:t] + w["typ"]
    x = _norm(w, "emb.ln", x)
    hide = np.where(mask[:, None, None, :] > 0, 0.0, -1e9).astype(np.float32)
    split = lambda v: v.reshape(n, t, HEADS, -1).transpose(0, 2, 1, 3)  # noqa: E731
    for i in range(LAYERS):
        q, k, v = (split(_dense(w, f"{i}.{p}", x)) for p in "qkv")
        a = q @ k.transpose(0, 1, 3, 2) / np.sqrt(q.shape[-1]) + hide
        a = np.exp(a - a.max(axis=-1, keepdims=True))
        a /= a.sum(axis=-1, keepdims=True)
        x = _norm(w, f"{i}.ln1", x + _dense(w, f"{i}.o", (a @ v).transpose(0, 2, 1, 3).reshape(n, t, -1)))
        h = _dense(w, f"{i}.up", x)
        x = _norm(w, f"{i}.ln2", x + _dense(w, f"{i}.down", 0.5 * h * (1 + _erf(h / np.sqrt(2)))))
    m = mask[..., None]
    y = (x * m).sum(axis=1) / m.sum(axis=1)
    return y / np.linalg.norm(y, axis=1, keepdims=True)


def encode(texts: list[str], batch: int = 32) -> np.ndarray:
    """Unit vectors, one row per text."""
    rows = []
    for k in range(0, len(texts), batch):
        toks = [tokenize(t) for t in texts[k : k + batch]]
        t = max(map(len, toks))
        ids = np.array([x + [0] * (t - len(x)) for x in toks])
        mask = np.array([[1.0] * len(x) + [0.0] * (t - len(x)) for x in toks], dtype=np.float32)
        with _one:
            rows.append(_forward(ids, mask))
    return np.concatenate(rows) if rows else np.zeros((0, 384), dtype=np.float32)
