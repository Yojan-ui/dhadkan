"""Which machine made this sound? Blame the right machine in a loud shed.

    python -m edge.attribute      -> docs/runs/attribute_<UTC>.json + docs/media/attribute_chart.svg

The question a jury asks: a shed is 75-120 dB with many machines. When one sensor hears a change, how do we know
it is ITS machine and not the loom next to it, a generator or an open door?

Every machine has its own sensor (the owner's phone on the machine's sticker, or a contact sensor on the bearing
housing). A sound is always strongest at the sensor next to the machine that makes it and fades with distance at
the others. So Dhadkan never decides from one sensor. It compares the CHANGE (now versus each sensor's own learned
normal) at every sensor in the shed:

  1. Per frequency band, the change at each sensor = now minus that sensor's own learned normal, in power (not
     dB), so the same sound reaching two sensors can be compared directly. A band counts only when it moved
     change_db and spread_k times its everyday wobble while learning.
  2. For a flagged machine m, `match` asks of every other sensor j: is m's change a scaled copy of j's change
     (same bands, same shape)? It fits change_m = g * change_j and reports how much of m's change the copy
     explains. The sensors whose change is a good copy (match_fit) heard the same sound.
  3. LOUDEST COPY WINS. The sound comes from the sensor where it is strongest, if it is at least margin_db
     stronger there than at the next sensor. That machine is the source: m itself ("own", it keeps the alarm)
     or another machine j ("from": the alarm moves to j, but only if j's own check agrees the sound starts
     there). If shared_share or more of the other sensors heard it, all within shed_spread_db of each other: the
     SHED (generator, open doors, a whole line starting). No machine named, measure again. If the two strongest
     copies are within margin_db: the source may be between them. Measure again.

This changes WHO is blamed, and can only remove or move an alarm. It never raises one on its own.

How well it works depends on ISOLATION: how much quieter a neighbour 3 m away is at a sensor than the sensor's own
machine. Contact sensors on metal give 25+ dB; a phone lying on the machine roughly 10-15 dB in a shed (an
assumption: measure it on site with `isolation`, which needs nothing but one machine switching on or off).

Evaluation (main): a SIMULATED shed built from REAL machine recordings (DCASE 2020 / MIMII DUE demo clips). Each
sensor hears its own machine plus every neighbour, faded with distance, plus diffuse SYNTHETIC shed noise as loud
as the machine. One machine plays a real recorded fault. The rule's 3 cut-offs are TUNED on one shed (2 x 4 grid,
seed 0). Two more sheds (seeds 1, 2) were looked at while the rule was being written, so they are not a clean
test. The headline is three FRESH sheds (seeds 3, 4, 5: random layouts, other machine levels, sensor gains, noise
and fault draws), first simulated after the rule was frozen. All sheds draw from the same recordings. Each case is 3 readings in a row, scored with the
live app's 2-of-3 rule. Before = each machine judged alone (today). After = with attribution.
"""

import argparse
import itertools
import json
import pickle
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from . import noise_mix, summary
from .config import ROOT, RUNS, SR
from .detectors import WIDTH, MachineModel, chosen

S = summary.S
MIN_BANDS = 3  # fewer really-changed bands than this at a sensor: compare on the other sensor's changed bands
CHART = ROOT / "docs" / "media" / "attribute_chart.svg"


@dataclass(frozen=True)
class Rule:
    change_db: float = (
        1.5  # a band "changed" at a sensor when it moved at least this far from its normal (dB)
    )
    spread_k: float = 3.0  # ... and at least this many times the band's everyday wobble while learning
    match_fit: float = (
        0.5  # one sensor's change is a copy of another's when the scaled copy explains this share
    )
    margin_db: float = (
        3.0  # the source's copy must be at least this much stronger than the next-strongest copy
    )
    shared_share: float = 0.5  # this share of the other sensors heard it, about equally: the shed
    shed_spread_db: float = 6.0  # "about equally": all copies within this range


# What the live app uses: the pick of the tuning run below (docs/runs/attribute_*.json "picked").
RULE = Rule(spread_k=6.0, match_fit=0.3, margin_db=4.0)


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


def changed(now: np.ndarray, normal: np.ndarray, rule: Rule = RULE) -> np.ndarray:
    """Bands that really changed: at least change_db, and spread_k times the band's everyday wobble."""
    n = np.asarray(normal, dtype=float)
    db = np.abs(10.0 * (np.asarray(now, dtype=float) - n[0]))
    return (db >= rule.change_db) & (np.abs(change(now, n)) >= rule.spread_k * n[1])


