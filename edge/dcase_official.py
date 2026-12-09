"""DCASE 2020 Task 2 scored the way the challenge scores it, next to the published baseline and top systems.

    python -m edge.dcase_official before     -> docs/runs/dcase_before_<UTC>.json (re-scores edge/compare.py)

The official protocol (Koizumi et al. 2020, arXiv:2006.05822; dcase.community/challenge2020 task 2):
  * Train on NORMAL clips only. Development scoring: the development train split. Evaluation scoring: the
    development train split + the "additional training dataset" (normal clips of the evaluation IDs).
  * AUC and pAUC (max_fpr 0.1, sklearn's standardised partial AUC, as the baseline code computes it) are
    computed PER MACHINE ID and averaged over the IDs of a type. Pooling all IDs of a type into one AUC
    (what edge/classify.py's per-type rows do) mixes machines with different loudness: not comparable.
  * Development test IDs: 00 02 04 06. Evaluation IDs: 01 03 05 (we use the published ground truth).
  * The challenge also has ToyCar and ToyConveyor. We have not downloaded them, so every mean here is over
    fan / pump / slider / valve only, and every table says so.

Published numbers (checked 8 Dec 2026 against the sources in PUBLISHED[...]["source"]): the baseline's
development numbers are the mean of its per-ID table (Table 1 of the paper); evaluation numbers are from the
official results page.
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import scoring
from .config import RUNS

TYPES = ("fan", "pump", "slider", "valve")
DEV_IDS = ("00", "02", "04", "06")
EVAL_IDS = ("01", "03", "05")
GROUPS = {"dev": DEV_IDS, "eval": EVAL_IDS}
ALARM_Q = 0.95  # operating point: 95th percentile of the machine's own held-out normal scores

RESULTS_URL = "https://dcase.community/challenge2020/task-unsupervised-detection-of-anomalous-sounds-results"
PUBLISHED: dict[str, dict[str, Any]] = {
    "baseline": {
        "name": "DCASE 2020 official baseline (autoencoder)",
        "source": "https://arxiv.org/abs/2006.05822 (Table 1, dev) and " + RESULTS_URL + " (eval)",
        "dev": {
            "fan": (65.84, 52.45),
            "pump": (72.89, 59.99),
            "slider": (84.76, 66.53),
            "valve": (66.29, 50.98),
        },
        "eval": {
            "fan": (82.80, 65.80),
            "pump": (82.37, 64.11),
            "slider": (79.41, 58.87),
            "valve": (57.37, 50.79),
        },
    },
    "giri": {
        "name": "Rank 1: Giri_Amazon_task2_2 (machine-ID classifier ensemble)",
        "source": RESULTS_URL,
        "eval": {
            "fan": (94.54, 84.30),
            "pump": (93.65, 81.73),
            "slider": (97.63, 89.73),
            "valve": (96.13, 90.89),
        },
    },
    "primus": {
        "name": "Primus_CP-JKU_task2_2",
        "source": RESULTS_URL,
        "eval": {
            "fan": (96.84, 95.24),
            "pump": (97.76, 92.24),
            "slider": (97.29, 88.74),
            "valve": (90.15, 86.65),
        },
    },
}


def unit_id(unit: str) -> tuple[str, str]:
    """'pump/id_03' -> ('pump', '03')."""
    t, rest = unit.split("/")
    return t, rest.split("_")[-1]


def group_of(unit: str) -> str | None:
    _, i = unit_id(unit)
    return next((g for g, ids in GROUPS.items() if i in ids), None)


def per_unit(y: np.ndarray, score: np.ndarray, normal_ref: np.ndarray | None = None) -> dict[str, Any]:
    """AUC / pAUC of one machine ID, and recall / false alarms at its own alarm level when the held-out
    normal scores it is set from are given."""
    y = np.asarray(y).astype(int)
    s = np.asarray(score, dtype=float)
    out: dict[str, Any] = {
        "auc": round(scoring.auc(y, s), 4),
        "pauc": round(scoring.pauc(y, s), 4),
        "n_normal": int((y == 0).sum()),
        "n_anomalous": int((y == 1).sum()),
    }
    if normal_ref is not None and len(normal_ref):
        thr = float(np.quantile(np.asarray(normal_ref, dtype=float), ALARM_Q))
        alarm = s > thr
        out["recall"] = round(float(alarm[y == 1].mean()), 4)
        out["false_alarm_rate"] = round(float(alarm[y == 0].mean()), 4)
    return out


def summarise(units: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Per-type means over IDs, per group, and the mean over the 4 types (only where all 4 are present)."""
    out: dict[str, Any] = {}
    for g, ids in GROUPS.items():
        block: dict[str, Any] = {}
        for t in TYPES:
            rows = [units[f"{t}/id_{i}"] for i in ids if f"{t}/id_{i}" in units]
            if not rows:
                continue
            block[t] = {k: round(float(np.mean([r[k] for r in rows])), 4) for k in ("auc", "pauc")}
            for k in ("recall", "false_alarm_rate"):
                if all(k in r for r in rows):
                    block[t][k] = round(float(np.mean([r[k] for r in rows])), 4)
            block[t]["n_ids"] = len(rows)
        if len(block) == len(TYPES):
            block["mean_4_types"] = {
                k: round(float(np.mean([block[t][k] for t in TYPES])), 4) for k in ("auc", "pauc")
            }
        if block:
            out[g] = block
    return out


