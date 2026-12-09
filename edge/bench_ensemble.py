"""The final DCASE 2020 system: members' scores, standardised per machine ID, averaged; members chosen on the
development test split only, then the evaluation split scored once.

    python -m edge.bench_ensemble --tag s0e20 [--seeds 0 1 2]   (after python -m edge.idclf)
        -> docs/runs/dcase_ensemble_<UTC>.json

Members (all fitted on NORMAL clips only):
  idclf:<variant>   edge/idclf.py scores (per seed; seeds are averaged after standardisation)
  loud              loudness change: |log mel energy - median| / MAD over the machine's own normal training
                    clips (the dashboard's `rms` detector, measured on the same log-mel the classifier sees)

Each member is z-standardised per machine ID with the mean and standard deviation of its scores on that ID's
held-out normal clips (Giri et al.), then the chosen members are averaged. Every subset of up to 3 members is
tried; the one with the best development mean pAUC (AUC breaks ties) is chosen, without looking at the
evaluation split. Its evaluation numbers are the headline; the record keeps every subset's numbers.
"""

import argparse
import itertools
from typing import Any

import numpy as np

from . import dcase_official, idclf

TYPES = dcase_official.TYPES


def loudness(x: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """log10 of the mean mel-band power of each clip."""
    out = np.empty(len(idx))
    for j, k in enumerate(idx):
        db = np.asarray(x[k], dtype=np.float32)
        out[j] = np.log10(np.mean(10 ** (db / 10)) + 1e-12)
    return out


def loud_member(mtype: str, units: np.ndarray, idx: np.ndarray, limit: int | None = None) -> np.ndarray:
    cl = idclf.clips(mtype, limit)
    x = idclf.cached_logmel(mtype, cl, "cpu")
    tr = np.array([i for i, c in enumerate(cl) if c.split == "train"])
    tr_units = np.array([cl[i].unit for i in tr])
    ref = loudness(x, tr)
    s = loudness(x, idx)
    out = np.empty(len(idx))
    for u in np.unique(units):
        r = ref[tr_units == u]
        med = np.median(r)
        mad = 1.4826 * np.median(np.abs(r - med)) + 1e-6
        k = units == u
        out[k] = np.abs(s[k] - med) / mad
    return out


def members_for(mtype: str, tag: str, seeds: list[int], limit: int | None) -> dict[str, Any]:
    files = [np.load(idclf.CACHE / f"scores_{mtype}_{tag}_s{s}.npz") for s in seeds]
    f0 = files[0]
    units, y, split, idx = f0["units"], f0["y"], f0["split"], f0["idx"]
    is_val = split == "val"
    mem: dict[str, np.ndarray] = {}
    for v in ("nll_mean", "nll_of_mean_p", "nll_p90", "id_nll_mean", "knn_embed", "maha_embed"):
        mem[f"idclf:{v}"] = np.mean([idclf.zstd(f[v], units, is_val) for f in files], axis=0)
    mem["loud"] = idclf.zstd(loud_member(mtype, units, idx, limit), units, is_val)
    return {"units": units, "y": y, "is_val": is_val, "members": mem}


def evaluate(blocks: dict[str, Any], combo: tuple[str, ...]) -> dict[str, Any]:
    per_unit: dict[str, Any] = {}
    for b in blocks.values():
        s = np.mean([b["members"][m] for m in combo], axis=0)
        te, va = ~b["is_val"], b["is_val"]
        ref = {u: s[va & (b["units"] == u)] for u in np.unique(b["units"])}
        per_unit.update(dcase_official.score_units(list(b["units"][te]), b["y"][te], s[te], ref))
    return {"per_unit": per_unit, "summary": dcase_official.summarise(per_unit)}


def dev_key(summ: dict[str, Any]) -> tuple[float, float]:
    dev = summ.get("dev", {})
    ts = [t for t in TYPES if t in dev]
    return float(np.mean([dev[t]["pauc"] for t in ts])), float(np.mean([dev[t]["auc"] for t in ts]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[0])
    ap.add_argument("--types", nargs="+", default=list(TYPES))
    ap.add_argument("--max-members", type=int, default=3)
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    blocks = {t: members_for(t, a.tag, a.seeds, a.limit) for t in a.types}
    names = sorted(next(iter(blocks.values()))["members"])
    results: dict[str, Any] = {}
    for r in range(1, a.max_members + 1):
        for combo in itertools.combinations(names, r):
            results["+".join(combo)] = evaluate(blocks, combo)
    chosen = max(results, key=lambda k: dev_key(results[k]["summary"]))
    # the same choice made per machine type (a type's members chosen on that type's dev IDs only)
    per_type_choice = {}
    per_type_units: dict[str, Any] = {}
    for t in a.types:
        best = max(results, key=lambda k, t=t: (results[k]["summary"].get("dev", {}).get(t, {}).get("pauc", -1),
                                               results[k]["summary"].get("dev", {}).get(t, {}).get("auc", -1)))  # fmt: skip
        per_type_choice[t] = best
        per_type_units.update({u: v for u, v in results[best]["per_unit"].items() if u.startswith(t + "/")})
    per_type_summary = dcase_official.summarise(per_type_units)
    rec = {
        "method": "per-ID standardised mean of members, chosen on the development test split",
        "args": vars(a),
        "chosen": chosen,
        "summary": results[chosen]["summary"],
        "versus": dcase_official.versus(results[chosen]["summary"]),
        "per_unit": results[chosen]["per_unit"],
        "per_type_choice": per_type_choice,
        "per_type_summary": per_type_summary,
        "per_type_versus": dcase_official.versus(per_type_summary),
        "all": {k: v["summary"] for k, v in results.items()},
    }
    p = dcase_official.write("dcase_ensemble" if not a.limit else "dcase_ensemble_smoke", rec)
    rows = {
        f"ensemble ({chosen})": results[chosen]["summary"],
        "ensemble, members per type": per_type_summary,
    }
    for m in names:
        rows[m] = results[m]["summary"]
    for g in dcase_official.GROUPS:
        print(f"\n{g}:\n" + dcase_official.table(rows, g))
    print(f"\nchosen on dev: {chosen}\nper type: {per_type_choice}\n-> {p}")


if __name__ == "__main__":
    main()
