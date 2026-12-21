"""Shed-noise test: how Dhadkan's per-machine detector holds up in a loud factory shed.

    python -m edge.noise_mix                      -> docs/runs/noise_<UTC>.json + docs/media/noise_chart.svg
    python -m edge.noise_mix --noise shed.wav     -> the same, with a REAL shed recording as the steady noise

The question a jury asks: a shed is 75-120 dB, so how can a microphone hear one machine? Two kinds of noise:

  * STEADY noise (other looms, motors, fans running all day). Dhadkan learns each machine's normal in its own
    shed, so this noise is inside the learned normal. What it costs is sensitivity: the louder the shed is
    compared with the machine, the more a fault is buried. Measured as "steady": the noise is mixed into
    every reading, learning and test alike, at a machine-to-noise ratio (SNR) of +10, 0 and -10 dB.
  * BURSTS (a neighbour's machine starting, a horn, a dropped part). They are not in the learned normal and
    can look like a fault. Measured as "bursts": steady noise at 0 dB, plus one burst in each test reading
    at 0, +6, +12 and +20 dB above the machine, with the burst gate off and on (edge/summary.burst_mask).

What it reports per condition (each test reading is one 5 s phone-style reading):
  false-alarm rate  share of NORMAL test readings at or above the machine's alarm level (risk >= 1)
  caught            share of FAULTY test readings at or above it
  AUC               how well the risk separates faulty from normal readings
These are single readings. The live app also needs 2 of the last 3 readings and 2 detectors to agree
(edge/confirm.py), which removes most single-reading false alarms; that layer is not applied here.

Data: by default the real DCASE 2020 / MIMII DUE recordings shipped in data/demo_clips (fan and pump IDs 00
and 02, gearbox sections 00-02). Small: ~10 normal and ~30 faulty test readings per machine; the counts are
in the record. The synthetic shed noise is SYNTHETIC and labelled so in the record and the chart: pink noise,
mains hum and a neighbour loom's beat (about 3 beats a second). Bursts are synthetic too. Pass --noise with
a phone recording of a real shed (30 minutes, nothing touching the phone) to replace the steady noise.
"""

import argparse
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from . import features, scoring, summary
from .config import ROOT, RUNS, SR
from .detectors import WIDTH, MachineModel, chosen

CLIPS = ROOT / "data" / "demo_clips"
CHART = ROOT / "docs" / "media" / "noise_chart.svg"
READ_S = 5.0  # one reading = 5 s (a phone check is cut into readings of a few seconds)
STEADY_SNR = (10.0, 0.0, -10.0)  # machine-to-shed-noise ratio (dB), learning and test
BURST_DB = (0.0, 6.0, 12.0, 20.0)  # burst level above the machine (dB)
BURST_KINDS = ("start", "horn", "clang")
LEARN_SHARE = 0.65  # first 65% of each machine's normal clips: learning; the rest: normal test readings
SEED = 0


# ---------------------------------------------------------------- clips
def units(root: Path = CLIPS) -> dict[str, dict[str, list[Path]]]:
    """{unit: {"normal": [...], "anomaly": [...]}} from the demo-clip layout (or the same layout under --clips)."""
    out: dict[str, dict[str, list[Path]]] = defaultdict(lambda: {"normal": [], "anomaly": []})
    for p in sorted(root.rglob("*.wav")):
        name = p.name
        m = re.match(r"(normal|anomaly)_id_(\d+)_", name)  # DCASE 2020
        if m:
            out[f"{p.parts[-3]}/id_{m.group(2)}"][m.group(1)].append(p)
            continue
        m = re.match(r"section_(\d+)_\w+?_(normal|anomaly)_", name)  # MIMII DUE / DCASE 2021+
        if m:
            mtype = p.parts[-3] if p.parent.name.endswith("test") else p.parent.name
            out[f"{mtype}/section_{m.group(1)}"][m.group(2)].append(p)
    return {u: v for u, v in out.items() if v["normal"] and v["anomaly"]}


def readings(path: Path) -> list[np.ndarray]:
    a = features.load(path)
    n = int(READ_S * SR)
    return [a[i : i + n] for i in range(0, len(a) - n + 1, n)]


# ---------------------------------------------------------------- noise (SYNTHETIC unless --noise)
def _power(x: np.ndarray) -> float:
    return float(np.mean(np.asarray(x, dtype=np.float64) ** 2) + 1e-20)


def pink(n: int, rng: np.random.Generator) -> np.ndarray:
    f = np.fft.rfftfreq(n, 1 / SR)
    spec = (rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f))) / np.sqrt(np.maximum(f, 20.0))
    x = np.fft.irfft(spec, n)
    return (x / np.sqrt(_power(x))).astype(np.float32)