def match(m: str, j: str, now: dict[str, np.ndarray], normal: dict[str, np.ndarray],
          rule: Rule = RULE) -> tuple[float, float]:  # fmt: skip
    """Is machine m's change a scaled copy of machine j's change? Fit change_m = g * change_j (power, g >= 0) over
    the bands that really changed at either sensor; a band that did not really change at j counts as 0 there, so
    j's everyday wobble is never mistaken for a copy. When m itself moved only a little, everywhere (fewer than
    MIN_BANDS really changed: a quiet copy of a loud sound), j's changed bands decide. Returns (g, fit): fit =
    share of m's change the copy explains (0-1). g below 1: the sound is stronger at j's sensor. Above 1:
    stronger at m's."""
    hm, hj = changed(now[m], normal[m], rule), changed(now[j], normal[j], rule)
    if hm.sum() < MIN_BANDS:
        use = hj
    else:
        use = hm | hj
        if not (hm & hj).any():
            return 0.0, 0.0
    if not use.any():
        return 0.0, 0.0
    cm = change(now[m], normal[m])[use]
    cj = np.where(hj, change(now[j], normal[j]), 0.0)[use]
    den = float(cj @ cj)
    if den <= 0:
        return 0.0, 0.0
    g = max(float(cm @ cj) / den, 0.0)
    res = float(np.sum((cm - g * cj) ** 2))
    return g, max(0.0, 1.0 - res / max(float(cm @ cm), 1e-30))


def verdict(
    m: str, now: dict[str, np.ndarray], normal: dict[str, np.ndarray], rule: Rule = RULE
) -> dict[str, Any]:
    """Whose sound is the change at machine m's sensor? {"verdict", "from", "why", "copies"}.
    verdict: "own" (it starts at m), "from" (it is machine `from`'s sound), "shed" or "unsure" (measure again).
    copies: {sensor: dB of its copy of this change, relative to m's own sensor}.
    now / normal: {machine: mel_mean} / normal_bands for every sensor in the shed with a reading at about the
    same time."""
    others = [j for j in now if j != m]
    if not others:  # one sensor alone cannot compare: keep today's behaviour
        return {"verdict": "own", "from": m, "why": "only sensor in the shed", "copies": {}}
    copies = {m: 0.0}
    for j in others:
        g, f = match(m, j, now, normal, rule)
        if f >= rule.match_fit and g > 0:
            copies[j] = round(-10.0 * float(np.log10(g)), 1)  # + = stronger at j than at m
    ranked = sorted(copies, key=lambda k: -copies[k])
    heard = len(copies) - 1
    spread = copies[ranked[0]] - copies[ranked[-1]]
    if len(others) >= 2 and heard / len(others) >= rule.shared_share and spread <= rule.shed_spread_db:
        return {"verdict": "shed", "from": "shed", "copies": copies,
                "why": f"{heard} of {len(others)} other sensors heard the same change, all within "
                       f"{spread:.0f} dB: the shed (generator, doors, a line starting), not one machine"}  # fmt: skip
    top = ranked[0]
    gap = copies[top] - copies[ranked[1]] if len(ranked) > 1 else float("inf")
    if gap < rule.margin_db:
        return {"verdict": "unsure", "from": None, "copies": copies,
                "why": f"the same change is about as strong at {ranked[0]} and {ranked[1]} ({gap:.0f} dB apart): "
                       "the source may be between them; measure again"}  # fmt: skip
    if top == m:
        why = ("no other sensor heard this change: it starts at this machine" if heard == 0 else
               f"strongest here, {gap:.0f} dB above the next sensor that heard it: it starts at this machine")  # fmt: skip
        return {"verdict": "own", "from": m, "copies": copies, "why": why}
    return {"verdict": "from", "from": top, "copies": copies,
            "why": f"the same change is {copies[top]:.0f} dB stronger at {top}'s sensor: it is {top}'s sound "
                   "reaching this one"}  # fmt: skip


