"""English word vectors distilled from the all-MiniLM-L6-v2 sentence transformer (tools/ask_vectors.py).

They compare one word with another, which is cheap; encoder.py compares whole questions. 1.7 MB on disk, numpy only.
"""

from functools import cache

import numpy as np

from server.config import ROOT

FILE = ROOT / "kb" / "ask" / "word_vectors.npz"


@cache
def _load() -> tuple[dict[str, int], np.ndarray]:
    z = np.load(FILE, allow_pickle=False)
    return {str(w): i for i, w in enumerate(z["words"])}, z["vectors"]


def known(word: str) -> bool:
    return word in _load()[0]


@cache
def cosine(a: str, b: str) -> float:
    ix, v = _load()
    if a not in ix or b not in ix:
        return 0.0
    x, y = v[ix[a]].astype(np.float32), v[ix[b]].astype(np.float32)
    return float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
