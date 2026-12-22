"""Train the question classifier of "Ask Dhadkan" (server/ask/classify.py) and write kb/ask/classifier.npz.

    python -m tools.ask_classifier          about two minutes; run it after changes in kb/ask (dev.ps1 / make ask-build)

It learns from kb/ask/phrasings.yaml and the wordings of live_questions.yaml and cards.yaml. The evaluation questions
(kb/ask/eval_*.yaml) are never used here.
"""

import warnings

import numpy as np
import yaml
from sklearn.linear_model import LogisticRegression

from server.ask import classify, encoder, search, words

NAMES = ["loom 4", "it", "pump 1", "the machine", "blower 1", "my pump", "loom 2", "the loom", "the fan"]
NAMES_LOCAL = ["लूम 4", "पंप 1", "मशीन"]


def lines() -> list[tuple[str, str]]:
    """(topic or card, one way to ask it). A line with {m} is used twice, with two machines."""
    out, i = [], 0
    for tid, text in yaml.safe_load((search.DIR / "phrasings.yaml").read_text(encoding="utf-8")).items():
        for line in text.splitlines():
            if "{m}" not in line:
                out.append((tid, line))
                continue
            i, names = i + 1, NAMES if line.isascii() else NAMES_LOCAL
            out += [(tid, line.replace("{m}", n)) for n in (names[0], names[1 + i % (len(names) - 1)])]
    return out + [(k.id, search.wording(k)) for k in search.known()]


def main() -> None:
    warnings.filterwarnings("ignore")
    data = lines()
    asked = [words.parse(t) for _, t in data]
    texts = [search.gloss(q) or q.text for q in asked]
    vectors = np.concatenate([encoder.encode(texts[i : i + 64]) for i in range(0, len(texts), 64)])
    x = np.stack([classify.features(q, v) for q, v in zip(asked, vectors, strict=True)])
    m = LogisticRegression(C=20, max_iter=400).fit(x, [t for t, _ in data])
    scale = np.abs(m.coef_).max(axis=1) / 127
    heard = sorted({w for (t, _), q in zip(data, asked, strict=True) if t != "none" for w in classify.sounds(q) if "_" not in w})  # fmt: skip
    np.savez_compressed(classify.FILE, w=np.round(m.coef_ / scale[:, None]).astype(np.int8), scale=scale.astype(np.float32), b=m.intercept_.astype(np.float32),
                        ids=np.array(m.classes_), heard=np.array(heard), stamp=np.array(classify.stamp()))  # fmt: skip
    print(
        f"{len(data)} questions, {len(m.classes_)} classes -> {classify.FILE} ({classify.FILE.stat().st_size // 1024} KB)"
    )


if __name__ == "__main__":
    main()