def attribute(now: dict[str, np.ndarray], normal: dict[str, np.ndarray], flagged: list[str],
              rule: Rule = RULE) -> dict[str, Any]:  # fmt: skip
    """Verdict for every flagged machine, plus "named": the machine each alarm goes to (None = measure again).
    An alarm moves to machine j only when j's own check says the sound starts there (j's verdict "own"),
    whether or not j's own detector flagged it."""
    out = {m: verdict(m, now, normal, rule) for m in flagged if m in now}
    for m, r in out.items():
        r["named"] = r["from"] if r["verdict"] == "own" else None
        if r["verdict"] == "unsure" and len(out) == 1:
            # the only machine its own detector flags, and no clear louder source elsewhere: nobody else can be
            # blamed by mistake, so it keeps its alarm (the 2-of-3 rule still applies)
            r["named"] = m
        if r["verdict"] == "from":
            j = r["from"]
            vj = out[j] if j in out else verdict(j, now, normal, rule)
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
REF_M = 3.0  # isolation is defined for a neighbour this far away
ISOLATIONS = (
    6.0,
    10.0,
    15.0,
    25.0,
)  # dB: a neighbour at REF_M this much quieter at a sensor than its own machine
REVERB_EXTRA_DB = 8.0  # farther machines fade 6 dB per doubling of distance, but never below isolation + this
SHED_SNR_DB = 0.0  # diffuse shed noise as loud as the machine at its own sensor
LEVEL_SPREAD_DB = 4.0  # machines differ in loudness by up to +-this
SENSOR_GAIN_DB = 2.0  # and sensors (phones) in gain by up to +-this
LOUD_FAULT_DB = 6.0  # the "louder fault" case: the faulty machine 6 dB louder (a worn part rattling)
N_HEALTHY = 40  # healthy-shed cases
N_SHED_EVENT = 40  # healthy machines + a shed-wide event (generator) for the whole reading
TUNE = ("grid", 0)  # (layout, seed) the cut-offs are tuned on
CHECKED = (("random", 1), ("random", 2))  # not tuned on, but looked at while the rule was being written
FRESH = (
    ("random", 3),
    ("random", 4),
    ("random", 5),
)  # first simulated after the rule was frozen: the headline
GRID_SEARCH = {
    "spread_k": (2.0, 3.0, 4.0, 5.0, 6.0),
    "match_fit": (0.3, 0.4, 0.5, 0.6),
    "margin_db": (2.0, 3.0, 4.0, 5.0, 6.0),
}


def positions(n: int, layout: str, rng: np.random.Generator) -> np.ndarray:
    """Machine positions (m): a 2 x 4 grid 3 m apart, or random in a 15 x 9 m shed, at least 2 m apart."""
    if layout == "grid":
        return np.array([(r, c) for r in range(2) for c in range(4)][:n], dtype=float) * REF_M
    pts: list[np.ndarray] = []
    while len(pts) < n:
        p = rng.uniform([0, 0], [15, 9])
        if all(np.linalg.norm(p - q) >= 2.0 for q in pts):
            pts.append(p)
    return np.array(pts)


def gains(pos: np.ndarray, iso_db: float) -> np.ndarray:
    """(n, n) power gain from machine j to sensor i, own machine = 1. 6 dB per doubling of distance from REF_M
    (a neighbour closer than REF_M is louder than the isolation says), floor at iso + REVERB_EXTRA_DB."""
    d = np.linalg.norm(pos[:, None, :] - pos[None, :, :], axis=-1)
    db = -iso_db - 20 * np.log10(np.maximum(d, 1.5) / REF_M)
    db = np.clip(db, -(iso_db + REVERB_EXTRA_DB), -1.0)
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
    """Real machines in a simulated shed. Each sensor learns its normal from its own mix, like the live app."""

    def __init__(self, us: dict[str, dict[str, list[Path]]], iso_db: float, det: dict[str, Any],
                 layout: str = "grid", seed: int = 0) -> None:  # fmt: skip
        self.ids = list(us)
        self.rng = np.random.default_rng(seed)
        n = len(self.ids)
        self.g = gains(positions(n, layout, self.rng), iso_db)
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
                p = self.pool[m]["anomaly"]
                a = p[self.rng.integers(len(p))] * 10 ** (loud_db / 20)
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
        a = (x * np.sqrt(self.sens[i]) * 0.05).astype(np.float32)
        row[: summary.DIM] = summary.summarise(a, self.gate[self.ids[i]])
        return row

    def reading(
        self, faulty: int | None, loud_db: float = 0.0, event_db: float | None = None
    ) -> dict[str, Any]:
        """One reading at every sensor: {"now": {machine: mel_mean}, "flagged": [machines its own detector flags]}."""
        src = self._sources("normal", faulty, loud_db)
        ev = None
        if event_db is not None:  # diffuse: about the same level at every sensor (+-1.5 dB)
            e = _event(len(src[0]), self.rng) * np.sqrt(float(np.mean(self.level)) * 10 ** (event_db / 10))
            ev = [e * 10 ** (self.rng.uniform(-1.5, 1.5) / 20) for _ in self.ids]
        rows = {m: self._row(i, src, None if ev is None else ev[i]) for i, m in enumerate(self.ids)}
        flagged = [m for m in self.ids if float(self.models[m].risk(rows[m][None, :])[0]) >= 1.0]
        return {"now": {m: r[S.mel_mean] for m, r in rows.items()}, "flagged": flagged}


