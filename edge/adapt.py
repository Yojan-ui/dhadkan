"""Per-machine adaptation on the phone: learning period, drift-safe threshold updates, noisy-shed flag.

A new machine first *learns* (LEARNING_DAYS, an assumption in data/sim/cluster.json): it records
normal readings and raises no alarms ("Loom 2: din 4/7"). Its alarm level is then the 95th percentile
of those readings, like the per-machine alarm level in edge/train.py.

Afterwards the alarm level adapts slowly to genuine drift (belts bed in, seasons change), but only
from readings that are clearly normal: anything at or above FREEZE_AT of the alarm level is never
learned from. So a fault that grows slowly cannot teach the machine that it is normal. The level may
move at most MAX_DRIFT either way from the learned one.

Noisy shed: if the whole spectrum got louder by about the same amount (most bands up, small spread),
the change is more likely background noise (a neighbour's loom, a generator) than this machine, so
the reading is flagged low-confidence instead of being trusted. A fault usually changes some bands,
not all of them. The cut-offs are assumptions (below), not measurements.

Shed-wide change (`shed_wide`): if this machine AND most other running machines in the same shed got louder
at about the same moment, the shed changed (a generator, a neighbour's line, doors opened), not this
machine. A fault grows on one machine at a time. The reading is trusted less and measured again.

Start check (`start_check`): every machine is judged against its OWN learned normal, so a machine that was
already worn while Dhadkan learned it would look "normal". When the cluster has other machines of the same
type, the learned normal's sound shape (loudness removed, so phone placement matters less) is compared with
theirs; a machine far from all of them gets "ask a mechanic to check it once" before its normal is trusted.
It is a prompt for a person, never an alarm.
"""

from collections import deque
from dataclasses import dataclass, field

import numpy as np

LEARNING_DAYS = 7  # default; data/sim/cluster.json "learning_days" overrides (the spec allows 3-7)
ALARM_QUANTILE = 0.95
FREEZE_AT = 0.8  # never learn from a reading at or above 80% of the alarm level
MAX_DRIFT = 0.25  # the alarm level stays within +-25% of the learned one
DRIFT_WINDOW = 200  # recent clearly-normal readings the adapted level is computed from
NOISY_MIN_BANDS = 0.75  # share of bands that must be louder
NOISY_MIN_DB = 3.0  # by at least this much (median band change, dB)
NOISY_MAX_SPREAD_DB = 3.0  # with this little spread between bands (IQR, dB)
SHED_WIDE_DB = 3.0  # a machine counts as "louder" at this loudness change versus its own normal (dB)
SHED_WIDE_SHARE = 2 / 3  # share of the shed's other running machines that must be louder too
SHED_WIDE_MIN_OTHERS = 2  # need at least this many other machines with a reading at about the same time
SHED_WIDE_WINDOW_S = 1800  # "about the same time": within 30 minutes
START_MIN_PEERS = 2  # other machines of the same type needed for the start check
START_FAR = 3.0  # distance to the nearest peer, in units of the typical peer-to-peer distance


def learning_progress(days_recorded: float, learning_days: float = LEARNING_DAYS) -> dict[str, float] | None:
    """{"day": k, "of": n} while learning (k counts from 1), None once learned."""
    if days_recorded >= learning_days:
        return None
    return {"day": int(days_recorded) + 1, "of": int(learning_days)}


@dataclass
class Baseline:
    learning_days: float = LEARNING_DAYS
    learned: list[float] = field(default_factory=list)
    threshold0: float | None = None
    recent: deque[float] = field(default_factory=lambda: deque(maxlen=DRIFT_WINDOW))

    @property
    def threshold(self) -> float | None:
        if self.threshold0 is None:
            return None
        if len(self.recent) < 20:
            return self.threshold0
        adapted = float(np.quantile(np.asarray(self.recent), ALARM_QUANTILE))
        return float(np.clip(adapted, self.threshold0 * (1 - MAX_DRIFT), self.threshold0 * (1 + MAX_DRIFT)))

    def update(self, score: float, days_recorded: float) -> dict[str, object]:
        """Feed one reading. Returns {"state": "learning"|"monitoring", "risk", "learned_from"}."""
        if self.threshold0 is None:
            self.learned.append(score)
            if days_recorded < self.learning_days or len(self.learned) < 5:
                return {"state": "learning", "risk": None, "learned_from": True,
                        "progress": learning_progress(days_recorded, self.learning_days)}  # fmt: skip
            self.threshold0 = float(np.quantile(np.asarray(self.learned), ALARM_QUANTILE))
        thr = self.threshold
        assert thr is not None
        risk = score / thr
        learn = risk < FREEZE_AT  # freeze when high: a growing fault is never learned as normal
        if learn:
            self.recent.append(score)
        return {"state": "monitoring", "risk": risk, "learned_from": learn}


def noisy_shed(band_delta_db: np.ndarray | list[float]) -> bool:
    """Per mel band: change in level (dB) versus the learning period. True = probably background noise."""
    d = np.asarray(band_delta_db, dtype=float)
    up = float(np.mean(d >= NOISY_MIN_DB))
    spread = float(np.subtract(*np.percentile(d, [75, 25])))
    return up >= NOISY_MIN_BANDS and float(np.median(d)) >= NOISY_MIN_DB and spread <= NOISY_MAX_SPREAD_DB


def shed_wide(this_db: float, others_db: list[float]) -> bool:
    """this_db: this machine's loudness change versus its learned normal (dB). others_db: the same for the shed's
    other running machines, readings within SHED_WIDE_WINDOW_S of this one. True = the shed changed."""
    if this_db < SHED_WIDE_DB or len(others_db) < SHED_WIDE_MIN_OTHERS:
        return False
    louder = sum(1 for d in others_db if d >= SHED_WIDE_DB)
    return louder / len(others_db) >= SHED_WIDE_SHARE


def shape(mel_mean: np.ndarray) -> np.ndarray:
    """Learned sound shape: per-band mean log power in dB with the overall level removed."""
    db = 10.0 * np.asarray(mel_mean, dtype=float)
    return db - np.median(db)


def start_check(mine: np.ndarray, peers: dict[str, np.ndarray]) -> dict[str, object] | None:
    """mine / peers: learned mel_mean (median over the learned readings) of this machine and of other machines
    of the same type. None when there are too few peers. far=True: unlike every peer, ask a mechanic once."""
    if len(peers) < START_MIN_PEERS:
        return None
    s = shape(mine)
    ps = {k: shape(v) for k, v in peers.items()}
    d_mine = {k: float(np.sqrt(np.mean((s - v) ** 2))) for k, v in ps.items()}
    keys = list(ps)
    pair = [float(np.sqrt(np.mean((ps[a] - ps[b]) ** 2))) for i, a in enumerate(keys) for b in keys[i + 1 :]]
    typical = float(np.median(pair)) if pair else float(np.median(list(d_mine.values())))
    nearest = min(d_mine, key=lambda k: d_mine[k])
    ratio = d_mine[nearest] / max(typical, 1e-6)
    return {"far": ratio >= START_FAR, "nearest": nearest, "ratio": round(ratio, 2), "peers": len(peers),
            "rule": f"sound shape at least {START_FAR:g}x the usual peer-to-peer difference from every other "
                    "machine of its type (loudness removed)"}  # fmt: skip
