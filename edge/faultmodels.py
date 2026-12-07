"""Which bearing fault: stronger classifiers than the single random forest of edge/faulttype.py, and stricter
tests of them.

    python -m edge.faultmodels       -> docs/runs/faultmodels_<UTC>.json + edge/models/faultmodels.joblib

Data with fault-type labels on disk: CWRU (normal, inner race, outer race, ball; 4 loads; 4 fault sizes) and
NASA IMS (4 bearings that failed: inner race, roller, outer race x2, per the IMS readme). No public set we
have labels imbalance, looseness, misalignment or rubbing, so those are NOT classified (MaFaulDa would add
imbalance and misalignment; docs/DATA_MORE.md).

Feature sets (one 1 s window each, edge/faulttype.py's windows):
  order      faulttype.features: envelope peaks at the bearing's own defect orders x1-3, log kurtosis, crest
             (11; built to transfer to another bearing whose geometry is known)
  shape      dimensionless waveform statistics: skewness, kurtosis, crest, shape, impulse and clearance
             factors, envelope kurtosis (7; transfer too, they have no units)
  spectrum   log band energies, 24 bands 50 Hz - 5.5 kHz, as a share of the total (24; rig-specific)
Models:
  rf_order       the current model (random forest, order features): the baseline
  gbm_transfer   gradient-boosted trees on order + shape (made to go to another rig)
  gbm_all        gradient-boosted trees on order + shape + spectrum (best on the same rig, does not transfer)
  cnn_envelope   a 1-D convolutional network on the envelope spectrum, on an axis of shaft orders 0-12
  ensemble       mean of the members' probabilities (rf_order, gbm_transfer, gbm_all, cnn_envelope)
Tests:
  leave_one_load_out   the protocol edge/faulttype.py reported (train on 3 loads, test on the 4th). The same
                       physical damaged bearing appears at every load, so this is the EASY test.
  leave_one_size_out   train without a fault size (0.007 / 0.014 / 0.021 in), test on it: a damage the model
                       has never seen. Normal recordings: first half of each in training, second half tested.
  ims_cross_rig        trained on all of CWRU, applied to the IMS rig (other bearing, other speed, other
                       sensor; ZA-2115 geometry): last 5% of each failed bearing's life labelled with its readme
                       fault, first 5% of all 7 bearings labelled normal. Only transfer-built models are tried.
Every test reports accuracy, macro F1, per-class precision and recall, and the confusion matrix.
"""

import itertools
import json
import time
from typing import Any

import joblib
import numpy as np
from scipy import signal, stats
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import confusion_matrix

from . import faulttype
from .config import MODELS, RAW, RUNS
from .faulttype import CLASSES, CWRU_6205, FS, Bearing

N_SPEC = 24
ORDER_MAX, ORDER_BINS = 12.0, 240
CNN_EPOCHS = 30
TRANSFER_MODELS = ("rf_order", "gbm_transfer", "ensemble_transfer")


def shape_feats(win: np.ndarray, fs: int) -> np.ndarray:
    x = win - win.mean()
    rms = np.sqrt(np.mean(x**2)) + 1e-12
    absx = np.abs(x)
    env = np.abs(signal.hilbert(signal.sosfiltfilt(_sos(fs), x)))
    return np.array([stats.skew(x), np.log(stats.kurtosis(x, fisher=False) + 1e-9), absx.max() / rms,
                     rms / (absx.mean() + 1e-12), absx.max() / (absx.mean() + 1e-12),
                     absx.max() / (np.mean(np.sqrt(absx)) ** 2 + 1e-12),
                     np.log(stats.kurtosis(env, fisher=False) + 1e-9)], dtype=np.float32)  # fmt: skip


def _sos(fs: int) -> np.ndarray:
    if fs not in faulttype._SOS:
        faulttype._SOS[fs] = signal.butter(4, faulttype.BAND, btype="bandpass", fs=fs, output="sos")
    return faulttype._SOS[fs]


