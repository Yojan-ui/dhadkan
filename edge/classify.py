"""Healthy or faulty, from a machine's sound: supervised classifiers next to the unsupervised detectors, and
a calibrated ensemble of them, tested on machines none of them ever heard.

    python -m edge.classify          -> docs/runs/classify_<UTC>.json + edge/models/health/

Why supervised models at all: the unsupervised detectors only know "unlike this machine's normal". DCASE
2020 publishes recordings of real faults (damaged impellers, leaks, unbalance, loose belts, contaminated
rails, ...; the fault kinds are not labelled per clip, only normal / anomalous) for 16 development
machines. A classifier trained on those can learn what faulty sound looks like in general, IF it is
measured on other machines. Every feature is first put on each machine's OWN normal scale (robust z
against that machine's normal training clips), which is what makes that transfer possible: on a new
machine Dhadkan learns its normal first anyway (data/README, server/phone.py).

Models (inputs are per-machine normalised):
  gbm        gradient-boosted trees (sklearn HistGradientBoosting) on the 235-number reading summary
             (edge/summary.py) + the autoencoder score
  cnn        a small convolutional network on 1 s log-mel windows (clip = mean of its windows)
  yamnet     a pretrained general-audio network (edge/pretrained.py) as a feature extractor + logistic
             regression (skipped, and said so, when it is not on disk)
  detector   the unsupervised per-machine detector the dashboard uses (edge/compare.py's choice)
  ensemble   logistic regression on the members' out-of-fold outputs (stacking): its output is a
             calibrated probability of "faulty"
  runtime    the same stacking on gbm + detector only: what the dashboard and agent run on every reading
             (it needs only the reading summary Dhadkan already keeps), measured the same way

Protocol (nothing about the test machines is used to fit or choose anything):
  * TRAIN: the labelled test clips of the 16 DCASE development machines (IDs 00-06 of fan, pump, slider,
    valve). Out-of-fold predictions come from 4 folds grouped by machine, so a machine is never in the
    fold that predicts it; the stacker learns from those.
  * TEST: the official evaluation test clips of the 12 UNSEEN machines (IDs 01, 03, 05), with the official
    ground truth. Each unseen machine contributes only its own NORMAL training clips (for its normal scale).
  * Operating points: probability >= 0.5 (the ensemble is calibrated on the development clips, which are
    mostly faulty, so this point raises many alarms), and "@fa5": the probability only 5% of the development
    machines' normal clips reach, for a shed where faults are rare. The runtime model alarms at @fa5.
    The detector alarms at risk >= 1.
  * Measures: AUC, pAUC (DCASE), precision, recall, false-alarm rate, F1, confusion matrix, Brier score and
    expected calibration error (10 bins), per machine type and overall.
"""

import argparse
import functools
import itertools
import json
import os
import time
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, confusion_matrix
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import data, features, scoring
from .config import MODELS, ROOT, RUNS
from .detectors import MachineModel, chosen

DCASE = ("fan", "pump", "slider", "valve")
OUT = MODELS / "health"
CACHE = ROOT / "data" / "cache"
Z_CLIP = 20.0
CNN_EPOCHS = 12
N_FOLDS = 4
EPS = 1e-4
RUNTIME_MEMBERS = ("gbm", "detector")
FA_TARGET = 0.05


# ------------------------------------------------------------------------------------- per-machine scale


