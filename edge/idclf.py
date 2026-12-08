"""Machine-ID classification as an anomaly detector: the method that won DCASE 2020 Task 2, built here.

    python -m edge.idclf --types fan pump slider valve [--epochs 20] [--seeds 0 1 2]
        -> docs/runs/idclf_<UTC>.json, per-clip scores in data/cache/idclf/ (git-ignored)

Idea (Giri et al., DCASE 2020 rank 1, dcase.community/documents/workshop2020/proceedings/DCASE2020Workshop_Giri_65.pdf):
for each machine type, train one network on the NORMAL clips of all its machine IDs to say WHICH machine a
sound came from. It learns what each machine normally sounds like in fine detail. A faulty clip does not
sound like its own machine any more, so the network's confidence in the right ID drops. Anomaly score =
minus the log-probability of the clip's true ID, averaged over the clip's patches. No anomalous clip is
used anywhere in training or in any choice.

Front end (as the paper): 16 kHz, log-mel, 1,024-point FFT, hop 512 (32 ms), 128 mel bands; patches of 64
frames, 8 frames apart at test time. Network: MobileNetV2 width 0.5, trained from scratch (no pretrained
weights). Spectral warping (mel axis warped with exponent 0.95 and 1.05, each a class of its own per ID)
is on by default, as in the paper.

Protocol (edge/dcase_official.py has the details):
  * One model per type, trained on the normal training clips of its 4 development IDs and its 3 evaluation
    IDs (the challenge's "additional training dataset"). The last HOLD clips per ID are held out: the model
    never trains on them; they set each machine's alarm level and the per-ID score standardisation.
  * Scored on the development test split (IDs 00-06) and the evaluation test split (IDs 01-05, published
    ground truth). Score variants are CHOSEN on the development test split only (mean pAUC, AUC breaks ties);
    the evaluation numbers of the chosen variant are the headline, every variant's are in the record.
  * The model of the last epoch is used (no epoch is picked by a test score).
  * Needs PyTorch (requirements-bench.txt); runs on Apple MPS, CUDA or CPU.
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import data, dcase_official
from .config import ROOT

SR = 16_000
N_FFT = 1024
HOP = 512
N_MELS = 128
PATCH = 64
TEST_HOP = 8
HOLD = 50  # held-out normal clips per ID (alarm level + standardisation)
WARPS = (1.0, 0.95, 1.05)
CACHE = ROOT / "data" / "cache" / "idclf"
TYPES = dcase_official.TYPES


# ------------------------------------------------------------------------------------------ the clips


def clips(mtype: str, limit: int | None = None) -> list[data.Clip]:
    """Development + evaluation IDs of one type, HOLD normal clips per ID held out ('val')."""
    out = data.dcase2020(mtype, n_val=HOLD) + data.dcase2020(mtype, n_val=HOLD, folder=data.UNSEEN_FOLDER)
    if limit:  # smoke tests: a few clips of each unit / split / label
        keep: dict[tuple[str, str, int], int] = {}
        small = []
        for c in out:
            k = (c.unit, c.split, c.label)
            if keep.get(k, 0) < limit:
                keep[k] = keep.get(k, 0) + 1
                small.append(c)
        out = small
    return out


# ------------------------------------------------------------------------------------------ front end


def _mel_fb() -> np.ndarray:
    import librosa

    return librosa.filters.mel(sr=SR, n_fft=N_FFT, n_mels=N_MELS).astype(np.float32)  # (128, 513)


def logmel(paths: list[Path], device: str, batch: int = 64) -> np.ndarray:
    """(n, 128, frames) float16 log-mel (dB) of 16 kHz clips; clips are cut / padded to the first clip's length."""
    import soundfile as sf
    import torch

    fb = torch.from_numpy(_mel_fb()).to(device)
    win = torch.hann_window(N_FFT, device=device)
    out: list[np.ndarray] = []
    n_samp = None
    for i in range(0, len(paths), batch):
        wavs = []
        for p in paths[i : i + batch]:
            x, sr = sf.read(p, dtype="float32", always_2d=True)
            if sr != SR:
                raise ValueError(f"{p}: {sr} Hz, expected {SR}")
            x = x[:, 0]
            n_samp = n_samp or len(x)
            x = np.pad(x, (0, max(0, n_samp - len(x))))[:n_samp]
            wavs.append(x)
        w = torch.from_numpy(np.stack(wavs)).to(device)
        spec = torch.stft(w, N_FFT, HOP, window=win, center=True, return_complex=True).abs() ** 2
        mel = torch.einsum("mf,bft->bmt", fb, spec)
        out.append((10 * torch.log10(mel + 1e-10)).to(torch.float16).cpu().numpy())
    return np.concatenate(out)


