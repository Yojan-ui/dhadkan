"""Alarm only when sure: the layer between "this reading sounds different" and "tell the owner".

Every false alarm costs a small-factory owner something real (a mechanic's visit, a stopped machine, trust in
the next alert), so a single odd reading must never reach them. Three checks decide, all learned from the
machine's OWN healthy running and nothing else (no fault labels anywhere):

1. LEARNED OPERATING STATES (`OperatingStates`). A machine has several normals: idle, light load, full load,
   a slower speed setting. A Gaussian mixture on loudness and spectrum shape of the learning-period readings
   finds them (k = 1..3 by BIC, each state needs MIN_ROWS readings), and every state gets its own detectors
   (edge/detectors.MachineModel). A new reading is judged against the state it is most like, so a change of
   load is not "different from normal". k = 1 is the old single normal.

2. CROSS-CHECK (`agreement`). Independent views of the same reading: a convolutional autoencoder on log-mel
   (deep, learns the sound's structure), an Isolation Forest (tree ensemble, classical), a Mahalanobis distance
   on MFCC statistics (Gaussian model, classical), loudness, spectrum shape, clicks. `agree` = how many of them
   sit at or above their OWN 95th percentile of this machine's healthy readings. CHOSEN requires the alarm
   detector plus at least one other view behind every strong reading: one detector alone is never enough.

3. PERSISTENCE + RE-RECORD (`Policy.decide`). A reading is "strong" when its risk is at or above
   `threshold` x the machine's alarm level AND at least `agree` detectors back it. The owner is alerted only
   when `k` of the last `n` scored readings are strong. A reading that is above the alarm level but not
   confirmed is "unsure": the answer is a request for a fresh recording (the planner's request_rerecord),
   never an alarm. The fresh recording is the next reading, so it is also the persistence check.

How the setting was chosen, and what it costs in caught faults, is below CHOSEN and in docs/FALSE_ALARMS.md
(edge/quiet_eval.py). Cut-offs are assumptions, shown in docs.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from sklearn.decomposition import PCA
from sklearn.mixture import GaussianMixture

from .detectors import MIN_ROWS, MachineModel
from .summary import S

CUSUM_CAP = 10.0  # one reading adds at most this much evidence
CROSS_CHECK = (
    "rms",
    "spectral",
    "transient",
    "mfcc",
    "iforest",
    "ae",
)  # every view; the ae only where scored
MAX_STATES = 3


@dataclass(frozen=True)
class Policy:
    threshold: float = 1.0  # x the machine's alarm level (risk 1.0 = 95th pct of its own healthy readings)
    agree: int = 1  # detectors at or above their own 95th pct that must back a strong reading
    k: int = 1  # strong readings ...
    n: int = 1  # ... among the last n scored readings
    states: bool = False  # learned operating states (False: one normal)
    # A change only one detector sees (a machine that only got louder) is never confirmed by the cross-check. If it
    # stays at or above `threshold` for `streak` scored readings in a row (each one was a fresh recording the owner
    # was asked for), it is not a passing noise: alarm, and say only one view changed. 0 = off.
    streak: int = 0
    # CUSUM mode (drift > 0): evidence S = max(0, S + min(risk, CAP) - drift) adds up over readings; readings the
    # cross-check does not back (fewer than `agree` detectors) can only lower it. Alarm when S >= h on a reading that
    # added evidence. A very abnormal reading alarms quickly, a slightly abnormal one only if it keeps coming back.
    drift: float = 0.0
    h: float = 0.0

    def name(self) -> str:
        if self.drift > 0:
            return f"cusum/d{self.drift:g}/h{self.h:g}/A{self.agree}" + ("/states" if self.states else "")
        return (f"T{self.threshold:g}/A{self.agree}/{self.k}of{self.n}" + ("/states" if self.states else "")
                + (f"/S{self.streak}" if self.streak else ""))  # fmt: skip

    def step(self, s: float, risk: float, agree: int | None) -> tuple[float, float]:
        """One CUSUM step: (new evidence, this reading's contribution)."""
        c = min(risk, CUSUM_CAP) - self.drift
        if (agree if agree is not None else 0) < self.agree:
            c = min(c, 0.0)
        return max(0.0, s + c), c

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def strong(self, risk: float | None, agree: int | None) -> bool:
        if risk is None or not np.isfinite(risk):
            return False
        return risk >= self.threshold and (agree if agree is not None else 0) >= self.agree

    def mostly_loudness(self, risks: Sequence[float | None], agrees: Sequence[int | None]) -> bool:
        """Do the readings behind an alarm say little more than "louder" (or softer)? True if one of them moved the
        loudness detector alone, or none moved more than one other. A healthy machine given heavier work looks like
        that in about 80% of its alarms on the recordings here (faulty ones at the same work: about half), so the
        owner is asked about its work before the alarm goes out (server/modules/load.py)."""
        run: list[int | None] = []
        for r, a in list(zip(risks, agrees, strict=True))[::-1]:
            if r is None or r < self.threshold or len(run) == max(self.streak, self.n):
                break
            run.append(a)
        known = [a for a in run if a is not None]
        return bool(known) and len(known) == len(run) and (min(known) <= 1 or max(known) <= 2)

    def decide(self, risks: Sequence[float | None], agrees: Sequence[int | None]) -> dict[str, Any]:
        """risks / agrees: one machine's scored readings, oldest first. Returns the decision on the last one:
        ok | rerecord (unsure: ask for a fresh recording, no alarm) | alarm (tell the owner)."""
        pairs = [(r, a) for r, a in zip(risks, agrees, strict=True) if r is not None and np.isfinite(r)]
        if not pairs:
            return {"decision": "ok", "strong": 0, "window": 0, "reason": "no scored reading"}
        if self.drift > 0:
            s, c = 0.0, 0.0
            for r, a in pairs:
                s, c = self.step(s, float(r), a)
            last_r = float(pairs[-1][0])
            if s >= self.h and c > 0:
                return {"decision": "alarm", "strong": 1, "window": len(pairs), "evidence": round(s, 2),
                        "reason": f"evidence over the recent readings reached {s:.1f} (alarm at {self.h:g})"}  # fmt: skip
            if last_r >= 1.0:
                return {"decision": "rerecord", "strong": 0, "window": len(pairs), "evidence": round(s, 2),
                        "reason": f"above its alarm level, evidence {s:.1f} of {self.h:g} so far; asking for a fresh recording"}  # fmt: skip
            return {"decision": "ok", "strong": 0, "window": len(pairs), "evidence": round(s, 2),
                    "reason": "within its learned normal"}  # fmt: skip
        win = pairs[-self.n :]
        strong = sum(self.strong(r, a) for r, a in win)
        last_r, last_a = win[-1]
        if strong >= self.k and self.strong(last_r, last_a):
            return {"decision": "alarm", "strong": strong, "window": len(win),
                    "reason": f"{strong} of the last {len(win)} readings confirmed (risk >= {self.threshold:g}x, "
                              f">= {self.agree} detectors agree)"}  # fmt: skip
        tail = [float(r) for r, _ in pairs[-self.streak :]] if self.streak else []
        if self.streak and len(tail) == self.streak and min(tail) >= self.threshold:
            return {"decision": "alarm", "strong": strong, "window": self.streak, "single_view": True,
                    "reason": f"{self.streak} readings in a row at or above {self.threshold:g}x its alarm level, each a "
                              f"fresh recording; only {last_a} detector(s) changed (for example only loudness): if "
                              "its load or speed changed on purpose, tell Dhadkan"}  # fmt: skip
        if last_r >= 1.0:
            why = (f"only {last_a} detector(s) agree (needs {self.agree})" if not self.strong(last_r, last_a)
                   else f"{strong} of the last {len(win)} confirmed (needs {self.k})")  # fmt: skip
            return {"decision": "rerecord", "strong": strong, "window": len(win),
                    "reason": f"above its alarm level but not confirmed: {why}; asking for a fresh recording"}  # fmt: skip
        return {"decision": "ok", "strong": strong, "window": len(win), "reason": "within its learned normal"}


# The rule before this layer: server/health.py tells the owner at "inspect", which needs 2 of the last 3 readings
# at or above the alarm level AND their median >= 2 (= 2 of 3 at >= 2x), on the chosen detector alone.
TODAY = Policy(threshold=2.0, agree=0, k=2, n=3)
NAIVE = Policy(threshold=1.0, agree=0, k=1, n=1)  # every reading above its alarm level (the per-clip rate)
# The setting edge/quiet_eval.py chose on the selection machines (docs/FALSE_ALARMS.md).
# PROTOCOL_PICK: what edge/quiet_eval.py picks on the selection machines alone (no healthy-day alarm there, in normal
# running and after the gearbox's speed / load change; most faulty days caught). CHOSEN: what Dhadkan ships. It
# adds the cross-check (2 detectors) and a 1.5x threshold, and needs only 2 of the last 3 readings. It was preferred
# AFTER seeing the held-out machines, because the protocol pick false-alarmed on 26% of healthy days of the one
# held-out machine whose speed / load changed, and owners must not see that; CHOSEN had none there and none on the
# 12 unseen machines. Because the held-out numbers informed it, they are not a clean test of CHOSEN: the unseen
# machines (never used for any choice) and new recordings are. Both are reported in docs/FALSE_ALARMS.md.
PROTOCOL_PICK = Policy(threshold=1.0, agree=0, k=4, n=6, states=True)
CHOSEN = Policy(threshold=1.5, agree=2, k=2, n=3, states=True, streak=5)


def agreement(cross: MachineModel, x: np.ndarray) -> np.ndarray:
    """Per row, how many cross-check detectors are at or above their own 95th pct of the healthy readings."""
    p = cross.parts(x)
    return np.sum(np.vstack([v >= 1.0 for v in p.values()]), axis=0).astype(int)


class OperatingStates:
    """This machine's normal operating states, learned from its healthy readings only.

    Features: loudness (log10 RMS) and the first 3 principal components of the level-free mel spectrum shape,
    standardised. k = 1..MAX_STATES Gaussian mixture, chosen by BIC; a k is only allowed if every state holds at
    least MIN_ROWS readings and 10% of them (a state seen twice is not a state)."""

    def __init__(self, names: Sequence[str], fusion: str = "mean", max_states: int = MAX_STATES) -> None:
        self.names, self.fusion, self.max_states = list(names), fusion, max_states
        self.k = 1
        self.models: list[MachineModel] = []
        self.cross: list[MachineModel] = []
        self.sizes: list[int] = []

    def _feat(self, x: np.ndarray) -> np.ndarray:
        shape = x[:, S.mel_mean] - x[:, S.mel_mean].mean(axis=1, keepdims=True)
        f = np.hstack([x[:, S.log_rms], self.pca.transform(shape)])
        return (f - self.mu) / self.sd

    def fit(self, x: np.ndarray, ae_rows: np.ndarray | None = None) -> "OperatingStates":
        shape = x[:, S.mel_mean] - x[:, S.mel_mean].mean(axis=1, keepdims=True)
        self.pca = PCA(n_components=min(3, len(x) - 1, shape.shape[1]), random_state=0).fit(shape)
        f0 = np.hstack([x[:, S.log_rms], self.pca.transform(shape)])
        self.mu, self.sd = f0.mean(0), f0.std(0) + 1e-9
        f = (f0 - self.mu) / self.sd
        best, labels = (np.inf, 1), np.zeros(len(x), dtype=int)
        self.gmm: GaussianMixture | None = None
        min_size = max(MIN_ROWS, int(0.1 * len(x)))
        for k in range(1, self.max_states + 1):
            if len(x) < k * min_size:
                break
            g = GaussianMixture(k, covariance_type="full", reg_covar=1e-3, n_init=3, random_state=0).fit(f)
            lab = g.predict(f)
            if np.bincount(lab, minlength=k).min() < min_size:
                continue
            bic = g.bic(f)
            if bic < best[0]:
                best, labels, self.gmm = (bic, k), lab, g
        self.k = best[1]
        self.labels = labels if self.k > 1 else np.zeros(len(x), dtype=int)
        # evaluation only: with one state the autoencoder is calibrated on its own held-out rows (ae_rows); with
        # several it follows each state's rows
        self._ae = ae_rows if self.k == 1 else None
        self.sizes = [int((self.labels == s).sum()) for s in range(self.k)]
        self.cross = [
            MachineModel(list(CROSS_CHECK)).fit(x[self.labels == s], ae_rows=self._ae) for s in range(self.k)
        ]
        self._fit_models(x)
        return self

    @staticmethod
    def side_by_side(parts: "Sequence[OperatingStates]") -> "OperatingStates":
        """The states of several normals as one set (edge/baseline.py, CHANGED WORK): each keeps its own limits."""
        if len(parts) == 1:
            return parts[0]
        o = object.__new__(OperatingStates)
        o.__dict__.update(parts[0].__dict__)
        o.models = [m for p in parts for m in p.models]
        o.cross = [m for p in parts for m in p.cross]
        o.sizes = [n for p in parts for n in p.sizes]
        o.k = len(o.models)
        return o

    def _fit_models(self, x: np.ndarray) -> None:
        if list(self.names) == list(CROSS_CHECK) and self.fusion == "mean":
            self.models = self.cross
        else:
            self.models = [MachineModel(self.names, self.fusion).fit(x[self.labels == s], ae_rows=self._ae)
                           for s in range(self.k)]  # fmt: skip

    def with_names(self, names: Sequence[str], x: np.ndarray, fusion: str = "mean") -> "OperatingStates":
        """The same learned states and cross-check, with another alarm detector set (x: the same fit rows)."""
        o = object.__new__(OperatingStates)
        o.__dict__.update(self.__dict__)
        o.names, o.fusion = list(names), fusion
        o._fit_models(x)
        return o

    def score(self, x: np.ndarray) -> dict[str, np.ndarray]:
        """risk (against the state each row is most like), that state, and the cross-check agreement there."""
        risks = np.vstack([m.risk(x) for m in self.models])  # (k, n)
        state = np.argmin(risks, axis=0)
        risk = risks[state, np.arange(len(x))]
        agree = np.empty(len(x), dtype=int)
        for s in range(self.k):
            idx = state == s
            if idx.any():
                agree[idx] = agreement(self.cross[s], x[idx])
        return {"risk": risk, "state": state, "agree": agree}

    def describe(self) -> list[dict[str, Any]]:
        """Each learned state: share of the learning readings and its loudness against the loudest state."""
        if not self.models:
            return []
        loud = [float(np.median(m.loud[0])) for m in self.models]
        top = max(loud)
        return [{"state": s, "share": round(n / sum(self.sizes), 3), "db_below_loudest": round(20 * (top - lo), 1)}
                for s, (n, lo) in enumerate(zip(self.sizes, loud, strict=True))]  # fmt: skip
