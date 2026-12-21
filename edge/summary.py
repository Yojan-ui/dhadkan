"""One reading -> a small summary vector: what each machine-specific detector learns from.

A reading is ~10 s of sound (phone mic) or a vibration snapshot. The summary keeps only numbers, never
audio, so it is cheap to store for every reading and is the machine's history:

    log_rms     loudness (log10 RMS of the waveform)
    mel_mean    per mel band, mean log power over the reading       (64)
    mel_std     per mel band, frame-to-frame spread                  (64)
    mel_p95     per mel band, 95th percentile frame (short clicks)   (64)
    mfcc_mean   20 cepstral coefficients of the log-mel frames, mean (20)
    mfcc_std    ... and their spread                                 (20)
    centroid    mean spectral centroid (mel-band index)               (1)
    flatness    mean spectral flatness (0 = tonal, 1 = noise-like)    (1)

Signal quality is measured separately (`quality`): clipping, drop-outs and whether the machine is running
at all. A poor-quality reading is stored but never used to learn and never raises an alarm on its own.

Noise bursts (`burst_mask`, `gate=True`): a factory shed is 75-120 dB and much of that noise comes and goes
(a neighbour's loom starting, a horn, a dropped part, a generator kicking in). Steady shed noise is already
in each machine's learned normal; a burst is not. With `gate=True` the frames inside a burst are left out
before the summary is taken, so a burst cannot look like a fault. A burst = a run of at least BURST_MIN_S
where the frame is much louder than the reading's own quieter frames, either across the whole spectrum
(BURST_DB) or in a few bands at once (a horn or whistle: BURST_TONE_DB in BURST_TONE_BANDS bands). The
machine's own short knocks (bearing impacts, a few ms) are far shorter than BURST_MIN_S and stay in. Machines
whose normal sound is itself intermittent (valves, sliders) are never gated (`gate_for`). If more than
BURST_MAX_SHARE of a reading is burst, the reading is unusable (`quality` reason "noise_burst": measure
again). The cut-offs are assumptions; edge/noise_mix.py measures what they do (docs/NOISE.md).
"""

from dataclasses import dataclass

import numpy as np
from scipy.fft import dct

from . import features
from .config import N_MELS

N_MFCC = 20
CLIP_LEVEL = 0.99  # |sample| at or above this counts as clipped
CLIP_MAX_SHARE = 0.001  # more than 0.1% clipped samples = distorted reading
DROPOUT_MAX_SHARE = 0.2  # more than 20% near-silent frames = microphone covered / recording broke
SILENT_FRAME_RMS = 1e-4  # frame RMS below this (about -80 dBFS) = digital silence / mic dropped out
FRAME = 512
MIN_SECONDS = 2.0  # shorter readings are rejected
BURST_REF_Q = (
    20  # the reading's typical level = its 20th-percentile frame (bursts can fill most of a reading)
)
BURST_DB = 4.0  # frame energy this far above that = a broadband burst
BURST_TONE_DB = 10.0  # ... or this far above in BURST_TONE_BANDS or more mel bands (horn, whistle, siren)
BURST_TONE_BANDS = 3
BURST_MIN_S = 0.2  # a burst lasts at least this long (the machine's own impacts last a few ms)
BURST_MAX_SHARE = 0.5  # more of the reading than this in bursts = unusable, measure again
INTERMITTENT_TYPES = ("valve", "slider")  # their normal sound comes and goes: never gated

FIELDS = (
    ("log_rms", 1),
    ("mel_mean", N_MELS),
    ("mel_std", N_MELS),
    ("mel_p95", N_MELS),
    ("mfcc_mean", N_MFCC),
    ("mfcc_std", N_MFCC),
    ("centroid", 1),
    ("flatness", 1),
)
DIM = sum(n for _, n in FIELDS)


@dataclass(frozen=True)
class Slices:
    log_rms: slice
    mel_mean: slice
    mel_std: slice
    mel_p95: slice
    mfcc_mean: slice
    mfcc_std: slice
    centroid: slice
    flatness: slice


def _slices() -> Slices:
    out, i = {}, 0
    for name, n in FIELDS:
        out[name] = slice(i, i + n)
        i += n
    return Slices(**out)


S = _slices()