def make_dataset(args: tuple[float, str, int]) -> dict[str, Any]:
    """All readings for one shed: (isolation, layout, seed). Cases of 3 readings in a row. Cached in RUNS/cache."""
    iso, layout, seed = args
    cache = RUNS / "cache" / f"attribute_{iso:g}_{layout}_{seed}.pkl"
    if cache.exists():
        with cache.open("rb") as f:
            return pickle.load(f)  # our own cache file
    us = noise_mix.units()
    shed = Shed(us, iso, chosen(), layout, seed)
    cases: dict[str, list[dict[str, Any]]] = {}
    for name, loud in (("fault", 0.0), ("louder_fault", LOUD_FAULT_DB)):
        cases[name] = [{"faulty": m, "readings": [shed.reading(k, loud) for _ in range(3)]}
                       for k, m in enumerate(shed.ids) for _ in shed.pool[m]["anomaly"]]  # fmt: skip
    cases["healthy"] = [{"faulty": None, "readings": [shed.reading(None) for _ in range(3)]}
                        for _ in range(N_HEALTHY)]  # fmt: skip
    cases["shed_event"] = [{"faulty": None, "readings": [shed.reading(None, event_db=6.0) for _ in range(3)]}
                           for _ in range(N_SHED_EVENT)]  # fmt: skip
    out = {"iso": iso, "layout": layout, "seed": seed, "normal": shed.normal, "cases": cases}
    cache.parent.mkdir(parents=True, exist_ok=True)
    with cache.open("wb") as f:
        pickle.dump(out, f)
    print(f"shed done: isolation {iso:g} dB, {layout}, seed {seed}", flush=True)
    return out


def two_of_three(named: list[set[str]]) -> set[str]:
    c = Counter(m for s in named for m in s)
    return {m for m, n in c.items() if n >= 2}


def score_case(ds: dict[str, Any], cases: list[dict[str, Any]], rule: Rule) -> dict[str, Any]:
    """Before (each machine alone) and after (attribution), 2-of-3 rule."""
    tally: dict[str, Counter[str]] = {w: Counter() for w in ("before", "after")}
    for c in cases:
        before = two_of_three([set(r["flagged"]) for r in c["readings"]])
        after = two_of_three(
            [blamed(attribute(r["now"], ds["normal"], r["flagged"], rule)) for r in c["readings"]]
        )
        for w, got in (("before", before), ("after", after)):
            k = c["faulty"]
            t = tally[w]
            t["n"] += 1
            if k is None:
                t["named"] += bool(got)
            else:
                t["right"] += k in got
                t["wrong"] += bool(got - {k})
    out = {}
    for w, t in tally.items():
        n = max(t["n"], 1)
        out[w] = {"right_machine": round(t["right"] / n, 3), "wrong_machine": round(t["wrong"] / n, 3),
                  "any_named": round(t["named"] / n, 3), "n": t["n"]}  # fmt: skip
    return out


def score(datasets: list[dict[str, Any]], rule: Rule) -> dict[str, Any]:
    """Per isolation, pooled over the given sheds."""
    out: dict[str, Any] = {}
    for iso in sorted({d["iso"] for d in datasets}):
        ds = [d for d in datasets if d["iso"] == iso]
        out[f"{iso:g}"] = {}
        for case in ("fault", "louder_fault", "healthy", "shed_event"):
            parts = [score_case(d, d["cases"][case], rule) for d in ds]
            pooled = {}
            for w in ("before", "after"):
                n = sum(p[w]["n"] for p in parts)
                pooled[w] = {k: round(sum(p[w][k] * p[w]["n"] for p in parts) / max(n, 1), 3)
                             for k in ("right_machine", "wrong_machine", "any_named")} | {"n": n}  # fmt: skip
            out[f"{iso:g}"][case] = pooled
    return out


def objective(res: dict[str, Any]) -> float:
    """Tuning target: name the faulty machine, never a healthy one (counted twice), never on a shed event."""
    total = 0.0
    for r in res.values():
        lf, q = r["louder_fault"]["after"], r["fault"]["after"]
        total += lf["right_machine"] - 2 * lf["wrong_machine"] + q["right_machine"] - 2 * q["wrong_machine"]
        total -= 4 * r["shed_event"]["after"]["any_named"] + 2 * r["healthy"]["after"]["any_named"]
    return total


