"""Train the question classifier of "Ask Dhadkan" (server/ask/classify.py) and write kb/ask/classifier.npz.

    python -m tools.ask_classifier          about two minutes; run it after changes in kb/ask (dev.ps1 / make ask-build)

It learns from kb/ask/phrasings.yaml and the wordings of live_questions.yaml and cards.yaml. The evaluation questions
(kb/ask/eval_*.yaml) are never used here. The same questions, read as concepts only, train the second matrix: the one
for the 27 languages of kb/ask/langs.
"""

import warnings
from dataclasses import replace

import numpy as np
from sklearn.linear_model import LogisticRegression

from server.ask import classify, encoder, langs, search, words
from server.ask.words import Parsed

NAMES = ["loom 4", "it", "pump 1", "the machine", "blower 1", "my pump", "loom 2", "the loom", "the fan"]
NAMES_LOCAL = ["लूम 4", "पंप 1", "मशीन"]


def lines() -> list[tuple[str, str]]:
    """(topic or card, one way to ask it). A line with {m} is used twice, with two machines."""
    out, i = [], 0
    for tid, text in langs.read_yaml(search.DIR / "phrasings.yaml").items():
        for line in text.splitlines():
            if "{m}" not in line:
                out.append((tid, line))
                continue
            i, names = i + 1, NAMES if line.isascii() else NAMES_LOCAL
            out += [(tid, line.replace("{m}", n)) for n in (names[0], names[1 + i % (len(names) - 1)])]
    return out + [(k.id, search.wording(k)) for k in search.known()]


def train(data: list[tuple[str, Parsed]], c: float) -> dict[str, np.ndarray]:
    """One matrix in 8 bits, its bias and its classes."""
    texts = [search.gloss(q) or q.text for _, q in data]
    vectors = np.concatenate([encoder.encode(texts[i : i + 64]) for i in range(0, len(texts), 64)])
    x = np.stack([classify.features(q, v) for (_, q), v in zip(data, vectors, strict=True)])
    m = LogisticRegression(C=c, max_iter=400).fit(x, [t for t, _ in data])
    scale = np.abs(m.coef_).max(axis=1) / 127
    return {"w": np.round(m.coef_ / scale[:, None]).astype(np.int8), "scale": scale.astype(np.float32),
            "b": m.intercept_.astype(np.float32), "ids": np.array(m.classes_)}  # fmt: skip


def as_concepts(data: list[tuple[str, Parsed]]) -> list[tuple[str, Parsed]]:
    """The questions as reader.py sees one in Tamil or Santali: what was asked, without the words. A question of which
    nothing is left teaches nothing."""
    return [(t, replace(q, lang="any")) for t, q in data if q.concepts - {"machine"} or t == "none"]


def main() -> None:
    warnings.filterwarnings("ignore")
    data = [(t, words.parse(q)) for t, q in lines()]
    concepts = as_concepts(data)
    out = train(data, 20) | {k + "_concepts": v for k, v in train(concepts, 20).items()}
    heard = sorted({w for t, q in data if t != "none" for w in classify.sounds(q) if "_" not in w})
    np.savez_compressed(classify.FILE, **out, heard=np.array(heard), stamp=np.array(classify.stamp()))
    print(f"{len(data)} questions ({len(concepts)} of them as concepts too), {len(out['ids'])} classes -> {classify.FILE} ({classify.FILE.stat().st_size // 1024} KB)")  # fmt: skip


if __name__ == "__main__":
    main()