def spectrum_feats(win: np.ndarray, fs: int) -> np.ndarray:
    spec = np.abs(np.fft.rfft((win - win.mean()) * np.hanning(len(win)))) ** 2
    f = np.fft.rfftfreq(len(win), 1 / fs)
    edges = np.geomspace(50, 5_500, N_SPEC + 1)
    e = np.array([spec[(f >= a) & (f < b)].sum() for a, b in itertools.pairwise(edges)])
    return np.log(e / (e.sum() + 1e-20) + 1e-12).astype(np.float32)


def envelope_orders(win: np.ndarray, fs: int, shaft_hz: float) -> np.ndarray:
    """Envelope spectrum resampled onto shaft orders 0-ORDER_MAX, log, z-scored within the window."""
    env = np.abs(signal.hilbert(signal.sosfiltfilt(_sos(fs), win - win.mean())))
    env -= env.mean()
    spec = np.abs(np.fft.rfft(env * np.hanning(len(env))))
    orders = np.fft.rfftfreq(len(env), 1 / fs) / shaft_hz
    grid = np.linspace(0, ORDER_MAX, ORDER_BINS)
    v = np.log(np.interp(grid, orders, spec) + 1e-9)
    return ((v - v.mean()) / (v.std() + 1e-9)).astype(np.float32)


def window_table(x: np.ndarray, fs: int, shaft_hz: float, bearing: Bearing) -> dict[str, np.ndarray]:
    W = faulttype.windows(x, fs)
    return {
        "order": np.stack([faulttype.features(w, fs, shaft_hz, bearing) for w in W]),
        "shape": np.stack([shape_feats(w, fs) for w in W]),
        "spectrum": np.stack([spectrum_feats(w, fs) for w in W]),
        "env": np.stack([envelope_orders(w, fs, shaft_hz) for w in W]),
    }


def cwru_table() -> dict[str, Any]:
    tabs, y, load, size, rec, pos = [], [], [], [], [], []
    for k, r in enumerate(faulttype.load_cwru()):
        t = window_table(r["x"], FS, r["rpm"] / 60, CWRU_6205)
        n = len(t["order"])
        tabs.append(t)
        y += [CLASSES.index(r["label"])] * n
        load += [r["load"]] * n
        size += [r["size"] if r["size"] is not None else -1.0] * n
        rec += [k] * n
        pos += list(np.arange(n) / n)  # position inside its recording (0 = start, ~1 = end)
    T = {k: np.concatenate([t[k] for t in tabs]) for k in tabs[0]}
    return {
        **T,
        "y": np.array(y),
        "load": np.array(load),
        "size": np.array(size),
        "rec": np.array(rec),
        "pos": np.array(pos),
    }


# ------------------------------------------------------------------------------------------- the models


def _gbm() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                          l2_regularization=1.0, class_weight="balanced", random_state=0)  # fmt: skip


def _cnn(env: np.ndarray, y: np.ndarray, seed: int = 0) -> Any:
    import tensorflow as tf

    tf.keras.utils.set_random_seed(seed)
    L = tf.keras.layers
    net = tf.keras.Sequential([
        L.Input((ORDER_BINS, 1)),
        L.Conv1D(16, 7, padding="same"), L.BatchNormalization(), L.ReLU(), L.MaxPooling1D(2),
        L.Conv1D(32, 5, padding="same"), L.BatchNormalization(), L.ReLU(), L.MaxPooling1D(2),
        L.Conv1D(64, 3, padding="same"), L.BatchNormalization(), L.ReLU(),
        L.GlobalMaxPooling1D(), L.Dropout(0.3), L.Dense(len(CLASSES), activation="softmax"),
    ])  # fmt: skip
    net.compile(optimizer=tf.keras.optimizers.Adam(1e-3), loss="sparse_categorical_crossentropy")
    counts = np.bincount(y, minlength=len(CLASSES)).astype(float)
    cw = {i: float(len(y) / (len(CLASSES) * max(c, 1))) for i, c in enumerate(counts)}
    net.fit(env[..., None], y, epochs=CNN_EPOCHS, batch_size=64, verbose=0, class_weight=cw)
    return net


