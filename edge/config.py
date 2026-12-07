"""Edge model: paths and the few numbers everything else agrees on."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MODELS = ROOT / "edge" / "models"
RUNS = ROOT / "docs" / "runs"

# Front end. The Android app must reproduce exactly these (see edge/models/frontend.json).
SR = 16_000
HOP_WIN_S = 0.5  # windows overlap by half
N_FFT = 1024
HOP = 512
N_MELS = 64
FRAMES = 32  # 32 frames x hop 512 + n_fft = 16 896 samples = 1.06 s per window

EMBED_DIM = N_MELS  # fault fingerprint = per-mel-band residual profile

# Assumptions (shown in the UI, change here):
THRESHOLD_QUANTILE = 0.95  # per-machine alarm = 95th pct of held-out normal clip scores
MATCH_QUANTILE = 0.99  # registry flag = above 99th pct of similarity on held-out normal clips
PAUC_MAX_FPR = 0.1  # DCASE convention

MACHINE_TYPES = ("pump", "fan", "valve", "slider", "gearbox")


def latest_eval(runs: Path = RUNS) -> tuple[dict | None, list[Path]]:
    """The newest evaluation record of each machine type, merged into one, and the files it came from.

    `edge.train --types X` records only the types it trained (types are retrained as their data lands), so the
    newest eval_*.json alone can hold a single type. Top-level fields (run_id, code hash, ...) are the newest
    file's; each type's block is from the newest file that has that type.
    """
    import json

    merged: dict | None = None
    used: list[Path] = []
    for p in sorted(runs.glob("eval_*.json"), reverse=True):
        rec = json.loads(p.read_text(encoding="utf-8"))
        new = {t: r for t, r in rec.get("types", {}).items() if merged is None or t not in merged["types"]}
        if not new:
            continue
        if merged is None:
            merged = {**rec, "types": {}}
        merged["types"].update(new)
        used.append(p)
    if merged is not None:
        order = [t for t in MACHINE_TYPES if t in merged["types"]] + [
            t for t in merged["types"] if t not in MACHINE_TYPES
        ]
        merged["types"] = {t: merged["types"][t] for t in order}
        merged["merged_from"] = [p.name for p in used]
    return merged, used
