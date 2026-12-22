"""Nothing leaves "Ask Dhadkan" without passing here.

review(): for every answer, however it was made
    figures    each number and part number in the reply is in the evidence shown with it, or in the question
    control    the reply does not claim to have stopped, started or switched a machine
    fault      a fault named in the reply is named in the evidence
    private    no phone number or e-mail address

keep(): for answers a language model wrote, sentence by sentence
    cited      it points at evidence that was really retrieved
    figures    its numbers are in the sentences it points at, not just somewhere in the notes
    support    most of its content words are in those sentences (concepts or word vectors)
A sentence that fails is dropped. When none is left, the answer is "I don't know".
"""

import re
from typing import Any

from server.planner import grounding, guardian

from . import search, words

PRIVATE = re.compile(r"(?<!\d)(?<!\d[,.])\+?\d[\d -]{8,}\d(?!\d|[,.]\d)|[\w.+-]+@[\w-]+\.[\w.]+")
DATE = re.compile(r"\b\d{1,2}-\d{1,2}-\d{4}\b|\b\d{4}-\d{2}-\d{2}\b")
SUPPORT = 0.7  # share of a model sentence's meaning that its evidence must carry


def review(reply: str, evidence: list[str], question: str = "") -> list[dict[str, str]]:
    """The rules this reply breaks; empty when it may be sent."""
    bad: list[dict[str, str]] = []
    g = grounding.check(reply, evidence, [question])
    bad += [{"rule": "ungrounded_figure", "detail": x} for x in g["unknown_numbers"] + g["unknown_parts"]]
    for rx in guardian.CONTROL_RE:
        if m := rx.search(reply):
            bad.append({"rule": "control_claim", "detail": m.group(0)[:80]})
            break
    extra = guardian.faults_named(reply) - guardian.faults_named(" ".join([*evidence, question]))
    bad += [{"rule": "unsupported_fault", "detail": f} for f in sorted(extra)]
    if PRIVATE.search(DATE.sub(" ", reply)):
        bad.append({"rule": "private", "detail": "contact details"})
    return bad


def support(sentence: str, evidence: str) -> float:
    """How much of a sentence's meaning its evidence carries, 0 to 1."""
    su, ev = words.parse(sentence).units, words.parse(evidence).units
    if not su:
        return 0.0
    w = [search.weight(u) for u in su]
    return sum(x * words.best(u, ev) for x, u in zip(w, su, strict=True)) / sum(w)


def keep(drafts: list[dict[str, Any]], lines: list[str], question: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:  # fmt: skip
    """(sentences that stand, why the others were dropped). drafts: [{text, evidence: [line numbers from 1]}]."""
    ok, dropped = [], []
    for d in drafts:
        text = str(d.get("text") or "").strip()
        cites = [i for i in d.get("evidence") or [] if isinstance(i, int) and 1 <= i <= len(lines)]
        if not text:
            continue
        if not cites:
            dropped.append({"rule": "no_source", "detail": text[:120]})
            continue
        ev = [lines[i - 1] for i in cites]
        if bad := review(text, ev, question):
            dropped.append({"rule": bad[0]["rule"], "detail": text[:120]})
        elif (s := support(text, " ".join(ev))) < SUPPORT:
            dropped.append({"rule": f"weak_support_{s:.2f}", "detail": text[:120]})
        else:
            ok.append({"text": text, "evidence": cites})
    return ok, dropped