FEATS = {
    "rf_order": ("order",),
    "gbm_transfer": ("order", "shape"),
    "gbm_all": ("order", "shape", "spectrum"),
}


def fit_all(T: dict[str, Any], idx: np.ndarray, cnn: bool = True) -> dict[str, Any]:
    y = T["y"][idx]
    m: dict[str, Any] = {}
    for name, keys in FEATS.items():
        X = np.hstack([T[k][idx] for k in keys])
        m[name] = (faulttype.model() if name == "rf_order" else _gbm()).fit(X, y)
    if cnn:
        m["cnn_envelope"] = _cnn(T["env"][idx], y)
    return m


def predict_all(models: dict[str, Any], T: dict[str, Any], idx: np.ndarray) -> dict[str, np.ndarray]:
    P = {}
    for name, keys in FEATS.items():
        if name in models:
            P[name] = models[name].predict_proba(np.hstack([T[k][idx] for k in keys]))
    if "cnn_envelope" in models:
        P["cnn_envelope"] = models["cnn_envelope"].predict(T["env"][idx][..., None], verbose=0)
    P["ensemble"] = np.mean([P[n] for n in P], axis=0)
    P["ensemble_transfer"] = np.mean([P[n] for n in ("rf_order", "gbm_transfer") if n in P], axis=0)
    return P


def measure(y: np.ndarray, p: np.ndarray) -> dict[str, Any]:
    pred = p.argmax(axis=1)
    cm = confusion_matrix(y, pred, labels=range(len(CLASSES)))
    per = {}
    f1s = []
    for i, c in enumerate(CLASSES):
        if cm[i].sum() == 0 and cm[:, i].sum() == 0:
            continue
        prec = cm[i, i] / cm[:, i].sum() if cm[:, i].sum() else 0.0
        rec = cm[i, i] / cm[i].sum() if cm[i].sum() else None
        per[c] = {"precision": round(float(prec), 4), "recall": None if rec is None else round(float(rec), 4),
                  "n": int(cm[i].sum())}  # fmt: skip
        if rec is not None:
            f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return {"accuracy": round(float((pred == y).mean()), 4), "macro_f1": round(float(np.mean(f1s)), 4),
            "per_class": per, "confusion": cm.tolist(), "n": len(y)}  # fmt: skip


def run_folds(
    T: dict[str, Any], folds: dict[str, tuple[np.ndarray, np.ndarray]], cnn: bool
) -> dict[str, Any]:
    per_fold: dict[str, dict[str, Any]] = {}
    pooled: dict[str, list[np.ndarray]] = {}
    ys = []
    for name, (tr, te) in folds.items():
        P = predict_all(fit_all(T, tr, cnn), T, te)
        per_fold[name] = {m: measure(T["y"][te], p) for m, p in P.items()}
        for m, p in P.items():
            pooled.setdefault(m, []).append(p)
        ys.append(T["y"][te])
    y = np.concatenate(ys)
    return {"pooled": {m: measure(y, np.vstack(p)) for m, p in pooled.items()}, "folds": per_fold}