def score_units(
    units: list[str], y: np.ndarray, score: np.ndarray, normal_ref: dict[str, np.ndarray] | None = None
) -> dict[str, dict[str, Any]]:
    """Per-clip arrays (unit name, label, score) -> per-unit metrics."""
    units_a = np.asarray(units)
    res = {}
    for u in sorted(set(units)):
        k = units_a == u
        if 0 < y[k].sum() < k.sum():
            res[u] = per_unit(y[k], score[k], None if normal_ref is None else normal_ref.get(u))
    return res


def versus(summary: dict[str, Any], group: str = "eval") -> dict[str, Any]:
    """Points above (+) or below (-) the baseline and rank 1, per type, AUC and pAUC."""
    out: dict[str, Any] = {}
    s = summary.get(group, {})
    for ref in ("baseline", "giri"):
        pub = PUBLISHED[ref].get(group)
        if not pub:
            continue
        out[ref] = {
            t: {
                "auc": round(100 * s[t]["auc"] - pub[t][0], 2),
                "pauc": round(100 * s[t]["pauc"] - pub[t][1], 2),
            }
            for t in TYPES
            if t in s
        }
        out[ref]["types_at_or_above_auc"] = sum(1 for t in TYPES if t in s and out[ref][t]["auc"] >= 0)
    return out


def table(rows: dict[str, dict[str, Any]], group: str) -> str:
    """Markdown table: method rows (our summaries) + published rows, AUC / pAUC in %."""
    head = "| system | " + " | ".join(TYPES) + " | mean (4 types) |\n|---|" + "---|" * (len(TYPES) + 1)
    lines = [head]
    for name, summ in rows.items():
        s = summ.get(group, {})
        if not all(t in s for t in TYPES):
            continue
        cells = [f"{100 * s[t]['auc']:.1f} / {100 * s[t]['pauc']:.1f}" for t in TYPES]
        m = s["mean_4_types"]
        lines.append(
            f"| {name} | " + " | ".join(cells) + f" | {100 * m['auc']:.1f} / {100 * m['pauc']:.1f} |"
        )
    for ref in ("baseline", "giri", "primus"):
        pub = PUBLISHED[ref].get(group)
        if not pub:
            continue
        cells = [f"{pub[t][0]:.1f} / {pub[t][1]:.1f}" for t in TYPES]
        ma = np.mean([pub[t][0] for t in TYPES])
        mp = np.mean([pub[t][1] for t in TYPES])
        lines.append(f"| {PUBLISHED[ref]['name']} | " + " | ".join(cells) + f" | {ma:.1f} / {mp:.1f} |")
    return "\n".join(lines)


# ------------------------------------------------------------------- re-score what Dhadkan already had


def before(compare_record: Path) -> dict[str, Any]:
    """Per-ID means of every edge/compare.py candidate, from the per-unit numbers that record already holds
    (fitted on each machine's normal training clips only, so it follows the official rules)."""
    rec = json.loads(compare_record.read_text(encoding="utf-8"))
    pu = rec["per_unit"]
    methods: dict[str, Any] = {}
    for cand in rec["candidates"]:
        units = {
            u: {k: v[cand][k] for k in ("auc", "pauc", "recall", "false_alarm_rate")}
            for u, v in pu.items()
            if cand in v and group_of(u) and unit_id(u)[0] in TYPES
        }
        methods[cand] = {"per_unit": units, "summary": summarise(units)}
        methods[cand]["versus"] = versus(methods[cand]["summary"])
    return {"source_record": compare_record.name, "git_rev": rec.get("git_rev"), "methods": methods}


def write(name: str, rec: dict[str, Any]) -> Path:
    RUNS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    p = RUNS / f"{name}_{stamp}.json"
    rec = {"run_id": stamp, "protocol": __doc__.split("Published numbers")[0].strip(), **rec,
           "published": PUBLISHED}  # fmt: skip
    p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["before"])
    ap.add_argument("--record", type=Path, default=None, help="compare_*.json (default: newest)")
    a = ap.parse_args()
    src = a.record or sorted(RUNS.glob("compare_*.json"))[-1]
    rec = before(src)
    p = write("dcase_before", rec)
    rows = {m: v["summary"] for m, v in rec["methods"].items() if m in ("rms", "ae", "rms+ae", "all")}
    for g in GROUPS:
        print(f"\n{g} (AUC / pAUC, mean of per-ID):\n" + table(rows, g))
    print(f"\n-> {p}")


if __name__ == "__main__":
    main()
