"""Which machine made this sound? Blame the right machine in a loud shed.

    python -m edge.attribute      -> docs/runs/attribute_<UTC>.json + docs/media/attribute_chart.svg

The question a jury asks: a shed is 75-120 dB with many machines. When one sensor hears a change, how do we know
it is ITS machine and not the loom next to it, a generator or an open door?

Every machine has its own sensor (the owner's phone on the machine's sticker, or a contact sensor on the bearing
housing). A sound is always loudest at the sensor next to the machine that makes it and fades with distance at
the others. So Dhadkan never decides from one sensor. It compares the CHANGE (now versus each sensor's own learned
normal) at every sensor in the shed, band by band:

  1. Per frequency band, the change at each sensor = now minus that sensor's own learned normal, in power (not
     dB), so the same sound reaching two sensors can be compared directly.
  2. For a flagged machine m and every other sensor j: is m's change a scaled copy of j's change (same bands,
     same shape)? `match` fits change_m = g * change_j and says how much of m's change the copy explains.
  3. A good copy (MATCH_FIT) that is at least DOMINANT_DB WEAKER at m than at j: m's sensor is hearing j's sound.
     The alarm moves to j ("heard from"). A sound is always strongest next to its source.
     Good copies about as strong at SHARED_SHARE or more of the other sensors: the SHED (a generator, open
     doors, a whole line starting). Measure again.
     A good copy about as strong at one or two sensors: the source may be between them. Measure again.
     No other sensor changed this way: the sound starts at this machine. It keeps the alarm.

This changes WHO is blamed, and can only remove or move an alarm. It never raises one on its own: a machine is
only named when its own detector, or a flagged neighbour's sensor, points at it.

How well it works depends on ISOLATION: how much quieter the nearest neighbour is at a sensor than the sensor's own
machine. Contact sensors on metal give 25+ dB; a phone lying on the machine roughly 10-15 dB in a shed (an
assumption: measure it on site with `isolation`, which needs nothing but one machine switching on or off).

The evaluation is a SIMULATED shed built from REAL machine recordings (DCASE 2020 / MIMII DUE demo clips): 7
machines on a grid, each sensor hears its own machine plus every neighbour, faded with distance, plus diffuse
SYNTHETIC shed noise as loud as the machine. One machine has a real recorded fault. We count how often the faulty
machine is named, how often a HEALTHY machine is named (the wrong-machine error), with today's per-machine rule
and with attribution, at isolation 6, 10, 15 and 25 dB. Each case is 3 readings in a row: scored as a single
reading and with the live app's 2-of-3 rule.
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import noise_mix, summary
from .config import ROOT, RUNS, SR
from .detectors import WIDTH, MachineModel, chosen

S = summary.S
CHANGE_DB = 1.5  # a band "changed" at a sensor when it moved at least this far from that sensor's normal (dB)
SPREAD_K = 3.0  # ... and at least this many times the band's natural spread while learning (everyday wobble)
DOMINANT_DB = 6.0  # a sound is at least this much stronger at its own machine's sensor than at a neighbour's
MATCH_FIT = 0.5  # one sensor's change is a copy of another's when the scaled copy explains this share of it
SHARED_SHARE = 0.5  # this share of the other sensors changed the same way, about as strongly: the shed
CHART = ROOT / "docs" / "media" / "attribute_chart.svg"


# ---------------------------------------------------------------- the rule (used by the live app too)
def normal_bands(rows: np.ndarray) -> np.ndarray:
    """Learned normal per mel band from the learning readings (WIDTH rows): (2, bands) =
    [median mel_mean (log10 power), natural spread of the band's power (robust sd, power units)]."""
    mel = np.asarray(rows, dtype=float)[:, S.mel_mean]
    p = 10.0**mel
    sd = 1.4826 * np.median(np.abs(p - np.median(p, axis=0)), axis=0)
    return np.vstack([np.median(mel, axis=0), sd])


def change(now: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Signed change in POWER per band: now (mel_mean, log10 power) minus the learned normal."""
    return 10.0 ** np.asarray(now, dtype=float) - 10.0 ** np.asarray(normal, dtype=float)[0]


def _changed(now: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Bands that really changed: at least CHANGE_DB, and SPREAD_K times the band's natural spread."""
    n = np.asarray(normal, dtype=float)
    db = np.abs(10.0 * (np.asarray(now, dtype=float) - n[0]))
    return (db >= CHANGE_DB) & (np.abs(change(now, n)) >= SPREAD_K * n[1])


def match(m: str, j: str, now: dict[str, np.ndarray], normal: dict[str, np.ndarray]) -> tuple[float, float]:
    """Is machine m's change a scaled copy of machine j's change? Fit change_m = g * change_j (power, g >= 0) over
    the bands that really changed at either sensor; a band that did not really change at j counts as 0 there, so
    j's everyday wobble is never mistaken for a copy. Returns (g, fit): fit = share of m's change the copy
    explains (0-1). g well below 1: m's sensor hears j's sound, weaker. Well above 1: j's sensor hears m's."""
    hm, hj = _changed(now[m], normal[m]), _changed(now[j], normal[j])
    use = hm | hj
    if not hm.any() or not (hm & hj).any():
        return 0.0, 0.0
    cm = change(now[m], normal[m])[use]
    cj = np.where(hj, change(now[j], normal[j]), 0.0)[use]
    den = float(cj @ cj)
    g = max(float(cm @ cj) / den, 0.0)
    res = float(np.sum((cm - g * cj) ** 2))
    return g, max(0.0, 1.0 - res / max(float(cm @ cm), 1e-30))


def verdict(m: str, now: dict[str, np.ndarray], normal: dict[str, np.ndarray]) -> dict[str, Any]:
    """Whose sound is the change at machine m's sensor? {"verdict", "from", "why", "matches"}.
    verdict: "own" (it starts at m), "from" (it is machine `from`'s sound), "shed" or "unsure" (measure again).
    now / normal: {machine: mel_mean} for every sensor in the shed with a reading at about the same time."""
    ratio = 10 ** (DOMINANT_DB / 10)
    others = [j for j in now if j != m]
    if not others:  # one sensor alone cannot compare: keep today's behaviour
        return {"verdict": "own", "from": m, "why": "only sensor in the shed", "matches": {}}
    good = {j: gf for j in others if (gf := match(m, j, now, normal))[1] >= MATCH_FIT}
    heard = {j: gf for j, gf in good.items() if gf[0] <= 1 / ratio}  # m hears j: j's change is much stronger
    level = {j: gf for j, gf in good.items() if 1 / ratio < gf[0] < ratio}  # about as strong at j as at m
    matches = {
        j: {"g_db": round(10 * np.log10(max(g, 1e-9)), 1), "fit": round(f, 2)} for j, (g, f) in good.items()
    }
    if heard:
        src = max(heard, key=lambda j: heard[j][1])
        g, f = heard[src]
        return {"verdict": "from", "from": src, "matches": matches,
                "why": f"the change here is a copy of the change at {src}'s sensor ({f:.0%} match), "
                       f"{-10 * np.log10(max(g, 1e-9)):.0f} dB weaker: it is {src}'s sound reaching this one"}  # fmt: skip
    if len(others) >= 2 and len(level) / len(others) >= SHARED_SHARE:
        return {"verdict": "shed", "from": "shed", "matches": matches,
                "why": f"{len(level)} of {len(others)} other sensors changed the same way, about as strongly: the shed"}  # fmt: skip
    if level:
        return {"verdict": "unsure", "from": None, "matches": matches,
                "why": f"{', '.join(sorted(level))} changed the same way about as strongly: the source may be "
                       "between them; measure again"}  # fmt: skip
    return {
        "verdict": "own",
        "from": m,
        "matches": matches,
        "why": f"no other sensor changed this way at {DOMINANT_DB:g} dB or more: the sound starts at this machine",
    }


def attribute(
    now: dict[str, np.ndarray], normal: dict[str, np.ndarray], flagged: list[str]
) -> dict[str, Any]:
    """Verdict for every flagged machine, plus "named": the machine each alarm goes to (None = measure again).
    An alarm moves to machine j only when j's own sensor says the sound starts there (j's verdict "own"),
    whether or not j's own detector flagged it."""
    out = {m: verdict(m, now, normal) for m in flagged if m in now}
    for m, r in out.items():
        r["named"] = m if r["verdict"] == "own" else None
        if r["verdict"] == "from":
            j = r["from"]
            vj = out[j] if j in out else verdict(j, now, normal)
            r["named"] = j if vj["verdict"] == "own" else None
    return out


def blamed(result: dict[str, Any]) -> set[str]:
    """Machines Dhadkan names after attribution."""
    return {r["named"] for r in result.values() if r.get("named")}


def isolation(step_db: dict[str, float], source: str) -> dict[str, float]:
    """Measure isolation on site, no tools: when `source` switches on (or off), every sensor's level steps.
    step_db: {machine: loudness after minus before at its sensor, dB}. Returns {machine: isolation dB}: how much
    weaker `source`'s sound is at that machine's sensor than at its own. Needs the source's step >= 3 dB."""
    s = step_db[source]
    if s < 3.0:
        raise ValueError("the source's own step is too small to measure isolation")
    added_src = 10 ** (s / 10) - 1  # power the source added, in units of the sensor's level before
    out = {}
    for m, d in step_db.items():
        if m == source:
            continue
        added = max(10 ** (d / 10) - 1, 1e-6)
        out[m] = round(10 * np.log10(added_src / added), 1)
    return out


# ---------------------------------------------------------------- the simulated shed (evaluation only)
SPACING_M = 3.0  # machines on a 2 x 4 grid, this far apart
GRID = (2, 4)
ISOLATIONS = (
    6.0,
    10.0,
    15.0,
    25.0,
)  # dB: nearest neighbour this much quieter at a sensor than its own machine
REVERB_EXTRA_DB = 8.0  # farther machines fade 6 dB per doubling of distance, but never below isolation + this
SHED_SNR_DB = 0.0  # diffuse shed noise as loud as the machine at its own sensor
LEVEL_SPREAD_DB = 4.0  # machines differ in loudness by up to +-this
SENSOR_GAIN_DB = 2.0  # and sensors (phones) in gain by up to +-this
LOUD_FAULT_DB = (
    6.0  # the "louder fault" case: the faulty machine's reading 6 dB louder (a worn part rattling)
)
N_HEALTHY = 60  # healthy-shed trials
N_SHED_EVENT = (
    60  # healthy machines + a shed-wide event (generator running, doors open) for the whole reading
)
SEED = 0


def gains(n: int, iso_db: float) -> np.ndarray:
    """(n, n) power gain from machine j to sensor i, own machine = 1."""
    pos = np.array([(r, c) for r in range(GRID[0]) for c in range(GRID[1])][:n], dtype=float) * SPACING_M
    d = np.linalg.norm(pos[:, None, :] - pos[None, :, :], axis=-1)
    db = -iso_db - 20 * np.log10(np.maximum(d, SPACING_M) / SPACING_M)
    db = np.maximum(db, -(iso_db + REVERB_EXTRA_DB))
    np.fill_diagonal(db, 0.0)
    return 10 ** (db / 10)


def _event(n: int, rng: np.random.Generator) -> np.ndarray:
    """SYNTHETIC shed-wide event: a generator's low drone + broadband rumble, unit power."""
    t = np.arange(n) / SR
    f0 = rng.uniform(25, 30)  # 1500-1800 rpm diesel set
    x = sum(np.sin(2 * np.pi * f0 * k * t + rng.uniform(0, 6.3)) / k for k in range(1, 9))
    x = x / np.sqrt(np.mean(x**2)) + noise_mix.pink(n, rng)
    return (x / np.sqrt(np.mean(x**2))).astype(np.float32)


class Shed:
    """7 real machines in a simulated shed. Each sensor learns its normal from its own mix, like the live app."""

    def __init__(
        self, us: dict[str, dict[str, list[Path]]], iso_db: float, det: dict[str, Any], seed: int = SEED
    ) -> None:
        self.ids = list(us)
        self.rng = np.random.default_rng(seed)
        n = len(self.ids)
        self.g = gains(n, iso_db)
        self.level = 10 ** (self.rng.uniform(-LEVEL_SPREAD_DB, LEVEL_SPREAD_DB, n) / 10)
        self.sens = 10 ** (self.rng.uniform(-SENSOR_GAIN_DB, SENSOR_GAIN_DB, n) / 10)
        self.pool: dict[str, dict[str, list[np.ndarray]]] = {}
        for m, c in us.items():
            k = max(1, round(noise_mix.LEARN_SHARE * len(c["normal"])))
            learn = [r for p in c["normal"][:k] for r in noise_mix.readings(p)]
            ref = float(np.mean([np.mean(a.astype(np.float64) ** 2) for a in learn]))
            scale = 1 / np.sqrt(ref)  # every machine at unit power, then its own level
            self.pool[m] = {"learn": [a * scale for a in learn],
                            "normal": [a * scale for p in c["normal"][k:] for a in noise_mix.readings(p)],
                            "anomaly": [a * scale for p in c["anomaly"] for a in noise_mix.readings(p)]}  # fmt: skip
        self.gate = {m: summary.gate_for(m.split("/")[0]) for m in self.ids}
        self.models: dict[str, MachineModel] = {}
        self.normal: dict[str, np.ndarray] = {}
        for i, m in enumerate(self.ids):
            rows = np.vstack([self._row(i, self._sources("learn")) for _ in self.pool[m]["learn"]])
            self.models[m] = MachineModel(det["names"], det["fusion"]).fit(rows)
            self.normal[m] = normal_bands(rows)

    def _sources(self, part: str, faulty: int | None = None, loud_db: float = 0.0) -> list[np.ndarray]:
        out = []
        for j, m in enumerate(self.ids):
            if j == faulty:
                a = self.pool[m]["anomaly"][self.rng.integers(len(self.pool[m]["anomaly"]))] * 10 ** (
                    loud_db / 20
                )
            else:
                p = self.pool[m][part] or self.pool[m]["learn"]
                a = p[self.rng.integers(len(p))]
            out.append(a * np.sqrt(self.level[j]))
        return out

    def _row(self, i: int, src: list[np.ndarray], event: np.ndarray | None = None) -> np.ndarray:
        n = len(src[0])
        x = sum(src[j] * np.sqrt(self.g[i, j]) for j in range(len(src)))
        x = x + noise_mix.shed_noise(n, self.rng) * np.sqrt(self.level[i] / 10 ** (SHED_SNR_DB / 10))
        if event is not None:
            x = x + event
        row = np.full(WIDTH, np.nan)
        row[: summary.DIM] = summary.summarise(
            (x * np.sqrt(self.sens[i]) * 0.05).astype(np.float32), self.gate[self.ids[i]]
        )
        return row

    def trial(
        self, faulty: int | None, loud_db: float = 0.0, event_db: float | None = None
    ) -> dict[str, Any]:
        src = self._sources("normal", faulty, loud_db)
        ev = None
        if event_db is not None:  # diffuse: about the same level at every sensor (+-1.5 dB)
            e = _event(len(src[0]), self.rng) * np.sqrt(float(np.mean(self.level)) * 10 ** (event_db / 10))
            ev = [e * 10 ** (self.rng.uniform(-1.5, 1.5) / 20) for _ in self.ids]
        rows = {m: self._row(i, src, None if ev is None else ev[i]) for i, m in enumerate(self.ids)}
        flagged = [m for m in self.ids if float(self.models[m].risk(rows[m][None, :])[0]) >= 1.0]
        res = attribute({m: r[S.mel_mean] for m, r in rows.items()}, self.normal, flagged)
        return {
            "flagged": flagged,
            "blamed": sorted(blamed(res)),
            "verdicts": {m: r["verdict"] for m, r in res.items()},
        }


def confirmed(trials: list[dict[str, Any]], key: str) -> list[str]:
    """Machines named in at least 2 of 3 readings in a row (the live app's 2-of-3 rule)."""
    from collections import Counter

    c = Counter(m for t in trials for m in t[key])
    return sorted(m for m, n in c.items() if n >= 2)


def score(named: list[list[str]], faulty: list[str | None]) -> dict[str, Any]:
    right = wrong = n_f = any_named = 0
    for got, k in zip(named, faulty, strict=True):
        g = set(got)
        if k is None:
            any_named += bool(g)
            continue
        n_f += 1
        right += k in g
        wrong += bool(g - {k})
    n_h = len(named) - n_f
    return {"right_machine": round(right / n_f, 3) if n_f else None,
            "wrong_machine": round(wrong / n_f, 3) if n_f else None,
            "healthy_named": round(any_named / n_h, 3) if n_h else None, "n_fault": n_f, "n_healthy": n_h}  # fmt: skip


def run_iso(us: dict[str, Any], iso: float, det: dict[str, Any]) -> dict[str, Any]:
    """Each case: 3 readings in a row. "single" scores the first reading alone, "two_of_three" the 2-of-3 rule."""
    shed = Shed(us, iso, det)
    out: dict[str, Any] = {}
    cases: list[tuple[str, list[tuple[int | None, float, float | None]]]] = [
        ("fault", [(k, 0.0, None) for k, m in enumerate(shed.ids) for _ in shed.pool[m]["anomaly"]]),
        (
            "louder_fault",
            [(k, LOUD_FAULT_DB, None) for k, m in enumerate(shed.ids) for _ in shed.pool[m]["anomaly"]],
        ),
        ("healthy", [(None, 0.0, None)] * N_HEALTHY),
        ("shed_event", [(None, 0.0, 6.0)] * N_SHED_EVENT),
    ]
    for name, spec in cases:
        runs = [[shed.trial(k, loud, ev) for _ in range(3)] for k, loud, ev in spec]
        fk = [None if k is None else shed.ids[k] for k, _, _ in spec]
        out[name] = {
            "single": {"before": score([r[0]["flagged"] for r in runs], fk),
                       "after": score([r[0]["blamed"] for r in runs], fk)},
            "two_of_three": {"before": score([confirmed(r, "flagged") for r in runs], fk),
                             "after": score([confirmed(r, "blamed") for r in runs], fk)},
        }  # fmt: skip
    return out


def chart(res: dict[str, Any], path: Path = CHART) -> Path:
    """Bars: wrong-machine rate (louder fault) and healthy-shed alarms, before / after, per isolation."""
    w, h, pad = 860, 340, 56
    isos = list(res)
    groups = [("Loud fault: right machine named", "louder_fault", "right_machine"),
              ("Loud fault: a HEALTHY one named", "louder_fault", "wrong_machine"),
              ("Shed event: any machine named", "shed_event", "healthy_named")]  # fmt: skip
    gw = (w - 2 * pad) / len(groups)
    ph = h - 2 * pad - 30
    out = []
    for gi, (title, case, key) in enumerate(groups):
        x0 = pad + gi * gw
        out.append(f'<text x="{x0}" y="{pad - 24}" font-size="14" font-weight="600">{title}</text>')
        for v in (0, 0.5, 1.0):
            y = pad + ph * (1 - v)
            out.append(f'<line x1="{x0}" x2="{x0 + gw - 24}" y1="{y}" y2="{y}" stroke="#e5e5e5"/>')
            out.append(
                f'<text x="{x0 - 6}" y="{y + 4}" font-size="10" text-anchor="end" fill="#666">{int(v * 100)}%</text>'
            )
        bw = (gw - 30) / len(isos) / 2.4
        for ii, iso in enumerate(isos):
            for si, (when, color) in enumerate((("before", "#adb5bd"), ("after", "#e8590c"))):
                v = res[iso][case]["two_of_three"][when][key] or 0.0
                x = x0 + ii * (gw - 30) / len(isos) + si * (bw + 2)
                out.append(
                    f'<rect x="{x:.1f}" y="{pad + ph * (1 - v):.1f}" width="{bw:.1f}" height="{ph * v:.1f}" fill="{color}"/>'
                )
            out.append(f'<text x="{x0 + ii * (gw - 30) / len(isos) + bw:.1f}" y="{pad + ph + 14}" font-size="10" '
                       f'text-anchor="middle" fill="#444">{iso} dB</text>')  # fmt: skip
    out.append(
        f'<text x="{pad}" y="{h - 30}" font-size="11" fill="#444">grey = each machine judged alone (before) · '
        "orange = with attribution · x axis = isolation (how much quieter the nearest neighbour is at a sensor)</text>"
    )
    out.append(
        f'<text x="{pad}" y="{h - 12}" font-size="10" fill="#888">SIMULATED 7-machine shed from REAL DCASE/MIMII '
        "recordings, SYNTHETIC shed noise and events. 2-of-3 rule applied. Record: docs/runs/attribute_*.json</text>"
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="Arial, sans-serif">'
        f'<rect width="{w}" height="{h}" fill="#fff"/>{"".join(out)}</svg>'
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iso", type=float, nargs="*", default=list(ISOLATIONS), help="isolation levels (dB)")
    args = ap.parse_args(argv)
    det = chosen()
    us = noise_mix.units()
    t0 = time.time()
    res = {}
    for iso in args.iso:
        res[f"{iso:g}"] = run_iso(us, iso, det)
        print(f"isolation {iso:g} dB: {json.dumps(res[f'{iso:g}'])}", flush=True)
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rec = {"run_id": run_id, "what": "which-machine test (edge/attribute.py)",
           "shed": f"SIMULATED: {len(us)} real machines on a {GRID[0]}x{GRID[1]} grid, {SPACING_M:g} m apart",
           "machines": list(us), "shed_noise": f"SYNTHETIC diffuse, {SHED_SNR_DB:+g} dB vs the machine at its sensor",
           "shed_event": "SYNTHETIC generator drone + rumble, +6 dB, about equal at every sensor",
           "rule": {"change_db": CHANGE_DB, "dominant_db": DOMINANT_DB, "shared_share": SHARED_SHARE,
                    "match_fit": MATCH_FIT},
           "detector": det, "readings": "3 in a row per case; single and 2-of-3 reported", "seed": SEED, "louder_fault_db": LOUD_FAULT_DB,
           "results": res, "seconds": round(time.time() - t0, 1)}  # fmt: skip
    RUNS.mkdir(parents=True, exist_ok=True)
    out = RUNS / f"attribute_{run_id}.json"
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    chart(res)
    print(f"wrote {out.relative_to(ROOT)} and {CHART.relative_to(ROOT)}")
    return out


if __name__ == "__main__":
    main()