def summarise_mel(mel: np.ndarray, log_rms: float) -> np.ndarray:
    """mel: (N_MELS, frames) log10 power, as features.log_mel returns it."""
    db = 10.0 * mel
    mfcc = dct(db, type=2, axis=0, norm="ortho")[:N_MFCC]
    power = 10.0**mel
    idx = np.arange(N_MELS)[:, None]
    centroid = float(np.mean((power * idx).sum(0) / (power.sum(0) + 1e-20)))
    flatness = float(np.mean(np.exp(np.mean(np.log(power + 1e-20), 0)) / (np.mean(power, 0) + 1e-20)))
    v = np.concatenate(
        [
            [log_rms],
            mel.mean(1),
            mel.std(1),
            np.percentile(mel, 95, axis=1),
            mfcc.mean(1),
            mfcc.std(1),
            [centroid],
            [flatness],
        ]
    )
    return v.astype(np.float64)


def gate_for(mtype: str | None) -> bool:
    """Leave noise bursts out for this machine type? Not for machines whose normal sound is intermittent."""
    return (mtype or "") not in INTERMITTENT_TYPES


def burst_mask(mel: np.ndarray) -> np.ndarray:
    """mel: (N_MELS, frames) log10 power. True for frames inside a noise burst (see the module note)."""
    n = mel.shape[1]
    if n < 4:
        return np.zeros(n, dtype=bool)
    db = 10.0 * mel
    energy = 10.0 * np.log10(np.sum(10.0**mel, axis=0) + 1e-20)
    # the reference is the reading's quieter frames (BURST_REF_Q), so a burst that fills most of it is still found
    loud = energy - np.percentile(energy, BURST_REF_Q) >= BURST_DB
    ref = np.percentile(db, BURST_REF_Q, axis=1, keepdims=True)
    tone = np.sum(db - ref >= BURST_TONE_DB, axis=0) >= BURST_TONE_BANDS
    hit = loud | tone
    min_run = max(1, round(BURST_MIN_S * features.SR / features.HOP))
    out = np.zeros(n, dtype=bool)
    i = 0
    while i < n:
        if hit[i]:
            j = i
            while j < n and hit[j]:
                j += 1
            if j - i >= min_run:
                out[max(0, i - 1) : min(n, j + 1)] = True  # one frame either side: the burst's edges
            i = j
        else:
            i += 1
    return out


def summarise(audio: np.ndarray, gate: bool = False) -> np.ndarray:
    """(samples,) at features.SR -> (DIM,) summary. gate=True leaves noise bursts out (module note)."""
    a = np.asarray(audio, dtype=np.float32)
    mel = features.log_mel(a)
    if gate:
        keep = ~burst_mask(mel)
        if 0 < keep.sum() < len(keep) and keep.mean() >= 1 - BURST_MAX_SHARE:
            hop = features.HOP
            parts = [a[i * hop : (i + 1) * hop] for i in np.flatnonzero(keep)]
            kept = np.concatenate(parts).astype(np.float64)
            rms = float(np.sqrt(np.mean(kept**2)) + 1e-12)
            return summarise_mel(mel[:, keep], float(np.log10(rms)))
    rms = float(np.sqrt(np.mean(a.astype(np.float64) ** 2)) + 1e-12)
    return summarise_mel(mel, float(np.log10(rms)))


def quality(audio: np.ndarray, sr: int = features.SR, gate: bool = False) -> dict[str, object]:
    """Is this reading usable? {ok, reasons[], clipped_share, dropout_share, seconds, burst_share}.
    gate=True: a reading that is mostly noise bursts is unusable ("noise_burst")."""
    a = np.asarray(audio, dtype=np.float32)
    seconds = len(a) / sr
    reasons = []
    if seconds < MIN_SECONDS:
        return {
            "ok": False,
            "reasons": ["too_short"],
            "clipped_share": 0.0,
            "dropout_share": 1.0,
            "seconds": seconds,
            "burst_share": 0.0,
        }
    clipped = float(np.mean(np.abs(a) >= CLIP_LEVEL))
    n = len(a) // FRAME
    frame_rms = np.sqrt(np.mean(a[: n * FRAME].astype(np.float64).reshape(n, FRAME) ** 2, axis=1))
    dropout = float(np.mean(frame_rms < SILENT_FRAME_RMS))
    if clipped > CLIP_MAX_SHARE:
        reasons.append("clipped")
    if dropout > DROPOUT_MAX_SHARE:
        reasons.append("dropout")
    burst = float(np.mean(burst_mask(features.log_mel(a)))) if sr == features.SR else 0.0
    if gate and burst > BURST_MAX_SHARE:
        reasons.append("noise_burst")
    return {
        "ok": not reasons,
        "reasons": reasons,
        "clipped_share": round(clipped, 5),
        "dropout_share": round(dropout, 4),
        "seconds": round(seconds, 2),
        "burst_share": round(burst, 3),
    }