def robust_scale(normal_rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    med = np.nanmedian(normal_rows, axis=0)
    mad = 1.4826 * np.nanmedian(np.abs(normal_rows - med), axis=0)
    return med, np.maximum(mad, 1e-3)


def zrows(x: np.ndarray, normal: np.ndarray) -> np.ndarray:
    med, mad = robust_scale(normal)
    return np.clip((x - med) / mad, -Z_CLIP, Z_CLIP)


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


# --------------------------------------------------------------------------------------------- the data


class Set:
    """Everything one machine type contributes: per-clip rows, labels, units, groups."""

    def __init__(self, mtype: str, workers: int) -> None:
        from . import compare  # imports the training stack (TensorFlow): only when evaluating

        self.mtype = mtype
        self.clips = data.clips_for(mtype) + data.unseen(mtype)
        self.x = compare.rows_for(mtype, self.clips, workers)  # the same cache edge/compare.py fills
        self.units = sorted({c.unit for c in self.clips})

    def idx(self, unit: str, splits: tuple[str, ...]) -> list[int]:
        return [i for i, c in enumerate(self.clips) if c.unit == unit and c.split in splits]


def tabular(sets: list[Set]) -> dict[str, Any]:
    """Labelled test clips of every machine, features on that machine's own normal scale."""
    X, y, unit, mtype, unseen, risk, paths = [], [], [], [], [], [], []
    pick = chosen()
    for s in sets:
        for u in s.units:
            normal, test = s.idx(u, ("train", "val")), s.idx(u, ("test",))
            if not test or len(normal) < 10:
                continue
            X.append(zrows(s.x[test], s.x[normal]))
            y += [s.clips[i].label for i in test]
            unit += [u] * len(test)
            mtype += [s.mtype] * len(test)
            unseen += [data.is_unseen(u)] * len(test)
            paths += [s.clips[i].path for i in test]
            m = MachineModel(pick["names"], pick["fusion"]).fit(s.x[normal], ae_rows=s.x[s.idx(u, ("val",))])
            risk.append(m.risk(s.x[test]))
    return {"X": np.vstack(X), "y": np.array(y), "unit": np.array(unit), "mtype": np.array(mtype),
            "unseen": np.array(unseen), "risk": np.concatenate(risk), "paths": paths, "detector": pick}  # fmt: skip


def mel_windows(sets: list[Set], tab: dict[str, Any], max_normal: int = 100) -> np.ndarray:
    """Per labelled clip, its log-mel windows on its machine's own normal scale (per-band mean / std of up
    to `max_normal` normal training clips). Cached: (clips, windows, mels, frames) float16."""
    import hashlib

    key = hashlib.sha256("\n".join(str(p) for p in tab["paths"]).encode()).hexdigest()[:16]
    f = CACHE / f"melwins_{key}.npy"
    if f.exists():
        return np.load(f)
    stats = {}
    for s in sets:
        for u in s.units:
            normal = s.idx(u, ("train", "val"))[:max_normal]
            if len(normal) < 10:
                continue
            w = np.concatenate([features.windows(features.load(s.clips[i].path)) for i in normal])
            stats[u] = (w.mean(axis=(0, 2))[:, None], w.std(axis=(0, 2))[:, None] + 1e-3)
    out = []
    for p, u in zip(tab["paths"], tab["unit"], strict=True):
        mu, sd = stats[u]
        out.append(((features.windows(features.load(p)) - mu) / sd).astype(np.float16))
    n = min(len(w) for w in out)
    arr = np.stack([w[:n] for w in out])
    CACHE.mkdir(parents=True, exist_ok=True)
    np.save(f, arr)
    return arr


def yamnet_rows(
    tab: dict[str, Any], sets: list[Set], max_normal: int = 50
) -> tuple[np.ndarray | None, str | None]:
    """YAMNet clip embeddings on each machine's own normal scale, or (None, None) when it is not on disk."""
    from . import pretrained

    name = pretrained.available()
    if name is None:
        return None, None
    import hashlib

    key = hashlib.sha256((name + "\n".join(str(p) for p in tab["paths"])).encode()).hexdigest()[:16]
    f = CACHE / f"yamnet_{key}.npy"
    if f.exists():
        return np.load(f), name
    normal_emb = {}
    for s in sets:
        for u in s.units:
            normal = s.idx(u, ("train", "val"))[:max_normal]
            if len(normal) >= 10:
                normal_emb[u] = np.stack(
                    [pretrained.clip_embedding(features.load(s.clips[i].path)) for i in normal]
                )
    emb = np.stack([pretrained.clip_embedding(features.load(p)) for p in tab["paths"]])
    out = np.vstack([zrows(emb[tab["unit"] == u], normal_emb[u]) for u in dict.fromkeys(tab["unit"])])
    # rows came out grouped by unit in first-seen order, which is the order tabular() wrote them in
    np.save(f, out)
    return out, name


# ------------------------------------------------------------------------------------------- the models


def gbm() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=400, learning_rate=0.05, max_leaf_nodes=31, l2_regularization=1.0,
        class_weight="balanced", random_state=0,
    )  # fmt: skip


def linear() -> Any:
    return make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=2000, class_weight="balanced"))


