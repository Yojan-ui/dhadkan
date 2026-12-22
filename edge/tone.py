"""Tone check: does this machine SOUND different from its own healthy days, whatever its loudness?

The live alarm score is loudness (edge/compare.py chose it on fans, pumps, sliders and valves). On 9.4 hours of a real
air compressor that was no better than guessing: its faults change the tone, not the loudness (docs/COMPRESSOR.md). The
tone detectors the project already had heard them, but an alarm level learned inside one recording did not hold on
the next one.

`ToneCheck` therefore learns two things from healthy readings only:
  * the machine's usual tone: `spectral` (shape of the spectrum, loudness removed) and `mfcc` (Gaussian cloud of tone
    statistics), both from edge/detectors.py;
  * how much that tone moves from one SESSION to the next (a recording, a day of the learning period, a visit with the
    phone). Every session is scored by a model that never heard it, and the alarm level sits above the sessions'
    own 95th percentiles, so a new healthy day has to differ more than any earlier one did.

The live app does NOT use this: it did not pass edge/tone_eval.py on 15 other sets of recordings (docs/COMPRESSOR.md).

risk 1.0 = at that level. With fewer than MIN_SESSIONS sessions it cannot know how much the tone moves between days,
and `fit` returns None: no tone alarm is better than a false one.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .detectors import ALARM_Q, DETECTORS, MIN_ROWS, Calib, Detector

MIN_SESSIONS = 3
LEVELS = ("pooled", "worst")


@dataclass
class ToneCheck:
    dets: list[Detector]
    calib: list[Calib]
    median: float
    level: float
    sessions: int

    @classmethod
    def fit(
        cls,
        x: np.ndarray,
        session: Sequence[int],
        names: Sequence[str] = ("spectral", "mfcc"),
        level: str = "worst",
    ) -> "ToneCheck | None":
        """x: healthy reading summaries; session: which session each row came from.
        level: "pooled" = 95th percentile of all left-out readings; "worst" = the highest session's own 95th
        percentile."""
        s = np.asarray(session)
        ids = [i for i in np.unique(s) if (s != i).sum() >= MIN_ROWS]
        if len(ids) < MIN_SESSIONS:
            return None
        calib, oof = [], []
        for n in names:
            raw = np.full(len(x), np.nan)
            for i in ids:
                raw[s == i] = DETECTORS[n]().fit(x[s != i]).score(x[s == i])
            c = Calib(float(np.nanmedian(raw)), float(np.nanquantile(raw, ALARM_Q)))
            calib.append(c)
            oof.append(c.norm(raw))
        fused = np.mean(oof, axis=0)
        per = [float(np.nanquantile(fused[s == i], ALARM_Q)) for i in ids]
        top = max(per) if level == "worst" else float(np.nanquantile(fused, ALARM_Q))
        return cls([DETECTORS[n]().fit(x) for n in names], calib, float(np.nanmedian(fused)), top, len(ids))

    def risk(self, x: np.ndarray) -> np.ndarray:
        fused = np.mean([c.norm(d.score(x)) for d, c in zip(self.dets, self.calib, strict=True)], axis=0)
        return (fused - self.median) / max(self.level - self.median, 1e-9)
