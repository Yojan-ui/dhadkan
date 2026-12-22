"""Build the sentence encoder of "Ask Dhadkan" and the vectors of everything it is compared with.

    python tools/ask_encoder.py model path/to/onnx     kb/ask/encoder.npz: all-MiniLM-L6-v2 with 8-bit weights
                                                       (needs: pip install onnx onnxruntime)
    python tools/ask_encoder.py questions              kb/ask/question_vectors.npz: every known question and note
                                                       sentence; run it after changing kb/ (a test says when)

path/to/onnx holds model.onnx and vocab.txt of sentence-transformers/all-MiniLM-L6-v2 (Apache-2.0), for example
from https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz.
"""

import hashlib
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kb" / "ask" / "encoder.npz"
CHECK = ["can I run it till Friday", "how much does a new bearing cost", "why is my blower shaking", "who is the prime minister", "is the machine under warranty"]  # fmt: skip


def squeeze(a: np.ndarray, axis: int) -> tuple[np.ndarray, np.ndarray]:
    """8-bit integers and one scale per column (or row)."""
    s = np.abs(a).max(axis=axis, keepdims=True) / 127
    return np.round(a / s).astype(np.int8), s.astype(np.float32)


def model(src: Path) -> None:
    import onnx
    import onnxruntime as ort
    from onnx import numpy_helper

    g = onnx.load(str(src / "model.onnx")).graph
    t = {i.name: numpy_helper.to_array(i) for i in g.initializer}
    mats = [
        n.input[1] for n in g.node if n.op_type == "MatMul" and n.input[1] in t
    ]  # in the order they are used
    if len(mats) != 36:
        sys.exit(f"expected 36 weight matrices, found {len(mats)}: not the model this script knows")
    out: dict[str, np.ndarray] = {}
    out["tok.w"], s = squeeze(t["embeddings.word_embeddings.weight"], 1)
    out["tok.s"] = s[:, 0]
    out["pos"], out["typ"] = t["embeddings.position_embeddings.weight"][:64], t["embeddings.token_type_embeddings.weight"][0]  # fmt: skip
    out["emb.ln.g"], out["emb.ln.b"] = t["embeddings.LayerNorm.weight"], t["embeddings.LayerNorm.bias"]
    for i in range(6):
        p = f"encoder.layer.{i}."
        names = {"q": "attention.self.query", "k": "attention.self.key", "v": "attention.self.value",
                 "o": "attention.output.dense", "up": "intermediate.dense", "down": "output.dense"}  # fmt: skip
        for (short, long), mat in zip(names.items(), mats[6 * i : 6 * i + 6], strict=True):
            out[f"{i}.{short}.w"], out[f"{i}.{short}.s"] = squeeze(t[mat], 0)
            out[f"{i}.{short}.b"] = t[p + long + ".bias"]
        for ln, long in (("ln1", "attention.output.LayerNorm"), ("ln2", "output.LayerNorm")):
            out[f"{i}.{ln}.g"], out[f"{i}.{ln}.b"] = t[p + long + ".weight"], t[p + long + ".bias"]
    vocab = (src / "vocab.txt").read_text(encoding="utf-8").splitlines()
    sha = hashlib.sha256((src / "model.onnx").read_bytes()).hexdigest()
    np.savez_compressed(OUT, vocab=np.array(vocab), sha256=np.array(sha),
                        source=np.array("sentence-transformers/all-MiniLM-L6-v2 (Apache-2.0)"), **out)  # fmt: skip
    from server.ask import encoder

    sess = ort.InferenceSession(str(src / "model.onnx"), providers=["CPUExecutionProvider"])
    worst = 1.0
    for text in CHECK:
        ids = np.array([encoder.tokenize(text)], dtype=np.int64)
        h = sess.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)})[0]  # fmt: skip
        v = h[0].mean(axis=0)
        worst = min(worst, float(encoder.encode([text])[0] @ v / np.linalg.norm(v)))
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f} MB); lowest cosine with the original on {len(CHECK)} questions: {worst:.4f}")  # fmt: skip


def questions() -> None:
    from server.ask import search

    print(search.build_vectors())


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) == 3 and sys.argv[1] == "model":
        model(Path(sys.argv[2]))
    elif sys.argv[1:] == ["questions"]:
        questions()
    else:
        sys.exit(__doc__)