def cnn_fit_predict(
    w_train: np.ndarray, y_train: np.ndarray, w_test: np.ndarray, seed: int = 0
) -> tuple[np.ndarray, Any]:
    import tensorflow as tf

    tf.keras.utils.set_random_seed(seed)
    n, k = w_train.shape[:2]
    xs = w_train.reshape(n * k, *w_train.shape[2:], 1).astype(np.float32)
    ys = np.repeat(y_train, k).astype(np.float32)
    L = tf.keras.layers
    net = tf.keras.Sequential([
        L.Input(xs.shape[1:]),
        L.Conv2D(16, 3, padding="same"), L.BatchNormalization(), L.ReLU(), L.MaxPooling2D(2),
        L.Conv2D(32, 3, padding="same"), L.BatchNormalization(), L.ReLU(), L.MaxPooling2D(2),
        L.Conv2D(64, 3, padding="same"), L.BatchNormalization(), L.ReLU(),
        L.GlobalAveragePooling2D(), L.Dropout(0.3), L.Dense(1, activation="sigmoid"),
    ])  # fmt: skip
    net.compile(optimizer=tf.keras.optimizers.Adam(1e-3), loss="binary_crossentropy")
    pos = ys.mean()
    net.fit(xs, ys, epochs=CNN_EPOCHS, batch_size=256, verbose=0,
            class_weight={0: 0.5 / (1 - pos), 1: 0.5 / pos})  # fmt: skip
    m = len(w_test)
    p = net.predict(
        w_test.reshape(m * k, *w_test.shape[2:], 1).astype(np.float32), verbose=0, batch_size=1024
    )
    return p.reshape(m, k).mean(axis=1), net


def members_oof(
    tab: dict[str, Any], wins: np.ndarray | None, emb: np.ndarray | None
) -> dict[str, dict[str, np.ndarray]]:
    """Out-of-fold probabilities on the development machines and test probabilities on the unseen ones,
    per member. Folds are grouped by machine."""
    dev, new = ~tab["unseen"], tab["unseen"]
    y, groups = tab["y"], tab["unit"]
    folds = list(GroupKFold(N_FOLDS).split(np.zeros(dev.sum()), y[dev], groups[dev]))
    dev_idx, new_idx = np.flatnonzero(dev), np.flatnonzero(new)
    oh = np.stack([tab["mtype"] == t for t in DCASE], axis=1).astype(float)
    feats = {"gbm": np.hstack([tab["X"], oh])}
    if emb is not None:
        feats["yamnet"] = np.hstack([emb, oh])
    out: dict[str, dict[str, np.ndarray]] = {}
    for name, F in feats.items():
        make = gbm if name == "gbm" else linear
        oof = np.zeros(len(dev_idx))
        for tr, te in folds:
            oof[te] = make().fit(F[dev_idx[tr]], y[dev_idx[tr]]).predict_proba(F[dev_idx[te]])[:, 1]
        final = make().fit(F[dev_idx], y[dev_idx])
        out[name] = {"oof": oof, "test": final.predict_proba(F[new_idx])[:, 1], "model": final}
    if wins is not None:
        oof = np.zeros(len(dev_idx))
        for tr, te in folds:
            oof[te], _ = cnn_fit_predict(wins[dev_idx[tr]], y[dev_idx[tr]], wins[dev_idx[te]])
        test, net = cnn_fit_predict(wins[dev_idx], y[dev_idx], wins[new_idx])
        out["cnn"] = {"oof": oof, "test": test, "model": net}
    # the unsupervised detector as a member: its risk, squashed to (0, 1) around the alarm level
    p = detector_p(tab["risk"])
    out["detector"] = {"oof": p[dev_idx], "test": p[new_idx], "model": None}
    return out


def stack(
    members: dict[str, dict[str, np.ndarray]], y_dev: np.ndarray, only: tuple[str, ...] | None = None
) -> dict[str, Any]:
    names = sorted(n for n in members if only is None or n in only)
    Z_dev = np.column_stack([logit(members[n]["oof"]) for n in names])
    Z_new = np.column_stack([logit(members[n]["test"]) for n in names])
    lr = LogisticRegression(C=1.0, max_iter=2000).fit(Z_dev, y_dev)
    # a second operating point for a shed where faults are rare: the level only 5% of the development
    # machines' NORMAL clips reach (out-of-fold member outputs; the stacker itself saw them, a mild optimism)
    p_dev = lr.predict_proba(Z_dev)[:, 1]
    thr5 = float(np.quantile(p_dev[y_dev == 0], 1 - FA_TARGET))
    return {"names": names, "model": lr, "test": lr.predict_proba(Z_new)[:, 1], "thr_fa5": round(thr5, 4),
            "weights": dict(zip(names, lr.coef_[0].round(4).tolist(), strict=True)),
            "intercept": round(float(lr.intercept_[0]), 4)}  # fmt: skip


