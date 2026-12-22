"""What "normal" means for ONE machine, learned on the phone, versioned, and never taught a fault.

    store = BaselineStore("node_edge.db", detectors=["rms", "spectral"])
    store.register("chakki-1", mtype="pump", learning_days=5, now=t0)
    out = store.observe("chakki-1", row, quality, ts=t, source="live")   # every reading

Life of a machine:

1. LEARNING  (learning_days, an assumption; "Chakki 1: din 4/7"). Every usable, running reading is kept.
   No alarms. When the period is over and there are at least MIN_ROWS readings, baseline v1 is fitted
   (edge/detectors.MachineModel on those readings only) and becomes active.
2. MONITORING. Each reading gets a risk against the active version (1.0 = this machine's alarm level).
   A reading is learned from ("clean") only if it is usable, the machine was running, its risk is
   below FREEZE_AT, and the machine has no open anomaly (`hold`, set by the maintenance agent).
3. DRIFT CHECK every ADAPT_EVERY clean readings: d = median risk of the recent clean readings under the
   active version (normal ~ 0).
     |d| <  DRIFT_SMALL : nothing to do.
     |d| <  DRIFT_LARGE : the slow change is small: a new version is fitted on the recent clean readings
                          (reason "auto_drift"), but only if it still flags the clear anomalies (risk >= 2)
                          the active version saw (anomaly-period exclusion check). Otherwise it is rejected.
     |d| >= DRIFT_LARGE : too big to learn silently; it could be wear. No adaptation; a "drift" event is
                          returned and a version is only made if the OWNER approves a recalibration
                          (after an inspection, a repair, a new belt).
4. RECALIBRATION (owner-approved): `propose(...)` fits a candidate on readings the caller names (e.g.
   readings after a verified repair); `approve(...)` activates it with the approval reference. Repair
   verification always compares with v1, the machine's first learned normal, not the newest version.

Readings that are too quiet compared with the learned normal (machine OFF) are stored as "not running"
and never scored. All cut-offs are assumptions, listed in ASSUMPTIONS and shown in docs.

OPERATING-STATE GATE. A machine that slows down or runs unloaded gets quieter, and a loudness-led detector would
call that "different from normal". So a running reading 6-20 dB quieter than the learned median (idle band) is
never scored against the loaded normal: if the learning period itself held at least MIN_ROWS idle readings it is
scored against a normal fitted on those idle readings only; otherwise it is stored as "idle_unscored" and raises
no alarm. Idle readings are never learned from. A slower fan therefore does not alarm; a fault at the learned
speed still does. Limits: the state comes from loudness alone (no current or speed sensor), so a fault that
makes a machine quieter by 6 dB or more is not scored, and a FASTER, louder setting is not gated: the owner is asked
about it instead (server/modules/load.py).

CHANGED WORK. When the owner says a machine's work changed, its sound at the new work is learned as a version of its
own (reason OWNER_LOAD) next to the one before it: a reading is scored against whichever it is most like, so neither
work raises an alarm and a fault still stands out at both. One normal fitted on both together would be so wide that
faults between the two loads were missed (tried on the DCASE pump and fan recordings).
"""

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .confirm import CHOSEN, CROSS_CHECK, OperatingStates, agreement
from .detectors import MIN_ROWS, WIDTH, MachineModel, chosen
from .summary import S

