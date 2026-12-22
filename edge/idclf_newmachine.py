"""How good is the machine-ID classifier on a machine it was NOT trained on? (local experiment)

    python -m edge.idclf_newmachine transfer   4a: embed each type with the models of the other three types
    python -m edge.idclf_newmachine lmo        4b: train on dev IDs 00/02/04/06 only, score eval IDs 01/03/05

Score: cosine distance to the nearest of N normal reference clips of the same machine (as edge/idclf.py). The 400
references are the ones the seed-0 benchmark run used; N = 25 / 50 are the mean of DRAWS random subsets of them.
Alarm levels: `val` = 95th pct of the 50 held-out normal clips (never references, never test clips); `self` = 95th
pct of the references' own leave-one-out distances (all a new machine with N clips would have).
rms = edge/detectors.MachineModel(["rms"]) fitted on the very same reference clips, same alarm rules.
"""

import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import compare, data, dcase_official, idclf, scoring
from .detectors import MachineModel

DRAWS = 20
SIZES = (25, 50, 400)
TYPES = idclf.TYPES
METRICS = ("auc", "pauc", "recall_val", "far_val", "recall_self", "far_self")


def load(path: Path, device: str) -> tuple[Any, dict[str, Any]]:
    import torch

    d = torch.load(path, map_location="cpu", weights_only=True)
    net = idclf.build_mobilenetv2(len(d["meta"]["ids"]) * len(d["meta"]["warps"]))
    net.load_state_dict(d["state"])
    return net.to(device).eval(), d["meta"]


def embed(
    net: Any, meta: dict[str, Any], x: np.ndarray, idx: np.ndarray, device: str, chunk: int = 32
) -> np.ndarray:
    """idclf.forward_clips' mean embeddings, with the patches cut on the GPU."""
    import torch

    out = []
    with torch.no_grad():
        for i in range(0, len(idx), chunk):
            s = torch.from_numpy(np.stack([x[k] for k in idx[i : i + chunk]]).astype(np.float32)).to(device)
            p = ((s - meta["mu"]) / meta["sd"]).unfold(2, idclf.PATCH, idclf.TEST_HOP)  # (b, mel, n, time)
            b, n = p.shape[0], p.shape[2]
            p = p.permute(0, 2, 3, 1).reshape(b * n, 1, idclf.PATCH, idclf.N_MELS)
            out.append(net.embed(p).reshape(b, n, -1).mean(1).cpu().numpy())
    return np.concatenate(out)


def parts(cl: list[data.Clip]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    sp = np.array([c.split for c in cl])
    te, va, tr = (np.flatnonzero(sp == s) for s in ("test", "val", "train"))
    units = np.array([c.unit for c in cl])
    rng = np.random.default_rng(0)  # same draw as edge/idclf.run_type, seed 0
    ref = np.concatenate([rng.choice(tr[units[tr] == u], min(400, int((units[tr] == u).sum())), replace=False)
                          for u in sorted(set(units))])  # fmt: skip
    return te, va, ref, units


def cached_embed(
    net_path: Path, tag: str, mtype: str, cl: list[data.Clip], x: np.ndarray, idx: np.ndarray, device: str
) -> np.ndarray:
    f = idclf.CACHE / f"emb_{mtype}_by_{tag}.npz"
    if f.exists():
        z = np.load(f)
        if np.array_equal(z["idx"], idx):
            return z["emb"]
    t0 = time.time()
    net, meta = load(net_path, device)
    e = embed(net, meta, x, idx, device)
    np.savez(f, idx=idx, emb=e)
    idclf.log(event="embedded", mtype=mtype, by=tag, clips=len(idx), seconds=round(time.time() - t0, 1))
    return e


def unit(a: np.ndarray) -> np.ndarray:
    return a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)