def tune(datasets: list[dict[str, Any]]) -> tuple[Rule, list[dict[str, Any]]]:
    trials = []
    keys = list(GRID_SEARCH)
    for vals in itertools.product(*GRID_SEARCH.values()):
        rule = replace(Rule(), **dict(zip(keys, vals, strict=True)))
        trials.append({"rule": asdict(rule), "objective": round(objective(score(datasets, rule)), 3)})
    best = max(trials, key=lambda t: t["objective"])
    return Rule(**best["rule"]), trials


def chart(res: dict[str, Any], path: Path = CHART) -> Path:
    """Bars per isolation, before / after, on the FRESH sheds."""
    w, h, pad = 900, 340, 56
    isos = list(res)
    groups = [("Loud fault: right machine named", "louder_fault", "right_machine"),
              ("Loud fault: a HEALTHY one named", "louder_fault", "wrong_machine"),
              ("Generator: any machine named", "shed_event", "any_named")]  # fmt: skip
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
                v = res[iso][case][when][key]
                x = x0 + ii * (gw - 30) / len(isos) + si * (bw + 2)
                out.append(
                    f'<rect x="{x:.1f}" y="{pad + ph * (1 - v):.1f}" width="{bw:.1f}" height="{ph * v:.1f}" fill="{color}"/>'
                )
            out.append(f'<text x="{x0 + ii * (gw - 30) / len(isos) + bw:.1f}" y="{pad + ph + 14}" font-size="10" '
                       f'text-anchor="middle" fill="#444">{iso} dB</text>')  # fmt: skip
    out.append(
        f'<text x="{pad}" y="{h - 30}" font-size="11" fill="#444">grey = each machine judged alone (before) · '
        "orange = with attribution · x axis = isolation (how much quieter a neighbour 3 m away is at a sensor)</text>"
    )
    out.append(
        f'<text x="{pad}" y="{h - 12}" font-size="10" fill="#888">3 NEW simulated sheds (made after the rule was '
        "frozen), REAL DCASE/MIMII recordings, SYNTHETIC shed noise and events, 2-of-3 rule. "
        "Record: docs/runs/attribute_*.json</text>"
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
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args(argv)
    t0 = time.time()
    jobs = [(iso, *TUNE) for iso in args.iso] + [
        (iso, lay, s) for iso in args.iso for lay, s in CHECKED + FRESH
    ]
    with ProcessPoolExecutor(args.workers) as ex:
        data = list(ex.map(make_dataset, jobs))
    tune_ds = [d for d in data if (d["layout"], d["seed"]) == TUNE]
    checked_ds = [d for d in data if (d["layout"], d["seed"]) in CHECKED]
    fresh_ds = [d for d in data if (d["layout"], d["seed"]) in FRESH]
    picked, trials = tune(tune_ds)
    res_tune, res_checked = score(tune_ds, picked), score(checked_ds, RULE)
    res_fresh = score(fresh_ds, RULE)
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rec = {"run_id": run_id, "what": "which-machine test (edge/attribute.py)",
           "shed": "SIMULATED: 7 real machines; tuning shed = 2 x 4 grid 3 m apart (seed 0); the others = random "
                   "layouts in a 15 x 9 m shed, >= 2 m apart, with their own levels, gains, noise and fault draws. "
                   "checked = seeds 1, 2 (looked at while writing the rule); fresh = seeds 3, 4, 5 (first simulated "
                   "after the rule was frozen). All sheds draw from the same recordings",
           "machines": list(noise_mix.units()), "shed_noise": f"SYNTHETIC diffuse, {SHED_SNR_DB:+g} dB vs the machine",
           "shed_event": "SYNTHETIC generator drone + rumble, +6 dB, about equal at every sensor",
           "detector": chosen(), "readings": "3 in a row per case, 2-of-3 rule", "louder_fault_db": LOUD_FAULT_DB,
           "grid_search": GRID_SEARCH, "picked": asdict(picked), "shipped": asdict(RULE),
           "tuning_trials": trials, "tuning_shed": res_tune, "checked": res_checked, "fresh": res_fresh,
           "seconds": round(time.time() - t0, 1)}  # fmt: skip
    RUNS.mkdir(parents=True, exist_ok=True)
    out = RUNS / f"attribute_{run_id}.json"
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    chart(res_fresh)
    print(json.dumps({"picked": asdict(picked), "fresh": res_fresh}, indent=1))
    print(f"wrote {out.relative_to(ROOT)} and {CHART.relative_to(ROOT)}")
    return out


if __name__ == "__main__":
    main()