ASSUMPTIONS = {
    "learning_days_default": 7,  # spec allows 3-7
    "freeze_at": 0.8,  # never learn from a reading at or above 80% of the alarm level
    "adapt_every": 30,  # clean readings between drift checks
    "drift_window": 120,  # recent clean readings a drift check / new version uses
    "drift_small": 0.25,  # |median risk| below this: no drift
    "drift_large": 0.6,  # at or above: owner-approved recalibration only
    "clear_anomaly": 2.0,  # readings at or above 2x the alarm level are clear anomalies (not chance crossings)
    "keep_flagged_share": 0.8,  # a new version must still flag 80% of the clear anomalies of the old one
    "off_log_rms_drop": 1.0,  # log10 RMS 1.0 (= 20 dB) below the learned median: machine is off
    "idle_log_rms_drop": 0.3,  # 0.3 (= 6 dB) to 1.0 below it: running but idle / unloaded (operating_state)
    "state_window": 6,  # the last readings operating_state looks at
    "state_gate": 1,  # 1: idle-band readings are never scored against the loaded normal (see OPERATING-STATE GATE)
    "gap_hours": 12.0,  # a stop longer than this = restart; first readings after it are "settling"
    "settle_readings": 3,
    # 1: the learning period's readings are split into the machine's own operating states (edge/confirm.py) and a
    # reading is scored against the state it is most like; 0: one normal
    "learned_states": int(CHOSEN.states),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS machines (
  machine TEXT PRIMARY KEY, mtype TEXT, registered REAL, learning_days REAL, state TEXT,
  active_version INTEGER, hold INTEGER DEFAULT 0, detectors TEXT, fusion TEXT);
CREATE TABLE IF NOT EXISTS summaries (
  id INTEGER PRIMARY KEY, machine TEXT, reading_id TEXT UNIQUE, ts REAL, source TEXT, vec BLOB,
  quality TEXT, running INTEGER, risk REAL, version INTEGER, clean INTEGER, excluded TEXT,
  after_gap INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS summaries_m ON summaries(machine, ts);
CREATE TABLE IF NOT EXISTS baselines (
  machine TEXT, version INTEGER, created REAL, parent INTEGER, reason TEXT, status TEXT,
  reading_ids TEXT, n_rows INTEGER, alarm REAL, fused_median REAL, drift REAL,
  approved_by TEXT, approval_ref TEXT, note TEXT, PRIMARY KEY (machine, version));
"""

SOURCES = ("live", "upload", "simulated")
OWNER_LOAD = "owner_changed_load"  # a version that holds next to its parent, not instead of it (CHANGED WORK)


@dataclass
class Observation:
    state: str  # learning | monitoring | not_running | unusable
    risk: float | None
    version: int | None
    clean: bool
    excluded: str | None
    after_gap: bool
    progress: dict[str, int] | None = None
    parts: dict[str, float] | None = None
    events: list[dict[str, Any]] | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__.items())


class BaselineStore:
    def __init__(
        self,
        path: str | Path,
        detectors: list[str] | None = None,
        fusion: str = "mean",
        assumptions: dict[str, float] | None = None,
    ) -> None:
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(summaries)")}
        if (
            "agree" not in cols
        ):  # cross-check agreement per scored reading (edge/confirm.py); older stores lack it
            self.db.execute("ALTER TABLE summaries ADD COLUMN agree INTEGER")
            self.db.commit()
        pick = chosen()
        self.default_detectors = detectors or pick["names"]
        self.default_fusion = fusion if detectors else pick["fusion"]
        self.a = {**ASSUMPTIONS, **(assumptions or {})}
        self._models: dict[tuple[str, int], Any] = {}

    # -- machines -------------------------------------------------------------------------------
    def register(
        self, machine: str, mtype: str, learning_days: float | None = None, now: float | None = None,
        detectors: list[str] | None = None, fusion: str | None = None,
    ) -> None:  # fmt: skip
        self.db.execute(
            "INSERT OR IGNORE INTO machines (machine, mtype, registered, learning_days, state, detectors, fusion)"
            " VALUES (?,?,?,?,?,?,?)",
            (machine, mtype, time.time() if now is None else now,
             float(learning_days or self.a["learning_days_default"]), "learning",
             json.dumps(detectors or self.default_detectors), fusion or self.default_fusion),
        )  # fmt: skip
        self.db.commit()

    def machine(self, machine: str) -> dict[str, Any]:
        r = self.db.execute("SELECT * FROM machines WHERE machine=?", (machine,)).fetchone()
        if r is None:
            raise KeyError(f"machine {machine!r} is not registered")
        return dict(r)

    def restart(self, machine: str, learning_days: float, now: float | None = None) -> str:
        """Learn this machine's normal again from scratch (a new microphone, a new place, a live recorder
        taking over a simulated machine). Nothing is deleted: its earlier readings and versions move to an
        archive name, so the new v1 is learned only from what comes next. Returns the archive name."""
        self.machine(machine)
        now = time.time() if now is None else now
        archive = f"{machine}~{int(now)}"
        self.db.execute("UPDATE summaries SET machine=? WHERE machine=?", (archive, machine))
        self.db.execute("UPDATE baselines SET machine=? WHERE machine=?", (archive, machine))
        self.db.execute("UPDATE machines SET registered=?, learning_days=?, state='learning', active_version=NULL,"
                        " hold=0 WHERE machine=?", (now, float(learning_days), machine))  # fmt: skip
        self.db.commit()
        self._models = {k: v for k, v in self._models.items() if k[0].split("#")[0] != machine}
        return archive

    def finish_learning(self, machine: str, now: float | None = None, note: str | None = None) -> int | None:
        """End the learning period now (the caller decides when: e.g. the live recorder after N clean clips,
        whatever the phone's clock says). Fits v1 on the clean readings; None if still too few."""
        m = self.machine(machine)
        if m["state"] != "learning":
            return None
        ids = [r["id"] for r in self.db.execute(
            "SELECT id FROM summaries WHERE machine=? AND clean=1 ORDER BY ts, id", (machine,))]  # fmt: skip
        if len(ids) < MIN_ROWS:
            return None
        return self._new_version(machine, ids, "learning_complete", "active", note=note, now=now)

    def set_hold(self, machine: str, hold: bool) -> None:
        """While a machine has an open anomaly case, nothing it records is learned from."""
        self.db.execute("UPDATE machines SET hold=? WHERE machine=?", (int(hold), machine))
        self.db.commit()

    # -- versions ---------------------------------------------------------------------------------
    def versions(self, machine: str) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT * FROM baselines WHERE machine=? ORDER BY version", (machine,))
        return [{**dict(r), "reading_ids": json.loads(r["reading_ids"])} for r in rows]

    def loads(self, machine: str, version: int | None = None) -> list[int]:
        """The versions that hold side by side: `version` (the active one by default) and, where the owner said the
        work changed, the one before it."""
        v = self.machine(machine)["active_version"] if version is None else version
        out: list[int] = []
        while v is not None:
            b = self.db.execute("SELECT parent, reason FROM baselines WHERE machine=? AND version=?",
                                (machine, int(v))).fetchone()  # fmt: skip
            if b is None:
                break
            out.append(int(v))
            v = b["parent"] if b["reason"] == OWNER_LOAD else None
        return out

    def nearest(self, machine: str, reading: int) -> int | None:
        """The version (of `loads`) that a stored reading is most like."""
        vs = self.loads(machine)
        if len(vs) < 2:
            return vs[0] if vs else None
        row = self._rows([reading])
        return min(vs, key=lambda v: float(self.model(machine, v).risk(row)[0]))  # type: ignore[union-attr]

    def _learned(self, machine: str, version: int) -> np.ndarray:
        """The readings a version was learned from."""
        got = self.db.execute(
            "SELECT reading_ids FROM baselines WHERE machine=? AND version=?", (machine, version)
        ).fetchone()
        return self._rows(json.loads(got[0]))

    def _quietest(self, machine: str, version: int) -> tuple[int, np.ndarray, float]:
        """(version, its readings, their median log10 RMS) of the quietest load: idle and off are quieter still."""
        got = [(v, self._learned(machine, v)) for v in self.loads(machine, version)]
        return min(((v, x, float(np.median(x[:, S.log_rms]))) for v, x in got), key=lambda t: t[2])

    def _rows(self, ids: list[int]) -> np.ndarray:
        if not ids:
            return np.empty((0, WIDTH))
        q = f"SELECT id, vec FROM summaries WHERE id IN ({','.join('?' * len(ids))})"
        by_id = {r["id"]: np.frombuffer(r["vec"], dtype=np.float64) for r in self.db.execute(q, ids)}
        return np.vstack([by_id[i] for i in ids])

    def model(self, machine: str, version: int | None = None) -> MachineModel | None:
        m = self.machine(machine)
        v = m["active_version"] if version is None else version
        if v is None:
            return None
        if (machine, v) not in self._models:
            b = self.db.execute(
                "SELECT * FROM baselines WHERE machine=? AND version=?", (machine, v)
            ).fetchone()
            if b is None:
                return None
            mm = MachineModel(json.loads(m["detectors"]), m["fusion"])
            self._models[(machine, v)] = mm.fit(self._rows(json.loads(b["reading_ids"])))
        return self._models[(machine, v)]

    def _new_version(
        self, machine: str, ids: list[int], reason: str, status: str, drift: float | None = None,
        note: str | None = None, now: float | None = None,
    ) -> int:  # fmt: skip
        m = self.machine(machine)
        mm = MachineModel(json.loads(m["detectors"]), m["fusion"]).fit(self._rows(ids))
        v = (
            self.db.execute("SELECT MAX(version) FROM baselines WHERE machine=?", (machine,)).fetchone()[0]
            or 0
        ) + 1
        self.db.execute(
            "INSERT INTO baselines (machine, version, created, parent, reason, status, reading_ids, n_rows, alarm,"
            " fused_median, drift, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (machine, v, time.time() if now is None else now, m["active_version"], reason, status,
             json.dumps(ids), len(ids), mm.alarm, mm.fused_median, drift, note),
        )  # fmt: skip
        self._models[(machine, v)] = mm
        if status == "active":
            self._activate(machine, v)
        self.db.commit()
        return v

    def _activate(self, machine: str, v: int) -> None:
        self.db.execute(
            "UPDATE baselines SET status='retired' WHERE machine=? AND status='active' AND version<>?",
            (machine, v),
        )
        self.db.execute("UPDATE baselines SET status='active' WHERE machine=? AND version=?", (machine, v))
        self.db.execute(
            "UPDATE machines SET active_version=?, state='monitoring' WHERE machine=?", (v, machine)
        )

    def propose(self, machine: str, reading_ids: list[int], reason: str, note: str | None = None,
                now: float | None = None) -> int:  # fmt: skip
        """A candidate version that waits for the owner (recalibration after inspection or repair)."""
        usable = [
            r["id"]
            for r in self.db.execute(
                f"SELECT id, quality, running FROM summaries WHERE machine=? AND id IN ({','.join('?' * len(reading_ids))})",
                (machine, *reading_ids),
            )
            if json.loads(r["quality"])["ok"] and r["running"]
        ]
        if len(usable) < MIN_ROWS:
            raise ValueError(f"need at least {MIN_ROWS} usable running readings, got {len(usable)}")
        return self._new_version(machine, usable, reason, "proposed", note=note, now=now)

    def approve(self, machine: str, version: int, approved_by: str, approval_ref: str) -> None:
        """Only an owner approval activates a proposed version. The reference points at the logged approval."""
        b = self.db.execute(
            "SELECT status FROM baselines WHERE machine=? AND version=?", (machine, version)
        ).fetchone()
        if b is None or b["status"] != "proposed":
            raise ValueError(f"version {version} of {machine} is not waiting for approval")
        if not approved_by or not approval_ref:
            raise PermissionError("recalibration needs the owner's logged approval")
        self.db.execute(
            "UPDATE baselines SET approved_by=?, approval_ref=? WHERE machine=? AND version=?",
            (approved_by, approval_ref, machine, version),
        )
        self._activate(machine, version)
        self.db.commit()

    def reject(self, machine: str, version: int, note: str = "") -> None:
        self.db.execute(
            "UPDATE baselines SET status='rejected', note=? WHERE machine=? AND version=? AND status='proposed'",
            (note, machine, version),
        )
        self.db.commit()

    # -- readings ---------------------------------------------------------------------------------
    def history(self, machine: str, last: int | None = None) -> list[dict[str, Any]]:
        q = "SELECT id, reading_id, ts, source, quality, running, risk, version, clean, excluded, after_gap, agree" \
            " FROM summaries WHERE machine=? ORDER BY ts, id"  # fmt: skip
        rows = [dict(r) for r in self.db.execute(q, (machine,))]
        return rows[-last:] if last else rows

    def vectors(self, ids: list[int]) -> np.ndarray:
        return self._rows(ids)

    def operating_state(self, machine: str, last: int | None = None) -> dict[str, Any]:
        """Off / idle / loaded for the machine's last readings, from loudness alone: log10 RMS against the median of
        the active baseline's learned readings (the machine as it ran while learning, taken as loaded). Off readings
        are never scored; idle readings are never scored against the loaded normal (the operating-state gate in
        observe). Code, not a model; the cut-offs are assumptions (ASSUMPTIONS)."""
        n = int(last or self.a["state_window"])
        m = self.machine(machine)
        base = {"state": "unknown", "readings": {"off": 0, "idle": 0, "loaded": 0}, "last_drop_log10": None,
                "off_drop_log10": self.a["off_log_rms_drop"], "idle_drop_log10": self.a["idle_log_rms_drop"],
                "source": "code: edge/baseline log10 RMS vs the learned normal"}  # fmt: skip
        if m["active_version"] is None:
            return base | {"summary": "still learning this machine's normal: operating state unknown"}
        _, _, med = self._quietest(machine, int(m["active_version"]))
        rows = [r for r in self.history(machine, n * 3) if json.loads(r["quality"]).get("ok")][-n:]
        if not rows:
            return base | {"summary": "no usable reading yet: operating state unknown"}
        vecs = self._rows([r["id"] for r in rows])
        counts = {"off": 0, "idle": 0, "loaded": 0}
        drop = 0.0
        for r, v in zip(rows, vecs, strict=True):
            drop = round(med - float(v[S.log_rms][0]), 3)
            st = ("off" if not r["running"] or drop > self.a["off_log_rms_drop"]
                  else "idle" if drop >= self.a["idle_log_rms_drop"] else "loaded")  # fmt: skip
            counts[st] += 1
        last_st = ("off" if not rows[-1]["running"] or drop > self.a["off_log_rms_drop"]
                   else "idle" if drop >= self.a["idle_log_rms_drop"] else "loaded")  # fmt: skip
        word = {"off": "off (not scored)", "idle": "running but idle (quieter than its learned normal)",
                "loaded": "running loaded, as when its normal was learned"}[last_st]  # fmt: skip
        return base | {"state": last_st, "readings": counts, "last_drop_log10": drop,
                       "summary": f"{word}; last {len(rows)} readings: {counts['loaded']} loaded, "
                                  f"{counts['idle']} idle, {counts['off']} off"}  # fmt: skip

    def _store(self, machine: str, reading_id: str | None, ts: float, source: str, row: np.ndarray,
               quality: dict[str, Any], running: bool, risk: float | None, version: int | None, clean: bool,
               excluded: str | None, after_gap: bool, agree: int | None = None) -> int:  # fmt: skip
        cur = self.db.execute(
            "INSERT INTO summaries (machine, reading_id, ts, source, vec, quality, running, risk, version, clean,"
            " excluded, after_gap, agree) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (machine, reading_id, ts, source, np.asarray(row, dtype=np.float64).tobytes(), json.dumps(quality),
             int(running), risk, version, int(clean), excluded, int(after_gap), agree),
        )  # fmt: skip
        self.db.commit()
        return int(cur.lastrowid or 0)

    def _after_gap(self, machine: str, ts: float) -> bool:
        rows = self.db.execute(
            "SELECT ts FROM summaries WHERE machine=? AND running=1 AND ts<? ORDER BY ts DESC LIMIT ?",
            (machine, ts, int(self.a["settle_readings"]) + 1),
        ).fetchall()
        if not rows:
            return False
        times = [ts] + [r["ts"] for r in rows]
        gaps = np.diff(times[::-1])  # oldest -> newest
        return bool(np.any(gaps > self.a["gap_hours"] * 3600))

    def observe(
        self, machine: str, row: np.ndarray, quality: dict[str, Any], ts: float | None = None,
        source: str = "live", reading_id: str | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        """Feed one reading (summary row + autoencoder score column). Idempotent on reading_id."""
        if source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}")
        ts = time.time() if ts is None else ts
        if reading_id is not None:
            prev = self.db.execute("SELECT id FROM summaries WHERE reading_id=?", (reading_id,)).fetchone()
            if prev is not None:
                return {"duplicate": True, "id": prev["id"]}
        m = self.machine(machine)
        row = np.asarray(row, dtype=np.float64)
        if row.shape != (WIDTH,):
            raise ValueError(f"row must have {WIDTH} values")
        if not quality.get("ok", False):
            rid = self._store(machine, reading_id, ts, source, row, quality, False, None, m["active_version"],
                              False, "quality:" + ",".join(quality.get("reasons", [])), False)  # fmt: skip
            return {
                **Observation("unusable", None, m["active_version"], False, "quality", False).as_dict(),
                "id": rid,
            }

        if m["state"] == "learning":
            rid = self._store(
                machine, reading_id, ts, source, row, quality, True, None, None, True, None, False
            )
            days = (ts - m["registered"]) / 86400
            ids = [r["id"] for r in self.db.execute(
                "SELECT id FROM summaries WHERE machine=? AND clean=1 ORDER BY ts, id", (machine,))]  # fmt: skip
            if days >= m["learning_days"] and len(ids) >= MIN_ROWS:
                v = self._new_version(machine, ids, "learning_complete", "active", now=ts)
                return {**Observation("monitoring", None, v, True, None, False,
                                      events=[{"kind": "baseline_learned", "version": v, "n": len(ids)}]).as_dict(),
                        "id": rid}  # fmt: skip
            prog = {
                "day": min(int(days) + 1, int(np.ceil(m["learning_days"]))),
                "of": int(np.ceil(m["learning_days"])),
            }
            return {
                **Observation("learning", None, None, True, None, False, progress=prog).as_dict(),
                "id": rid,
            }

        model = self.model(machine)
        assert model is not None
        v = int(m["active_version"])
        gate, learned, med = self._quietest(machine, v)
        if row[S.log_rms][0] < med - self.a["off_log_rms_drop"]:
            rid = self._store(
                machine, reading_id, ts, source, row, quality, False, None, v, False, "not_running", False
            )
            return {**Observation("not_running", None, v, False, "not_running", False).as_dict(), "id": rid}

        after_gap = self._after_gap(machine, ts)
        if self.a["state_gate"] and med - float(row[S.log_rms][0]) >= self.a["idle_log_rms_drop"]:
            idle = self._idle_model(machine, gate, learned, med)
            if idle is None:
                rid = self._store(machine, reading_id, ts, source, row, quality, True, None, v, False,
                                  "idle_unscored", after_gap)  # fmt: skip
                return {**Observation("monitoring", None, v, False, "idle_unscored", after_gap).as_dict(),
                        "id": rid, "operating_state": "idle"}  # fmt: skip
            risk = float(idle.risk(row[None, :])[0])
            parts = {k: float(x[0]) for k, x in idle.parts(row[None, :]).items()}
            ag = self._agree(machine, gate, row, idle_rows=True)
            rid = self._store(machine, reading_id, ts, source, row, quality, True, risk, v, False, "idle_state",
                              after_gap, ag)  # fmt: skip
            return {**Observation("monitoring", risk, v, False, "idle_state", after_gap, parts=parts).as_dict(),
                    "id": rid, "operating_state": "idle", "agree": ag}  # fmt: skip
        parts = {k: float(x[0]) for k, x in model.parts(row[None, :]).items()}
        risk = float(model.risk(row[None, :])[0])
        ag: int | None = None
        many = self.a["learned_states"] or len(self.loads(machine, v)) > 1
        state = self.states_model(machine, v) if many else None
        if state is not None and state.k > 1:
            sc = state.score(row[None, :])
            s_i = int(sc["state"][0])
            risk, ag = float(sc["risk"][0]), int(sc["agree"][0])
            parts = {k: float(x[0]) for k, x in state.models[s_i].parts(row[None, :]).items()}
        else:
            ag = self._agree(machine, v, row)
        clean = risk < self.a["freeze_at"] and not m["hold"] and not after_gap
        excluded = None if clean else ("hold" if m["hold"] else "after_gap" if after_gap else "above_freeze")
        rid = self._store(
            machine, reading_id, ts, source, row, quality, True, risk, v, clean, excluded, after_gap, ag
        )
        events = self._drift_check(machine, v, ts) if clean else []
        return {**Observation("monitoring", risk, v, clean, excluded, after_gap, parts=parts, events=events).as_dict(),
                "id": rid, "agree": ag}  # fmt: skip

    def states_model(self, machine: str, version: int | None = None) -> OperatingStates | None:
        """The machine's learned operating states for a baseline version (None: too few readings for two)."""
        m = self.machine(machine)
        v = m["active_version"] if version is None else version
        if v is None:
            return None
        key = (machine + "#states", int(v))
        if key not in self._models:
            loads = [self._learned(machine, x) for x in self.loads(machine, int(v))]
            if not loads or (len(loads) == 1 and len(loads[0]) < 2 * MIN_ROWS):
                return None
            try:
                names = json.loads(m["detectors"])
                self._models[key] = OperatingStates.side_by_side(
                    [OperatingStates(names, m["fusion"]).fit(rows) for rows in loads]
                )
            except Exception:  # states that cannot be learned fall back to the single normal
                return None
        return self._models[key]

    def operating_states(self, machine: str) -> list[dict[str, Any]]:
        """The learned operating states of the active version (one entry = a single normal)."""
        st = self.states_model(machine) if self.a["learned_states"] else None
        return st.describe() if st is not None else []

    def cross_model(
        self, machine: str, version: int | None = None, idle_rows: bool = False
    ) -> MachineModel | None:
        """Every detector (edge/confirm.CROSS_CHECK) fitted on the same readings as the alarm model: the cross-check
        that must back an alarm. idle_rows: on the learning period's idle-band readings (the idle normal)."""
        m = self.machine(machine)
        v = m["active_version"] if version is None else version
        if v is None:
            return None
        key = (machine + ("#idle" if idle_rows else "") + "#cross", int(v))
        if key not in self._models:
            b = self.db.execute("SELECT reading_ids FROM baselines WHERE machine=? AND version=?",
                                (machine, int(v))).fetchone()  # fmt: skip
            if b is None:
                return None
            rows = self._rows(json.loads(b[0]))
            if idle_rows:
                med = float(np.median(rows[:, S.log_rms]))
                drop = med - rows[:, S.log_rms][:, 0]
                rows = rows[(drop >= self.a["idle_log_rms_drop"]) & (drop <= self.a["off_log_rms_drop"])]
            if len(rows) < MIN_ROWS:
                return None
            self._models[key] = MachineModel(list(CROSS_CHECK)).fit(rows)
        return self._models[key]

    def _agree(self, machine: str, v: int, row: np.ndarray, idle_rows: bool = False) -> int | None:
        try:
            cross = self.cross_model(machine, v, idle_rows=idle_rows)
        except Exception:  # a cross-check that cannot be fitted never blocks a reading
            return None
        return None if cross is None else int(agreement(cross, row[None, :])[0])

    def _idle_model(self, machine: str, v: int, learned: np.ndarray, med: float) -> MachineModel | None:
        """A normal fitted only on the learning period's idle-band readings, or None if it held too few."""
        key = (machine + "#idle", v)
        if key not in self._models:
            drop = med - learned[:, S.log_rms][:, 0]
            rows = learned[(drop >= self.a["idle_log_rms_drop"]) & (drop <= self.a["off_log_rms_drop"])]
            if len(rows) < MIN_ROWS:
                return None
            m = self.machine(machine)
            self._models[key] = MachineModel(json.loads(m["detectors"]), m["fusion"]).fit(rows)
        return self._models[key]

    # -- adaptation -------------------------------------------------------------------------------
    def _drift_check(self, machine: str, v: int, ts: float) -> list[dict[str, Any]]:
        if len(self.loads(machine, v)) > 1:  # the recent readings may be from either work: nothing to average
            return []
        created = self.db.execute(
            "SELECT created FROM baselines WHERE machine=? AND version=?", (machine, v)
        ).fetchone()[0]
        clean = [r["id"] for r in self.db.execute(
            "SELECT id FROM summaries WHERE machine=? AND clean=1 AND version=? AND ts>=? ORDER BY ts, id",
            (machine, v, created))]  # fmt: skip
        if not clean or len(clean) % int(self.a["adapt_every"]):
            return []
        recent = clean[-int(self.a["drift_window"]) :]
        model = self.model(machine, v)
        assert model is not None
        d = float(np.median(model.risk(self._rows(recent))))
        if abs(d) < self.a["drift_small"]:
            return [{"kind": "drift_check", "drift": round(d, 3), "result": "stable"}]
        if abs(d) >= self.a["drift_large"]:
            return [{"kind": "drift", "drift": round(d, 3), "result": "needs_owner_recalibration"}]
        flagged = [r["id"] for r in self.db.execute(
            "SELECT id FROM summaries WHERE machine=? AND version=? AND risk>=?",
            (machine, v, self.a["clear_anomaly"]))]  # fmt: skip
        m = self.machine(machine)
        cand = MachineModel(json.loads(m["detectors"]), m["fusion"]).fit(self._rows(recent))
        if flagged:
            kept = float(np.mean(cand.risk(self._rows(flagged)) >= 1.0))
            if kept < self.a["keep_flagged_share"]:
                return [{"kind": "drift", "drift": round(d, 3), "result": "rejected_would_unlearn_anomalies",
                         "kept_flagged_share": round(kept, 3)}]  # fmt: skip
        nv = self._new_version(machine, recent, "auto_drift", "active", drift=d, now=ts)
        return [{"kind": "drift", "drift": round(d, 3), "result": "adapted", "version": nv}]