def row(y: np.ndarray, st: np.ndarray, sv: np.ndarray, sself: np.ndarray) -> dict[str, float]:
    out = {"auc": scoring.auc(y, st), "pauc": scoring.pauc(y, st)}
    for name, ref in (("val", sv), ("self", sself)):
        alarm = st > np.quantile(ref, 0.95)
        out[f"recall_{name}"], out[f"far_{name}"] = float(alarm[y == 1].mean()), float(alarm[y == 0].mean())
    return out


def score_machines(
    cl: list[data.Clip], idx: np.ndarray, emb: np.ndarray | None, rows: Any, want_units: list[str]
) -> dict[str, Any]:
    """{'knn': {N: {unit: metrics}}, 'rms': ...}; emb None = rms only."""
    te, va, ref, units = parts(cl)
    y_all = np.array([c.label for c in cl])
    pos = {k: i for i, k in enumerate(idx)}
    res = {
        m: {n: {} for n in SIZES}
        for m in (("knn",) if emb is not None else ()) + (("rms",) if rows is not None else ())
    }
    e = unit(emb) if emb is not None else None
    for u in want_units:
        t, v, r = te[units[te] == u], va[units[va] == u], ref[units[ref] == u]
        y = y_all[t]
        if e is not None:
            pt, pv, pr = ([pos[k] for k in a] for a in (t, v, r))
            dt, dv, dr = 1 - e[pt] @ e[pr].T, 1 - e[pv] @ e[pr].T, 1 - e[pr] @ e[pr].T
            np.fill_diagonal(dr, np.inf)
        rng = np.random.default_rng(7)
        perms = [rng.permutation(len(r)) for _ in range(DRAWS)]
        for n in SIZES:
            draws = [np.arange(len(r))] if n >= len(r) else [np.sort(p[:n]) for p in perms]
            got = {m: [] for m in res}
            for s in draws:
                if e is not None:
                    got["knn"].append(row(y, dt[:, s].min(1), dv[:, s].min(1), dr[np.ix_(s, s)].min(1)))
                if rows is not None:
                    m = MachineModel(["rms"]).fit(rows[np.sort(r[s])])
                    got["rms"].append(row(y, m.risk(rows[t]), m.risk(rows[v]), m.oof_risk))
            for m, g in got.items():
                res[m][n][u] = {k: float(np.mean([a[k] for a in g])) for k in METRICS}
                res[m][n][u]["auc_sd_over_draws"] = float(np.std([a["auc"] for a in g]))
                res[m][n][u] |= {
                    "n_ref": len(draws[0]),
                    "n_normal": int((y == 0).sum()),
                    "n_anomalous": int(y.sum()),
                }
    return res


def summary_rows(mtype: str, cl: list[data.Clip]) -> Any:
    """edge/summary rows (cached by edge/compare.py) in the order of cl."""
    c2 = data.clips_for(mtype) + data.unseen(mtype)
    real = compare.ProcessPoolExecutor
    compare.ProcessPoolExecutor = None  # a cache miss must fail, not silently recompute for an hour
    try:
        x = compare.rows_for(mtype, c2, 1)
    finally:
        compare.ProcessPoolExecutor = real
    at = {c.path: i for i, c in enumerate(c2)}
    return x[[at[c.path] for c in cl]]


def mean_ids(per_unit: dict[str, Any], ids: Any) -> dict[str, float]:
    g = [v for u, v in per_unit.items() if u.split("_")[-1] in ids]
    return {k: round(float(np.mean([a[k] for a in g])), 4) for k in METRICS}


def table(res_by_col: dict[Any, Any], ids: Any, keys: tuple[str, ...] = ("auc", "pauc")) -> None:
    """res_by_col: {(type, col): {N: {unit: metrics}}}"""
    for (t, col), r in res_by_col.items():
        cells = []
        for n in SIZES:
            m = mean_ids(r[n], ids)
            cells.append(f"N={n}: " + " / ".join(f"{100 * m[k]:.1f}" for k in keys))
        print(f"  {t:7s}{col:12s} " + "   ".join(cells))