# ------------------------------------------------------------------------------------------ measurement


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    total = 0.0
    for a, b in itertools.pairwise(edges):
        m = (p >= a) & ((p < b) if b < 1 else (p <= b))
        if m.any():
            total += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(total)


def measure(
    y: np.ndarray, score: np.ndarray, alarm: np.ndarray, prob: np.ndarray | None = None
) -> dict[str, Any]:
    tn, fp, fn, tp = confusion_matrix(y, alarm.astype(int), labels=[0, 1]).ravel()
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    out = {"n_normal": int((y == 0).sum()), "n_faulty": int(y.sum()),
           "auc": round(scoring.auc(y, score), 4), "pauc": round(scoring.pauc(y, score), 4),
           "precision": round(prec, 4), "recall": round(rec, 4),
           "false_alarm_rate": round(fp / max(tn + fp, 1), 4),
           "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0,
           "confusion": {"normal_as_normal": int(tn), "normal_as_faulty": int(fp),
                         "faulty_as_normal": int(fn), "faulty_as_faulty": int(tp)}}  # fmt: skip
    if prob is not None:
        out["brier"] = round(float(brier_score_loss(y, prob)), 4)
        out["ece"] = round(ece(y, prob), 4)
    return out


def report(
    tab: dict[str, Any], members: dict[str, Any], ens: dict[str, Any], runtime: dict[str, Any] | None = None
) -> dict[str, Any]:
    new = tab["unseen"]
    y, mt, units = tab["y"][new], tab["mtype"][new], tab["unit"][new]
    risk = tab["risk"][new]
    scores: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray | None]] = {
        "detector": (risk, risk >= 1.0, None),
        "ensemble": (ens["test"], ens["test"] >= 0.5, ens["test"]),
    }
    scores["ensemble@fa5"] = (ens["test"], ens["test"] >= ens["thr_fa5"], None)
    if runtime is not None:
        scores["runtime"] = (runtime["test"], runtime["test"] >= 0.5, runtime["test"])
        scores["runtime@fa5"] = (runtime["test"], runtime["test"] >= runtime["thr_fa5"], None)
    for n, m in members.items():
        if n != "detector":
            scores[n] = (m["test"], m["test"] >= 0.5, m["test"])
    out: dict[str, Any] = {}
    for n, (s, a, p) in scores.items():
        out[n] = {"overall": measure(y, s, a, p)}
        for t in DCASE:
            k = mt == t
            if k.any() and 0 < y[k].sum() < k.sum():
                out[n][t] = measure(y[k], s[k], a[k], None if p is None else p[k])
        out[n]["per_machine_auc"] = {
            u: round(scoring.auc(y[units == u], s[units == u]), 4)
            for u in sorted(set(units))
            if 0 < y[units == u].sum() < (units == u).sum()
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--no-cnn", action="store_true")
    args = ap.parse_args()
    t0 = time.time()
    sets = [Set(t, args.workers) for t in DCASE]
    tab = tabular(sets)
    if not tab["unseen"].any():
        raise SystemExit("no unseen machines on disk: python -m data.real dcase2020-eval")
    print(f"labelled clips: {(~tab['unseen']).sum()} development, {tab['unseen'].sum()} unseen", flush=True)
    wins = None if args.no_cnn else mel_windows(sets, tab)
    emb, emb_name = yamnet_rows(tab, sets)
    members = members_oof(tab, wins, emb)
    ens = stack(members, tab["y"][~tab["unseen"]])
    # what the dashboard runs on every reading: needs no audio beyond the reading summary it already keeps
    rt = stack(members, tab["y"][~tab["unseen"]], only=RUNTIME_MEMBERS)
    res = report(tab, members, ens, rt)

    OUT.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {n: m["model"] for n, m in members.items() if n not in ("cnn", "detector")}, OUT / "members.joblib"
    )
    joblib.dump({"stacker": ens["model"], "names": ens["names"]}, OUT / "stacker.joblib")
    if "cnn" in members:
        members["cnn"]["model"].save(OUT / "cnn.keras")
    joblib.dump({"gbm": members["gbm"]["model"], "stacker": rt["model"], "names": rt["names"],
                 "types": DCASE, "record": None, "alarm_p": rt["thr_fa5"]}, OUT / "runtime.joblib")  # fmt: skip

    from .train import _code_hash, _git_rev

    rec = {
        "run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "git_rev": _git_rev(), "code_sha256": _code_hash(),
        "protocol": __doc__.split("Protocol")[1].strip(),
        "train_clips": int((~tab["unseen"]).sum()), "test_clips": int(tab["unseen"].sum()),
        "train_machines": sorted(set(tab["unit"][~tab["unseen"]])), "test_machines": sorted(set(tab["unit"][tab["unseen"]])),
        "detector": tab["detector"], "pretrained": emb_name or "not on disk (python -m edge.pretrained fetch)",
        "cnn": "skipped (--no-cnn)" if wins is None else {"epochs": CNN_EPOCHS, "windows_per_clip": int(wins.shape[1])},
        "ensemble": {"members": ens["names"], "weights_on_logits": ens["weights"], "intercept": ens["intercept"],
                     "alarm_p_at_5pct_dev_false_alarms": ens["thr_fa5"]},
        "runtime": {"members": rt["names"], "weights_on_logits": rt["weights"], "intercept": rt["intercept"],
                    "alarm_p_at_5pct_dev_false_alarms": rt["thr_fa5"],
                    "note": "the model the dashboard and agent use per reading (edge/models/health/runtime.joblib)"},
        "unseen_machines": res, "seconds": round(time.time() - t0, 1),
    }  # fmt: skip
    RUNS.mkdir(exist_ok=True)
    out: Path = RUNS / f"classify_{rec['run_id']}.json"
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    bundle = joblib.load(OUT / "runtime.joblib")
    bundle["record"] = f"docs/runs/{out.name}"
    bundle["unseen"] = res["runtime@fa5"]["overall"]
    joblib.dump(bundle, OUT / "runtime.joblib")
    print(out)
    print(
        f"{'model':10s} {'AUC':>6s} {'pAUC':>6s} {'prec':>6s} {'recall':>6s} {'FAR':>6s} {'F1':>6s} {'ECE':>6s}"
    )
    for n, r in res.items():
        o = r["overall"]
        print(f"{n:10s} {o['auc']:6.3f} {o['pauc']:6.3f} {o['precision']:6.3f} {o['recall']:6.3f} "
              f"{o['false_alarm_rate']:6.3f} {o['f1']:6.3f} {o.get('ece', float('nan')):6.3f}")  # fmt: skip