def cached_logmel(mtype: str, cl: list[data.Clip], device: str) -> np.ndarray:
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(("\n".join(str(c.path) for c in cl) + f"{N_MELS}{HOP}").encode()).hexdigest()[:12]
    f = CACHE / f"logmel_{mtype}_{len(cl)}_{key}.npy"
    if f.exists():
        return np.load(f, mmap_mode="r")
    t0 = time.time()
    x = logmel([c.path for c in cl], device)
    np.save(f, x)
    log(event="logmel", mtype=mtype, clips=len(cl), seconds=round(time.time() - t0, 1))
    return np.load(f, mmap_mode="r")


# --------------------------------------------------------------------------------------------- network


def build_mobilenetv2(n_classes: int, width: float = 0.5) -> Any:
    """MobileNetV2 (Sandler et al. 2018) for one-channel (time x mel) patches, trained from scratch."""
    import torch
    from torch import nn

    def div8(v: float) -> int:
        n = max(8, int(v + 4) // 8 * 8)
        return n + 8 if n < 0.9 * v else n

    class Inverted(nn.Module):
        def __init__(self, cin: int, cout: int, stride: int, expand: int) -> None:
            super().__init__()
            mid = cin * expand
            layers: list[nn.Module] = []
            if expand != 1:
                layers += [nn.Conv2d(cin, mid, 1, bias=False), nn.BatchNorm2d(mid), nn.ReLU6(inplace=True)]
            layers += [
                nn.Conv2d(mid, mid, 3, stride, 1, groups=mid, bias=False),
                nn.BatchNorm2d(mid),
                nn.ReLU6(inplace=True),
                nn.Conv2d(mid, cout, 1, bias=False),
                nn.BatchNorm2d(cout),
            ]
            self.body = nn.Sequential(*layers)
            self.skip = stride == 1 and cin == cout

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return x + self.body(x) if self.skip else self.body(x)

    class Net(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            cfg = [(1, 16, 1, 1), (6, 24, 2, 2), (6, 32, 3, 2), (6, 64, 4, 2), (6, 96, 3, 1), (6, 160, 3, 2), (6, 320, 1, 1)]  # fmt: skip
            c = div8(32 * width)
            layers: list[nn.Module] = [nn.Conv2d(1, c, 3, 2, 1, bias=False), nn.BatchNorm2d(c), nn.ReLU6(inplace=True)]  # fmt: skip
            for t, ch, n, s in cfg:
                out = div8(ch * width)
                for i in range(n):
                    layers.append(Inverted(c, out, s if i == 0 else 1, t))
                    c = out
            self.embed_dim = 1280
            layers += [nn.Conv2d(c, 1280, 1, bias=False), nn.BatchNorm2d(1280), nn.ReLU6(inplace=True)]
            self.features = nn.Sequential(*layers)
            self.drop = nn.Dropout(0.2)
            self.head = nn.Linear(1280, n_classes)

        def embed(self, x: torch.Tensor) -> torch.Tensor:
            return self.features(x).mean(dim=(2, 3))

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.head(self.drop(self.embed(x)))

    return Net()


def warp_index(alpha: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mel bin m of the warped patch reads source position ((m/(M-1))**alpha)*(M-1), linearly interpolated."""
    pos = (np.arange(N_MELS) / (N_MELS - 1)) ** alpha * (N_MELS - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, N_MELS - 1)
    return i0, i1, (pos - i0).astype(np.float32)


def apply_warp(x: np.ndarray, which: np.ndarray, warps: tuple[float, ...]) -> np.ndarray:
    """x (b, time, mel); which[b] indexes warps."""
    out = x.copy()
    for k, a in enumerate(warps):
        if a == 1.0:
            continue
        sel = which == k
        if sel.any():
            i0, i1, w = warp_index(a)
            out[sel] = x[sel][:, :, i0] * (1 - w) + x[sel][:, :, i1] * w
    return out


# -------------------------------------------------------------------------------------------- training


def log(**kw: Any) -> None:
    print(json.dumps({"t": time.strftime("%H:%M:%S"), **kw}), flush=True)


def device_name(want: str | None = None) -> str:
    import torch

    if want:
        return want
    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def train_type(
    mtype: str,
    cl: list[data.Clip],
    x: np.ndarray,
    *,
    epochs: int,
    seed: int,
    warp: bool,
    device: str,
    batch: int = 256,
    patches_per_clip: int = 16,
    lr: float = 1e-3,
) -> tuple[Any, dict[str, Any]]:
    import torch

    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    ids = sorted({c.unit for c in cl})
    cls = {u: i for i, u in enumerate(ids)}
    warps = WARPS if warp else (1.0,)
    tr = np.array([i for i, c in enumerate(cl) if c.split == "train"])
    va = np.array([i for i, c in enumerate(cl) if c.split == "val"])
    ytr = np.array([cls[cl[i].unit] for i in tr])
    yva = np.array([cls[cl[i].unit] for i in va])
    sample = x[tr[rng.choice(len(tr), min(len(tr), 500), replace=False)]].astype(np.float32)
    mu, sd = float(sample.mean()), float(sample.std() + 1e-6)
    n_frames = x.shape[2]
    net = build_mobilenetv2(len(ids) * len(warps)).to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    steps = max(1, len(tr) * patches_per_clip // batch)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=epochs * steps, pct_start=0.1)
    lossf = torch.nn.CrossEntropyLoss()
    hist = []
    t_start = time.time()
    for ep in range(epochs):
        net.train()
        t0, tot = time.time(), 0.0
        for _ in range(steps):
            j = rng.integers(0, len(tr), batch)
            off = rng.integers(0, n_frames - PATCH + 1, batch)
            xb = np.stack([x[tr[a], :, o : o + PATCH].T for a, o in zip(j, off, strict=True)]).astype(
                np.float32
            )
            wb = rng.integers(0, len(warps), batch)
            xb = apply_warp(xb, wb, warps)
            yb = ytr[j] * len(warps) + wb
            xt = torch.from_numpy((xb - mu) / sd).unsqueeze(1).to(device)
            loss = lossf(net(xt), torch.from_numpy(yb).to(device))
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            tot += loss.item()
        acc = id_accuracy(net, x, va, yva, len(warps), mu, sd, device)
        hist.append({"epoch": ep + 1, "loss": round(tot / steps, 4), "val_id_acc": round(acc, 4),
                     "seconds": round(time.time() - t0, 1)})  # fmt: skip
        log(event="epoch", mtype=mtype, seed=seed, **hist[-1])
    meta = {"ids": ids, "warps": list(warps), "mu": mu, "sd": sd, "epochs": epochs, "seed": seed,
            "steps_per_epoch": steps, "batch": batch, "lr": lr, "history": hist,
            "train_clips": len(tr), "held_out_clips": len(va), "train_seconds": round(time.time() - t_start, 1)}  # fmt: skip
    return net, meta


def clip_patches(spec: np.ndarray) -> np.ndarray:
    """All test patches of one clip: (n, time, mel)."""
    starts = range(0, spec.shape[1] - PATCH + 1, TEST_HOP)
    return np.stack([spec[:, s : s + PATCH].T for s in starts]).astype(np.float32)


def forward_clips(
    net: Any, x: np.ndarray, idx: np.ndarray, mu: float, sd: float, device: str, chunk: int = 16
) -> tuple[np.ndarray, np.ndarray]:
    """Per-clip patch log-probabilities (n_clips, n_patches, n_classes) and mean embeddings (n_clips, 1280)."""
    import torch

    net.eval()
    lps, embs = [], []
    with torch.no_grad():
        for i in range(0, len(idx), chunk):
            pats = np.stack([clip_patches(np.asarray(x[k], dtype=np.float32)) for k in idx[i : i + chunk]])
            b, n = pats.shape[:2]
            xt = torch.from_numpy((pats.reshape(b * n, PATCH, N_MELS) - mu) / sd).unsqueeze(1).to(device)
            e = net.embed(xt)
            lp = torch.log_softmax(net.head(e), dim=1)
            lps.append(lp.reshape(b, n, -1).cpu().numpy())
            embs.append(e.reshape(b, n, -1).mean(1).cpu().numpy())
    return np.concatenate(lps), np.concatenate(embs)


def id_accuracy(
    net: Any, x: np.ndarray, idx: np.ndarray, y: np.ndarray, n_warps: int, mu: float, sd: float, device: str
) -> float:
    if not len(idx):
        return float("nan")
    lp, _ = forward_clips(net, x, idx, mu, sd, device)
    unwarped = lp[:, :, ::n_warps].mean(1)
    return float((unwarped.argmax(1) == y).mean())


# --------------------------------------------------------------------------------------------- scoring


def score_variants(lp: np.ndarray, true_cls: np.ndarray, n_warps: int) -> dict[str, np.ndarray]:
    """Anomaly scores from patch log-probs. true_cls = index of the clip's ID (unwarped class = id*n_warps)."""
    k = true_cls * n_warps
    lpt = lp[np.arange(len(lp)), :, k]  # (clips, patches): log p(true ID, unwarped)
    p_id = np.exp(lp).reshape(lp.shape[0], lp.shape[1], -1, n_warps).sum(3)  # ID prob, warps summed
    lpid = np.log(np.clip(p_id[np.arange(len(lp)), :, true_cls], 1e-12, 1))
    return {
        "nll_mean": -lpt.mean(1),
        "nll_of_mean_p": -np.log(np.clip(np.exp(lpt).mean(1), 1e-12, 1)),
        "nll_p90": -np.quantile(lpt, 0.1, axis=1),
        "id_nll_mean": -lpid.mean(1),
    }


def knn_scores(emb: np.ndarray, units: np.ndarray, ref_emb: np.ndarray, ref_units: np.ndarray) -> np.ndarray:
    """Cosine distance to the nearest normal training clip of the same machine ID."""

    def unit_norm(a: np.ndarray) -> np.ndarray:
        return a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)

    e, r = unit_norm(emb), unit_norm(ref_emb)
    out = np.zeros(len(e))
    for u in np.unique(units):
        q, ref = units == u, ref_units == u
        out[q] = 1 - (e[q] @ r[ref].T).max(1)
    return out


def maha_scores(emb: np.ndarray, units: np.ndarray, ref_emb: np.ndarray, ref_units: np.ndarray) -> np.ndarray:
    """Mahalanobis distance to the machine ID's normal training embeddings (Ledoit-Wolf shrinkage)."""
    from sklearn.covariance import LedoitWolf

    out = np.zeros(len(emb))
    for u in np.unique(units):
        q, ref = units == u, ref_units == u
        lw = LedoitWolf().fit(ref_emb[ref])
        out[q] = lw.mahalanobis(emb[q])
    return out


def evaluate(
    cl: list[data.Clip], scores: dict[str, np.ndarray], idx_test: np.ndarray, idx_val: np.ndarray
) -> dict[str, Any]:
    """Per variant: per-unit metrics (alarm level from the held-out normal clips) + DCASE summary."""
    units = np.array([cl[i].unit for i in idx_test])
    y = np.array([cl[i].label for i in idx_test])
    vunits = np.array([cl[i].unit for i in idx_val])
    res = {}
    for name, s in scores.items():
        st, sv = s[: len(idx_test)], s[len(idx_test) :]
        ref = {u: sv[vunits == u] for u in np.unique(vunits)}
        pu = dcase_official.score_units(list(units), y, st, ref)
        res[name] = {"per_unit": pu}
    return res


def run_type(mtype: str, a: argparse.Namespace, device: str) -> dict[str, Any]:
    cl = clips(mtype, a.limit)
    x = cached_logmel(mtype, cl, device)
    te = np.array([i for i, c in enumerate(cl) if c.split == "test"])
    va = np.array([i for i, c in enumerate(cl) if c.split == "val"])
    tr = np.array([i for i, c in enumerate(cl) if c.split == "train"])
    seeds_out = []
    all_scores: dict[str, list[np.ndarray]] = {}
    for seed in a.seeds:
        net, meta = train_type(mtype, cl, x, epochs=a.epochs, seed=seed, warp=not a.no_warp, device=device,
                               batch=a.batch, lr=a.lr)  # fmt: skip
        nw = len(meta["warps"])
        cls = {u: i for i, u in enumerate(meta["ids"])}
        idx = np.concatenate([te, va])
        lp, emb = forward_clips(net, x, idx, meta["mu"], meta["sd"], device)
        true = np.array([cls[cl[i].unit] for i in idx])
        sc = score_variants(lp, true, nw)
        # embedding members: reference = a subsample of each ID's training clips (normal only)
        rng = np.random.default_rng(seed)
        ref_idx = np.concatenate([
            rng.choice(np.array([i for i in tr if cl[i].unit == u]), min(a.ref_per_id, sum(cl[i].unit == u for i in tr)), replace=False)
            for u in meta["ids"]
        ])  # fmt: skip
        _, ref_emb = forward_clips(net, x, ref_idx, meta["mu"], meta["sd"], device)
        units = np.array([cl[i].unit for i in idx])
        ref_units = np.array([cl[i].unit for i in ref_idx])
        sc["knn_embed"] = knn_scores(emb, units, ref_emb, ref_units)
        sc["maha_embed"] = maha_scores(emb, units, ref_emb, ref_units)
        for k, v in sc.items():
            all_scores.setdefault(k, []).append(v)
        res = evaluate(cl, sc, te, va)
        for v in res.values():
            v["summary"] = dcase_official.summarise(v["per_unit"])
        seeds_out.append({"meta": meta, "variants": res})
        save = CACHE / f"scores_{mtype}_{a.tag}_s{seed}.npz"
        np.savez_compressed(save, idx=idx, units=units, y=np.array([cl[i].label for i in idx]),
                            split=np.array([cl[i].split for i in idx]), **sc)  # fmt: skip
        if a.save_model:
            import torch

            torch.save({"state": net.state_dict(), "meta": meta}, CACHE / f"model_{mtype}_{a.tag}_s{seed}.pt")
    # seed ensemble: mean of per-seed scores, each z-standardised per ID on the held-out normal clips
    out: dict[str, Any] = {"seeds": seeds_out}
    if len(a.seeds) > 1:
        units = np.array([cl[i].unit for i in np.concatenate([te, va])])
        is_val = np.r_[np.zeros(len(te), bool), np.ones(len(va), bool)]
        ens = {k: np.mean([zstd(s, units, is_val) for s in v], axis=0) for k, v in all_scores.items()}
        res = evaluate(cl, ens, te, va)
        for v in res.values():
            v["summary"] = dcase_official.summarise(v["per_unit"])
        out["seed_ensemble"] = res
    return out


def zstd(s: np.ndarray, units: np.ndarray, is_val: np.ndarray) -> np.ndarray:
    """Standardise scores per machine ID with the mean / std of its held-out normal clips (Giri's method)."""
    out = np.empty_like(s, dtype=float)
    for u in np.unique(units):
        k = units == u
        ref = s[k & is_val]
        out[k] = (s[k] - ref.mean()) / (ref.std() + 1e-9)
    return out


def merge_units(per_type: dict[str, Any], variant: str, which: str = "seed0") -> dict[str, Any]:
    units: dict[str, Any] = {}
    for blk in per_type.values():
        src = (
            blk["seed_ensemble"]
            if which == "ensemble" and "seed_ensemble" in blk
            else blk["seeds"][0]["variants"]
        )
        units.update(src[variant]["per_unit"])
    return units


def choose(per_type: dict[str, Any], which: str) -> tuple[str, dict[str, Any]]:
    """Pick the score variant with the best development mean pAUC (AUC breaks ties). Eval is not looked at."""
    best, best_key = None, (-1.0, -1.0)
    table = {}
    variants = next(iter(per_type.values()))["seeds"][0]["variants"]
    for v in variants:
        summ = dcase_official.summarise(merge_units(per_type, v, which))
        table[v] = summ
        dev = summ.get("dev", {})
        if "mean_4_types" in dev:
            key = (dev["mean_4_types"]["pauc"], dev["mean_4_types"]["auc"])
        else:  # a run on fewer types: mean over the types present
            ts = [t for t in TYPES if t in dev]
            key = (float(np.mean([dev[t]["pauc"] for t in ts])), float(np.mean([dev[t]["auc"] for t in ts])))
        if key > best_key:
            best, best_key = v, key
    assert best is not None
    return best, table


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--types", nargs="+", default=list(TYPES))
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--seeds", type=int, nargs="+", default=[0])
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--no-warp", action="store_true")
    ap.add_argument("--ref-per-id", type=int, default=400)
    ap.add_argument("--limit", type=int, default=None, help="smoke test: N clips per unit/split/label")
    ap.add_argument("--device", default=None)
    ap.add_argument("--tag", default="main")
    ap.add_argument("--save-model", action="store_true")
    a = ap.parse_args()
    device = device_name(a.device)
    log(event="start", device=device, args=vars(a))
    t0 = time.time()
    per_type = {t: run_type(t, a, device) for t in a.types}
    rec: dict[str, Any] = {"method": "machine-ID classifier (MobileNetV2 x0.5, log-mel, spectral warping)",
                           "args": vars(a), "device": device, "front_end": {"sr": SR, "n_fft": N_FFT, "hop": HOP,
                           "n_mels": N_MELS, "patch": PATCH, "test_hop": TEST_HOP, "held_out_per_id": HOLD},
                           "per_type": per_type, "seconds": round(time.time() - t0, 1)}  # fmt: skip
    for which in ("seed0", "ensemble") if len(a.seeds) > 1 else ("seed0",):
        chosen, table = choose(per_type, which)
        rec[f"chosen_{which}"] = {"variant": chosen, "summary": table[chosen],
                                  "versus": dcase_official.versus(table[chosen]), "all_variants": table}  # fmt: skip
        log(event="chosen", which=which, variant=chosen, summary=table[chosen])
    if a.limit:
        rec["smoke_test"] = True
    p = dcase_official.write(f"idclf_{a.tag}" if not a.limit else "idclf_smoke", rec)
    log(event="done", record=str(p), seconds=rec["seconds"])


if __name__ == "__main__":
    main()