def transfer(device: str) -> None:
    rec, all_dev_eval = {"record": "4a", "draws": DRAWS, "results": {}}, {}
    for t in TYPES:
        cl = idclf.clips(t)
        x = idclf.cached_logmel(t, cl, device)
        te, va, ref, units = parts(cl)
        idx = np.concatenate([te, va, ref])
        rows = summary_rows(t, cl)
        for donor in TYPES:
            emb = cached_embed(
                idclf.CACHE / f"model_{donor}_s0e20_s0.pt", f"{donor}_s0e20_s0", t, cl, x, idx, device
            )
            if donor == t:  # reproduces the benchmark record's scores?
                old = np.load(idclf.CACHE / f"scores_{t}_s0e20_s0.npz")
                k = len(te) + len(va)
                assert np.array_equal(old["idx"], idx[:k])
                new = idclf.knn_scores(emb[:k], units[idx[:k]], emb[k:], units[ref])
                idclf.log(event="check", mtype=t, max_abs_diff=float(np.abs(new - old["knn_embed"]).max()),
                          median_score=float(np.median(new)))  # fmt: skip
            r = score_machines(cl, idx, emb, rows if donor == t else None, sorted(set(units)))
            all_dev_eval[(t, donor + ("*" if donor == t else ""))] = r["knn"]
            if donor == t:
                all_dev_eval[(t, "rms")] = r["rms"]
    rec["results"] = {f"{t}|{c}": v for (t, c), v in all_dev_eval.items()}
    for g, ids in dcase_official.GROUPS.items():
        print(f"\n{g} IDs, AUC / pAUC (* = model of the same type, this machine WAS in its training)")
        table(all_dev_eval, ids)
    print("\nrecord", dcase_official.write("idclf_transfer", rec))


def lmo(device: str, types: list[str]) -> None:
    allr = {}
    for t in types:
        cl = idclf.clips(t)
        x = idclf.cached_logmel(t, cl, device)
        f = idclf.CACHE / f"model_{t}_lmo_s0.pt"
        if not f.exists():  # finished types are kept, so an interrupted run resumes
            import torch

            dev = np.array([i for i, c in enumerate(cl) if c.unit.split("_")[-1] in dcase_official.DEV_IDS])
            net, meta = idclf.train_type(t, [cl[i] for i in dev], np.asarray(x[dev]), epochs=20, seed=0, warp=True,
                                         device=device, batch=256, lr=1e-3)  # fmt: skip
            torch.save({"state": net.state_dict(), "meta": meta}, f)
        _, meta = load(f, "cpu")
        assert not any(u.split("_")[-1] in dcase_official.EVAL_IDS for u in meta["ids"])
        te, va, ref, units = parts(cl)
        idx = np.concatenate([te, va, ref])
        idx = idx[np.isin([units[i].split("_")[-1] for i in idx], dcase_official.EVAL_IDS)]
        emb = cached_embed(f, f"{t}_lmo_s0", t, cl, x, idx, device)
        r = score_machines(cl, idx, emb, summary_rows(t, cl), sorted(set(units[idx])))
        allr[(t, "knn-lmo")], allr[(t, "rms")] = r["knn"], r["rms"]
    rec = {"record": "4b", "draws": DRAWS, "results": {f"{t}|{c}": v for (t, c), v in allr.items()}}
    for keys in (("auc", "pauc"), ("recall_val", "far_val"), ("recall_self", "far_self")):
        print(f"\neval IDs, {' / '.join(keys)}")
        table(allr, dcase_official.EVAL_IDS, keys)
    print("\nrecord", dcase_official.write("idclf_lmo", rec))


if __name__ == "__main__":
    dev = idclf.device_name()
    transfer(dev) if sys.argv[1] == "transfer" else lmo(dev, sys.argv[2:] or list(TYPES))
