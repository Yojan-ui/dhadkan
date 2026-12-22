"""Build kb/ask/word_vectors.npz: English word vectors taken from a sentence transformer, for "Ask Dhadkan".

    python -I tools/ask_vectors.py path/to/onnx [out.npz]      (needs: pip install onnxruntime)

path/to/onnx holds model.onnx and vocab.txt of sentence-transformers/all-MiniLM-L6-v2 (Apache-2.0), for example
from https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz.

The transformer is run once, here, on every whole word it knows; the result is made smaller (common direction removed,
PCA, 8 bits) and the app only looks words up. It lets "my blower is wobbling" match a note that says "shaking". It sees
one word at a time; whole questions are compared by server/ask/encoder.py.
"""

import hashlib
import re
import sys
from pathlib import Path

import numpy as np

DIM = 96
KB = Path(__file__).resolve().parent.parent / "kb"
SHOP = """wobble wobbles wobbling squeak squeaks squeaky squeaking squeal squealing rattle rattling grinding humming buzzing
clunk clunking judder juddering vibrates vibrating overheats overheating seized seizing jammed jamming choked clogged
clogging leaks leaking sparking tripping rewinding rewound greasing lubricating misaligned unbalanced imbalance shim
shims pulley pulleys sprocket impeller impellers gasket strainer foundation fitter electrician capacitor contactor
warranty refund invoice helpline deductible spares spare downtime shutdown bearings gearbox blower powerloom""".split()  # noqa: SIM905


def pieces(word: str, ix: dict[str, int]) -> list[int]:
    """WordPiece: the longest known piece first; [] when the word cannot be split."""
    out, i = [], 0
    while i < len(word):
        for j in range(len(word), i, -1):
            if (p := ("##" if i else "") + word[i:j]) in ix:
                out.append(ix[p])
                i = j
                break
        else:
            return []
    return out


def main(src: Path, out: Path) -> None:
    import onnxruntime as ort

    vocab = (src / "vocab.txt").read_text(encoding="utf-8").splitlines()
    cls, sep = vocab.index("[CLS]"), vocab.index("[SEP]")
    ix = {w: i for i, w in enumerate(vocab)}
    words = {w: [i] for w, i in ix.items() if w.isascii() and w.isalpha() and len(w) >= 2}
    ours = " ".join(p.read_text(encoding="utf-8") for p in sorted(KB.rglob("*.md")))
    for w in [*SHOP, *re.findall(r"[a-z]{4,}", ours.lower())]:  # shop words the vocabulary only has in pieces
        if w not in words and (ids := pieces(w, ix)):
            words[w] = ids
    sess = ort.InferenceSession(str(src / "model.onnx"), providers=["CPUExecutionProvider"])
    rows, names, order = [], list(words), list(words.values())
    for k in range(0, len(order), 256):
        batch = [[cls, *ids, sep] for ids in order[k : k + 256]]
        n = max(map(len, batch))
        ids = np.array([r + [0] * (n - len(r)) for r in batch], dtype=np.int64)
        mask = np.array([[1] * len(r) + [0] * (n - len(r)) for r in batch], dtype=np.int64)
        hid = sess.run(
            None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        )[0]
        rows.append((hid * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True))  # mean pooling
    x = np.concatenate(rows).astype(np.float32)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    x -= x.mean(axis=0)
    _, _, vt = np.linalg.svd(x, full_matrices=False)
    x = x @ vt[:DIM].T
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    q = np.round(x * 127).astype(np.int8)
    sha = hashlib.sha256((src / "model.onnx").read_bytes()).hexdigest()
    np.savez_compressed(out, words=np.array(names), vectors=q,
                        source=np.array("sentence-transformers/all-MiniLM-L6-v2 (Apache-2.0)"), sha256=np.array(sha))  # fmt: skip
    print(f"{len(names)} words, {DIM} numbers each -> {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    here = Path(__file__).resolve().parent.parent
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]) if len(sys.argv) > 2 else here / "kb" / "ask" / "word_vectors.npz",
    )