def ims_cross_rig(models: dict[str, Any]) -> dict[str, Any] | None:
    from . import ims

    if not (RAW / "ims" / "meta.json").exists():
        return None
    tabs, ys, who = [], [], []
    for key in [*ims.FAILED, *ims.HEALTHY]:
        _t, x = ims.load(*key)
        k = max(3, len(x) // 20)
        parts = [(x[:k], "normal")]
        if key in ims.FAILED:
            parts.append((x[-k:], ims.FAILED[key]))
        g = np.gcd(int(ims.FS), FS)
        for snaps, label in parts:
            for snap in snaps:  # one snapshot at a time: no window straddles two snapshots
                sig = signal.resample_poly(snap.astype(np.float64), FS // g, int(ims.FS) // g)
                tab = window_table(sig, FS, ims.SHAFT_HZ, ims.ZA2115)
                tabs.append(tab)
                ys += [CLASSES.index(label)] * len(tab["order"])
                who += [f"{key[0]}/{key[1]}:{'late' if label != 'normal' else 'early'}"] * len(tab["order"])
    T = {k: np.concatenate([t[k] for t in tabs]) for k in tabs[0]}
    T["y"] = np.array(ys)
    idx = np.arange(len(ys))
    P = predict_all({n: models[n] for n in ("rf_order", "gbm_transfer") if n in models}, T, idx)
    who_a = np.array(who)
    out: dict[str, Any] = {}
    for m in TRANSFER_MODELS:
        out[m] = measure(T["y"], P[m])
        out[m]["per_bearing_majority"] = {
            w: CLASSES[int(np.bincount(P[m][who_a == w].argmax(1), minlength=len(CLASSES)).argmax())]
            for w in dict.fromkeys(who)
        }
    out["truth"] = {w: CLASSES[int(T["y"][who_a == w][0])] for w in dict.fromkeys(who)}
    return out


def main() -> None:
    import argparse

    from .train import _code_hash, _git_rev

    ap = argparse.ArgumentParser()
    ap.add_argument("--no-cnn", action="store_true")
    args = ap.parse_args()
    cnn = not args.no_cnn
    t0 = time.time()
    T = cwru_table()
    loads = sorted(set(T["load"].tolist()))
    lolo = {
        f"held_out_load_{h}hp": (np.flatnonzero(T["load"] != h), np.flatnonzero(T["load"] == h))
        for h in loads
    }
    normal = T["y"] == 0
    loso = {}
    for s in (0.007, 0.014, 0.021):
        te = (np.isclose(T["size"], s) & ~normal) | (normal & (T["pos"] >= 0.5))
        tr = (~np.isclose(T["size"], s) & ~normal) | (normal & (T["pos"] < 0.5))
        loso[f"held_out_size_{s}in"] = (np.flatnonzero(tr), np.flatnonzero(te))
    rec: dict[str, Any] = {
        "run_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "git_rev": _git_rev(), "code_sha256": _code_hash(),
        "protocol": __doc__.split("Tests:")[1].strip(), "classes": list(CLASSES),
        "windows": {c: int((T["y"] == i).sum()) for i, c in enumerate(CLASSES)},
        "cnn": "skipped (--no-cnn)" if not cnn else {"epochs": CNN_EPOCHS, "input": f"envelope spectrum, orders 0-{ORDER_MAX}"},
        "leave_one_load_out": run_folds(T, lolo, cnn),
        "leave_one_size_out": run_folds(T, loso, cnn),
    }  # fmt: skip
    final = fit_all(T, np.arange(len(T["y"])), cnn)
    rec["ims_cross_rig"] = ims_cross_rig(final)
    rec["seconds"] = round(time.time() - t0, 1)
    joblib.dump({n: final[n] for n in FEATS}, MODELS / "faultmodels.joblib")
    if cnn:
        final["cnn_envelope"].save(MODELS / "faultmodels_cnn.keras")
    out = RUNS / f"faultmodels_{rec['run_id']}.json"
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    print(out)
    for test in ("leave_one_load_out", "leave_one_size_out"):
        print(test)
        for m, r in rec[test]["pooled"].items():
            print(f"  {m:18s} acc {r['accuracy']:.3f}  macro F1 {r['macro_f1']:.3f}")
    if rec["ims_cross_rig"]:
        print("ims_cross_rig")
        for m in TRANSFER_MODELS:
            r = rec["ims_cross_rig"][m]
            print(
                f"  {m:18s} acc {r['accuracy']:.3f}  macro F1 {r['macro_f1']:.3f}  {r['per_bearing_majority']}"
            )


if __name__ == "__main__":
    main()