# ------------------------------------------------------------------------------------------ at runtime


def detector_p(risk: float | np.ndarray) -> np.ndarray:
    r = np.clip(np.asarray(risk, dtype=float), -50, 50)
    return 1 / (1 + np.exp(-(r - 1)))


@functools.cache
def _runtime(path: str) -> dict[str, Any] | None:
    f = Path(path)
    return joblib.load(f) if f.exists() else None


def judge(mtype: str, row: np.ndarray, normal_rows: np.ndarray, risk: float | None) -> dict[str, Any] | None:
    """One reading -> {p_faulty, says, confidence, ...} from the runtime classifier, or None when there is no
    trained model, the machine type is not one it was trained on, or the machine's normal is not learned."""
    b = _runtime(str(OUT / "runtime.joblib"))
    if b is None or mtype not in b["types"] or risk is None or len(normal_rows) < 10:
        return None
    oh = np.array([[mtype == t for t in b["types"]]], dtype=float)
    z = zrows(np.asarray(row, dtype=float)[None, :], np.asarray(normal_rows, dtype=float))
    p_gbm = b["gbm"].predict_proba(np.hstack([z, oh]))[:, 1]
    cols = {"gbm": logit(p_gbm), "detector": logit(detector_p(risk)).reshape(1)}
    p = float(b["stacker"].predict_proba(np.column_stack([cols[n] for n in b["names"]]))[0, 1])
    sure = max(p, 1 - p)
    alarm = float(b.get("alarm_p", 0.5))  # set where ~5% of normal readings would cross it (faults are rare)
    return {"p_faulty": round(p, 3), "says": "faulty" if p >= alarm else "healthy", "alarm_p": round(alarm, 3),
            "confidence": "high" if sure >= 0.9 else "medium" if sure >= 0.7 else "low",
            "model": "gradient-boosted trees + this machine's detector, calibrated (edge/classify.py)",
            "record": b.get("record"), "on_unseen_machines": b.get("unseen")}  # fmt: skip


if __name__ == "__main__":
    main()