def shed_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """SYNTHETIC steady shed noise: pink noise + 50 Hz mains hum and harmonics + a neighbour loom's beat."""
    t = np.arange(n) / SR
    hum = sum(np.sin(2 * np.pi * 50 * k * t + rng.uniform(0, 2 * np.pi)) / k for k in range(1, 7))
    beat = np.zeros(n)
    k = int(0.33 * SR * rng.uniform(0, 1))
    while k < n:  # ~3 beats a second, a little jitter, each a 15 ms decaying knock
        m = min(n - k, int(0.015 * SR))
        beat[k : k + m] += rng.standard_normal(m) * np.exp(-np.arange(m) / (0.004 * SR))
        k += int(SR / rng.uniform(2.7, 3.3))
    parts = [pink(n, rng), hum / np.sqrt(_power(hum)), beat / np.sqrt(_power(beat))]
    x = 1.0 * parts[0] + 0.5 * parts[1] + 0.7 * parts[2]
    return (x / np.sqrt(_power(x))).astype(np.float32)


def burst(kind: str, n: int, rng: np.random.Generator) -> np.ndarray:
    """SYNTHETIC burst placed somewhere in an n-sample reading, unit power over the burst itself."""
    out = np.zeros(n, dtype=np.float32)
    if kind == "start":  # a neighbour's machine starting: broadband, 1.0-2.0 s, ramps up
        m = int(rng.uniform(1.0, 2.0) * SR)
        x = pink(m, rng) * np.minimum(1.0, np.arange(m) / (0.2 * SR))
    elif kind == "horn":  # a horn or whistle: a tone and two harmonics, 0.5-1.5 s
        m = int(rng.uniform(0.5, 1.5) * SR)
        f0, tt = rng.uniform(400, 1500), np.arange(m) / SR
        x = sum(np.sin(2 * np.pi * f0 * h * tt) / h for h in (1, 2, 3))
    else:  # "clang": a dropped part, 0.3 s of ringing metal
        m = int(0.3 * SR)
        tt = np.arange(m) / SR
        x = sum(np.sin(2 * np.pi * f * tt) for f in rng.uniform(800, 4000, 4)) * np.exp(-tt / 0.08)
        x = x + 0.3 * rng.standard_normal(m) * np.exp(-tt / 0.02)
    x = np.asarray(x, dtype=np.float32)
    x = x / np.sqrt(_power(x))
    s = int(rng.integers(0, max(1, n - m)))
    out[s : s + m] = x[: n - s]
    return out


def noise_source(path: Path | None) -> Any:
    """A function (n, rng) -> unit-power steady noise: a random stretch of a real recording, or synthetic."""
    if path is None:
        return shed_noise
    rec = features.load(path)

    def real(n: int, rng: np.random.Generator) -> np.ndarray:
        s = int(rng.integers(0, max(1, len(rec) - n)))
        x = np.resize(rec[s : s + n], n)
        return (x / np.sqrt(_power(x))).astype(np.float32)

    return real


def mix(machine: np.ndarray, noise: np.ndarray, snr_db: float, ref: float) -> np.ndarray:
    """machine + unit-power noise at a FIXED level: ref (the machine's typical power) / noise power = snr_db.
    The shed does not get quieter when the machine does, so the level is fixed per machine, not per reading.
    """
    return (machine + noise * np.sqrt(ref / 10 ** (snr_db / 10))).astype(np.float32)


# ---------------------------------------------------------------- scoring
def rows(clips: list[np.ndarray], gate: bool) -> np.ndarray:
    out = np.full((len(clips), WIDTH), np.nan)
    for i, a in enumerate(clips):
        out[i, : summary.DIM] = summary.summarise(a, gate=gate)
    return out


def measure(model: MachineModel, normal: np.ndarray, faulty: np.ndarray) -> dict[str, Any]:
    rn, rf = model.risk(normal), model.risk(faulty)
    return {"false_alarm": float(np.mean(rn >= 1.0)), "caught": float(np.mean(rf >= 1.0)),
            "auc": scoring.auc([0] * len(rn) + [1] * len(rf), list(rn) + list(rf)),
            "n_normal": len(rn), "n_faulty": len(rf)}  # fmt: skip


