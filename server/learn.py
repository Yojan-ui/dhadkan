"""Learning from outcomes (Agentic plan A4, small version): every verified repair becomes a label, and the next
diagnosis on a similar machine is ranked with those labels.

    label  = machine, its type, the fault the repair named, the part, the outcome of the check against baseline v1
             (fixed / partly / failed), where the evidence came from, and the sound change before the repair
    vote   = the labels on this machine first, then on the same machine type: a fixed repair counts for its fault,
             a partly fixed one half, a failed one against it (the fault named was probably not the cause)

Honesty rules:
- source "verified" only when the readings after the repair came from a real recorder (source live / field);
  everything recorded in Demo mode or on the simulated cluster is "demo" and is never counted as field evidence.
- The vote only re-orders the likely faults and says why. It never sets a rupee amount, a part number or an
  approval: those still come from faults.yaml, the tools and the owner.
"""

from typing import Any

import numpy as np

from server.maint.store import Store

WEIGHT = {"fixed": 1.0, "partly": 0.5, "failed": -1.0}  # assumption, stated in the trace
SAME_MACHINE, SAME_TYPE = (
    1.0,
    0.6,
)  # a label on this very machine counts more than one on its type (assumption)
FIELD_SOURCES = ("live", "field")


def source_of(reading_sources: list[str], replay: bool) -> str:
    """'verified' only for readings from a real recorder; Demo replays and the simulated cluster are 'demo'."""
    if replay or not reading_sources:
        return "demo"
    return "verified" if any(s in FIELD_SOURCES for s in reading_sources) else "demo"


def signature(before: np.ndarray, normal: np.ndarray) -> list[float] | None:
    """How the sound had moved before the repair: the median of the readings before it minus the learned normal's
    median, as one vector (unit length). None when there is nothing to compare."""
    if before.size == 0 or normal.size == 0:
        return None
    d = np.median(before, axis=0) - np.median(normal, axis=0)
    n = float(np.linalg.norm(d))
    return None if n == 0 or not np.isfinite(n) else [round(float(x), 4) for x in d / n]


def record(store: Store, *, machine: str, mtype: str, case_id: str, fault: str | None, part: str | None,
           outcome: str, source: str, sig: list[float] | None, repair_id: int | None) -> int:  # fmt: skip
    lid = store.add_label(machine=machine, mtype=mtype, case_id=case_id, fault=fault or "inspection", part=part,
                          outcome=outcome, source=source, signature=sig, repair_id=repair_id)  # fmt: skip
    store.log("agent", "label_learned", case_id, label=lid, fault=fault, outcome=outcome, source=source)
    return lid


def counts(store: Store, machine: str | None = None, mtype: str | None = None) -> dict[str, int]:
    """Labels learned from: verified (field evidence) and demo, kept apart."""
    rows = store.labels(machine=machine, mtype=mtype)
    return {
        "verified": sum(r["source"] == "verified" for r in rows),
        "demo": sum(r["source"] == "demo" for r in rows),
    }


def vote(
    store: Store, machine: str, mtype: str, likely: list[str], sig: list[float] | None = None
) -> dict[str, Any]:
    """Re-rank the likely faults with past labels (this machine, then its type). With a sound signature, a label
    whose signature points the other way counts less (cosine, floored at 0)."""
    rows = store.labels(mtype=mtype)
    score: dict[str, float] = {}
    matches = []
    for r in rows:
        w = WEIGHT.get(r["outcome"], 0.0) * (SAME_MACHINE if r["machine"] == machine else SAME_TYPE)
        if sig is not None and r["signature"]:
            w *= max(0.0, float(np.dot(np.asarray(sig), np.asarray(r["signature"]))))
        if w == 0:
            continue
        score[r["fault"]] = score.get(r["fault"], 0.0) + w
        matches.append({"fault": r["fault"], "outcome": r["outcome"], "source": r["source"],
                        "same_machine": r["machine"] == machine, "case": r["case_id"]})  # fmt: skip
    base = list(likely)
    extra = [f for f, s in score.items() if s > 0 and f not in base and f != "inspection"]
    ranked = sorted(base + extra, key=lambda f: (-score.get(f, 0.0), (base + extra).index(f)))
    n = counts(store, mtype=mtype)
    if matches:
        top = matches[:3]
        said = "; ".join(f"{m['fault']} {m['outcome']}" + (" (demo)" if m["source"] == "demo" else "")
                         for m in top)  # fmt: skip
        where = "this machine" if any(m["same_machine"] for m in matches) else "this kind of machine"
        summary = f"matches {len(matches)} past repair(s) on {where}: {said}"
    else:
        summary = "no past repair on this kind of machine to learn from yet"
    return {"ranking": ranked, "changed": ranked != base, "scores": {k: round(v, 2) for k, v in score.items()},
            "matches": matches[:5], "learned_from": n, "summary": summary,
            "rule": "fixed +1, partly +0.5, failed -1; this machine x1, same type x0.6 (assumptions); demo labels "
                    "are shown but are not field evidence"}  # fmt: skip