def run_unit(unit: str, clips: dict[str, list[Path]], noise: Any, det: dict[str, Any]) -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    k = max(1, round(LEARN_SHARE * len(clips["normal"])))
    learn = [r for p in clips["normal"][:k] for r in readings(p)]
    test_n = [r for p in clips["normal"][k:] for r in readings(p)]
    test_f = [r for p in clips["anomaly"] for r in readings(p)]
    n = int(READ_S * SR)
    noise_for = {key: [noise(n, rng) for _ in range(len(v))] for key, v in
                 (("learn", learn), ("normal", test_n), ("faulty", test_f))}  # fmt: skip
    out: dict[str, Any] = {"readings": {"learn": len(learn), "normal": len(test_n), "faulty": len(test_f)}}
    ref = float(np.mean([_power(a) for a in learn]))  # the machine's typical power while learning

    def model_for(snr: float, gate: bool) -> MachineModel:
        x = rows([mix(a, z, snr, ref) for a, z in zip(learn, noise_for["learn"], strict=True)], gate)
        return MachineModel(det["names"], det["fusion"]).fit(x)

    clean = MachineModel(det["names"], det["fusion"]).fit(rows(learn, False))
    out["clean"] = measure(clean, rows(test_n, False), rows(test_f, False))
    out["steady"] = {}
    for snr in STEADY_SNR:
        m = model_for(snr, True)
        tn = [mix(a, z, snr, ref) for a, z in zip(test_n, noise_for["normal"], strict=True)]
        tf = [mix(a, z, snr, ref) for a, z in zip(test_f, noise_for["faulty"], strict=True)]
        out["steady"][f"{snr:+g}"] = measure(m, rows(tn, True), rows(tf, True))
    out["bursts"] = {}
    base_n = [mix(a, z, 0.0, ref) for a, z in zip(test_n, noise_for["normal"], strict=True)]
    base_f = [mix(a, z, 0.0, ref) for a, z in zip(test_f, noise_for["faulty"], strict=True)]
    for gate in (False, True):
        m = model_for(0.0, gate)
        g = "gate_on" if gate else "gate_off"
        out["bursts"][g] = {}
        for lvl in BURST_DB:
            for kind in BURST_KINDS:
                amp = np.sqrt(ref * 10 ** (lvl / 10))
                bn = [a + burst(kind, n, rng) * amp for a in base_n]
                bf = [a + burst(kind, n, rng) * amp for a in base_f]
                out["bursts"][g][f"{kind}{lvl:+g}"] = measure(m, rows(bn, gate), rows(bf, gate))
    return out


def pooled(per_unit: dict[str, Any], path: list[str]) -> dict[str, float]:
    """Reading-weighted mean of false_alarm / caught, and mean AUC, over units."""
    vals = []
    for u in per_unit.values():
        d = u
        for k in path:
            d = d[k]
        vals.append(d)
    nn, nf = sum(v["n_normal"] for v in vals), sum(v["n_faulty"] for v in vals)
    return {"false_alarm": round(sum(v["false_alarm"] * v["n_normal"] for v in vals) / max(nn, 1), 3),
            "caught": round(sum(v["caught"] * v["n_faulty"] for v in vals) / max(nf, 1), 3),
            "auc": round(float(np.nanmean([v["auc"] for v in vals])), 3), "n_normal": nn, "n_faulty": nf}  # fmt: skip


def summarise_run(per_unit: dict[str, Any]) -> dict[str, Any]:
    s: dict[str, Any] = {"clean": pooled(per_unit, ["clean"]), "steady": {}, "bursts": {}}
    for snr in STEADY_SNR:
        s["steady"][f"{snr:+g}"] = pooled(per_unit, ["steady", f"{snr:+g}"])
    for g in ("gate_off", "gate_on"):
        s["bursts"][g] = {}
        for lvl in BURST_DB:
            per_kind = [pooled(per_unit, ["bursts", g, f"{k}{lvl:+g}"]) for k in BURST_KINDS]
            s["bursts"][g][f"{lvl:+g}"] = {
                "false_alarm": round(float(np.mean([p["false_alarm"] for p in per_kind])), 3),
                "caught": round(float(np.mean([p["caught"] for p in per_kind])), 3),
                "by_kind": dict(zip(BURST_KINDS, per_kind, strict=True)),
            }
    return s


# ---------------------------------------------------------------- chart (plain SVG, no plotting library)
def chart(s: dict[str, Any], noise_label: str, path: Path = CHART) -> Path:
    w, h, pad, gap = 860, 360, 56, 70
    pw = (w - 2 * pad - gap) / 2
    ph = h - 2 * pad - 20

    def panel(
        x0: float, title: str, xs: list[str], series: list[tuple[str, str, list[float]]], xlab: str
    ) -> str:
        out = [f'<text x="{x0}" y="{pad - 22}" font-size="15" font-weight="600">{title}</text>']
        for v in (0, 0.25, 0.5, 0.75, 1.0):
            y = pad + ph * (1 - v)
            out.append(f'<line x1="{x0}" x2="{x0 + pw}" y1="{y}" y2="{y}" stroke="#e5e5e5"/>')
            out.append(
                f'<text x="{x0 - 8}" y="{y + 4}" font-size="11" text-anchor="end" fill="#666">{int(v * 100)}%</text>'
            )
        step = pw / max(len(xs) - 1, 1)
        for i, x in enumerate(xs):
            out.append(
                f'<text x="{x0 + i * step}" y="{pad + ph + 16}" font-size="11" text-anchor="middle" fill="#666">{x}</text>'
            )
        out.append(
            f'<text x="{x0 + pw / 2}" y="{pad + ph + 34}" font-size="11" text-anchor="middle" fill="#444">{xlab}</text>'
        )
        for j, (name, color, ys) in enumerate(series):
            pts = " ".join(f"{x0 + i * step:.1f},{pad + ph * (1 - y):.1f}" for i, y in enumerate(ys))
            out.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5"/>')
            out.extend(f'<circle cx="{x0 + i * step:.1f}" cy="{pad + ph * (1 - y):.1f}" r="3.5" fill="{color}"/>'
                       for i, y in enumerate(ys))  # fmt: skip
            out.append(
                f'<text x="{x0 + 8}" y="{pad + 14 + 15 * j}" font-size="12" fill="{color}">{name}</text>'
            )
        return "\n".join(out)

    snrs = [f"{v:+g}" for v in STEADY_SNR]
    lv = [f"{v:+g}" for v in BURST_DB]
    left = panel(pad, "Steady shed noise", [f"{x} dB" for x in snrs],
                 [("AUC: faulty vs normal (50% = guessing)", "#e8590c", [s["steady"][x]["auc"] for x in snrs]),
                  ("false alarms", "#555555", [s["steady"][x]["false_alarm"] for x in snrs])],
                 "machine louder than shed  →  shed louder than machine")  # fmt: skip
    right = panel(pad + pw + gap, "Noise bursts: false alarms", [f"{x} dB" for x in lv],
                  [("burst filter OFF", "#c92a2a", [s["bursts"]["gate_off"][x]["false_alarm"] for x in lv]),
                   ("burst filter ON", "#2b8a3e", [s["bursts"]["gate_on"][x]["false_alarm"] for x in lv])],
                  "burst louder than the machine by")  # fmt: skip
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="Arial, sans-serif">'
           f'<rect width="{w}" height="{h}" fill="#fff"/>{left}{right}'
           f'<text x="{pad}" y="{h - 8}" font-size="10.5" fill="#888">Single 5 s readings, real DCASE/MIMII machine '
           f'recordings. Shed noise: {noise_label}. Record: docs/runs/noise_*.json</text></svg>')  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--clips", type=Path, default=CLIPS, help="folder of DCASE-named wavs (default: demo clips)"
    )
    ap.add_argument("--noise", type=Path, default=None, help="a REAL shed recording for the steady noise")
    ap.add_argument("--max-units", type=int, default=0, help="only the first N machines (quick check)")
    args = ap.parse_args(argv)
    det = chosen()
    us = units(args.clips)
    if args.max_units:
        us = dict(list(us.items())[: args.max_units])
    noise = noise_source(args.noise)
    label = (
        f"REAL recording {args.noise.name}"
        if args.noise
        else "SYNTHETIC (pink noise + mains hum + loom beat)"
    )
    t0 = time.time()
    per_unit = {}
    for u, c in us.items():
        per_unit[u] = run_unit(u, c, noise, det)
        print(f"{u}: {per_unit[u]['readings']}", flush=True)
    s = summarise_run(per_unit)
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rec = {"run_id": run_id, "what": "shed-noise test (edge/noise_mix.py)", "noise": label,
           "bursts": "SYNTHETIC: a neighbour's machine starting (1-2 s), a horn (0.5-1.5 s), a dropped part (0.3 s)",
           "clips": str(args.clips.relative_to(ROOT) if args.clips.is_relative_to(ROOT) else args.clips),
           "detector": det, "reading_s": READ_S, "learn_share": LEARN_SHARE, "seed": SEED,
           "single_readings_only": True, "summary": s, "per_unit": per_unit,
           "seconds": round(time.time() - t0, 1)}  # fmt: skip
    RUNS.mkdir(parents=True, exist_ok=True)
    out = RUNS / f"noise_{run_id}.json"
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    chart(s, label)
    print(json.dumps(s, indent=1)[:3000])
    print(f"wrote {out.relative_to(ROOT)} and {CHART.relative_to(ROOT)}")
    return out


if __name__ == "__main__":
    main()
