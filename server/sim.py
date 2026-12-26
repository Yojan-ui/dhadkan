"""Simulated cluster: 3 factories, 12 machines, each replaying real recordings.

Every tick, each machine plays its next held-out clip (10 s of a real MIMII /
MIMII DUE recording), the phone model scores it, and the reading is matched
against the shared registry. Readings live in node.db.

Fault modes per machine:
  normal  held-out normal clips of its source unit
  fault   held-out abnormal clips of its source unit
  onset   SYNTHETIC: abnormal mixed into normal, strength rising each tick
"""

import contextlib
import copy
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from edge import data, embed, features
from edge.runtime import EdgeModel
from edge.shared_db import open_db

from . import clip_scores, registry
from .config import CLUSTER, NODE_DB, REGISTRY_DB

ONSET_STEP = 0.1  # onset strength added per tick (3 ticks a day -> ~3 days to full)

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  tick INTEGER, ts TEXT, machine TEXT, clip TEXT, mode TEXT, mix REAL,
  score REAL, threshold REAL, risk REAL, match_cos REAL, match_level REAL,
  match_fp INTEGER, embedding TEXT);
CREATE TABLE IF NOT EXISTS state (machine TEXT PRIMARY KEY, mode TEXT, mix REAL);
CREATE TABLE IF NOT EXISTS ticks (tick INTEGER PRIMARY KEY, ts TEXT);
CREATE TABLE IF NOT EXISTS tool_calls (
  id INTEGER PRIMARY KEY, run_id TEXT, ts TEXT, actor TEXT, tool TEXT, input TEXT, output TEXT);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, run_id TEXT, ts TEXT, factory TEXT, language TEXT, body TEXT,
  ask TEXT, reply TEXT, approved INTEGER);
"""


def load_cluster(path: Path = CLUSTER) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class Cluster:
    def __init__(
        self,
        node_db: str | Path = NODE_DB,
        registry_db: str | Path = REGISTRY_DB,
        cluster: dict[str, Any] | None = None,
    ) -> None:
        self.cfg = cluster or load_cluster()
        self.machines = {m["id"]: m for m in self.cfg["machines"]}
        self.factories = {f["id"]: f for f in self.cfg["factories"]}
        self.db = open_db(node_db)
        self.db.executescript(SCHEMA)
        with contextlib.suppress(sqlite3.OperationalError):  # databases from before per-machine onset speed
            self.db.execute("ALTER TABLE state ADD COLUMN step REAL")
        for col in ("run", "sensor"):  # SIMULATED operating / sensor state (the digital twin's demo controls)
            with contextlib.suppress(sqlite3.OperationalError):
                self.db.execute(f"ALTER TABLE state ADD COLUMN {col} TEXT")
        self.reg = registry.connect(registry_db)
        self.models = {}
        self.ims: dict[str, Any] = {}  # machine -> imsdemo.ImsSource while Demo mode runs
        self._scorers = {}  # one interpreter per machine, so a reading's 12 clips score in parallel
        # DHADKAN_LOW_MEM=1 (small hosts such as Render's free 512 MB plan): one interpreter per machine type,
        # one reading at a time, and each recorded clip is scored once (its score never changes).
        self.low_mem = os.environ.get("DHADKAN_LOW_MEM", "").strip() == "1"
        self._clip_scores: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.clip_views: dict[tuple[str, str, str], str] = {}  # the screen's view of the same clips, as JSON
        # Scored when the image was built (server/clip_scores.py); without that file, on first use.
        if self.low_mem:
            self._clip_scores, self.clip_views = clip_scores.load()
        self._pool = ThreadPoolExecutor(max_workers=1 if self.low_mem else 8)
        self._pools = None
        self.card_lang: dict[str, str] = (
            {}
        )  # Demo mode's language, for this machine's yes/no card on the screen
        self._normals: dict[str, Path] = {}  # source -> the healthy clip "Play its normal" plays
        self.on_step: list[Any] = []  # callbacks(tick, {machine: (audio, result)}) after every reading
        # callbacks(machine, audio, result) while a sound is scored: they add what they measured to the result,
        # from the sound alone (they run without the server's lock, several at a time)
        self.on_sound: list[Any] = []

    # -- clips ------------------------------------------------------------
    def pools(self) -> dict[str, dict[int, list[Path]]]:
        """Held-out test clips per machine. Machines sharing a source split its clips."""
        if self._pools is None:
            by_source = {}
            for t in sorted({m["type"] for m in self.cfg["machines"]}):
                for c in data.clips_for(t):
                    if c.split == "test" and c.condition in data.HEADLINE_CONDITIONS:
                        by_source.setdefault(c.unit, {0: [], 1: []})[c.label].append(c.path)
                    elif c.split == "val" and c.label == 0:
                        self._normals.setdefault(c.unit, c.path)
            for source, clips in by_source.items():
                # "Play its normal" needs a healthy clip that no reading replays. The full recordings have one
                # (validation); the small set in the repo has only test clips, so the last healthy one is kept.
                if source not in self._normals and len(clips[0]) > 1:
                    self._normals[source] = clips[0].pop()
            sharing = {}
            for m in self.cfg["machines"]:
                sharing.setdefault(m["source"], []).append(m["id"])
            self._pools = {}
            missing = []
            for m in self.cfg["machines"]:
                if m["id"] in self.ims:  # Demo mode: this machine plays NASA IMS snapshots, not clips
                    continue
                k, i = len(sharing[m["source"]]), sharing[m["source"]].index(m["id"])
                src = by_source.get(m["source"])
                if not src or not src[0] or not src[1]:  # recordings not downloaded: no reading, no crash
                    missing.append(m["id"])
                    continue
                self._pools[m["id"]] = {lab: src[lab][i::k] or src[lab] for lab in (0, 1)}
            if missing:
                print(f"note: no recordings for {', '.join(missing)} (data/raw missing: run .\\dev.ps1 demo-data "
                      "or make demo-data); those machines send no readings")  # fmt: skip
        return self._pools

    def normal_clip(self, source: str) -> Path | None:
        """A healthy recording of this source that the readings never replay."""
        self.pools()
        return self._normals.get(source)

    def has_clips(self, mid: str) -> bool:
        """Demo-mode machines play IMS; the others need their recordings in data/raw."""
        return mid in self.ims or mid in self.pools()

    def model(self, mtype: str) -> EdgeModel:
        if mtype not in self.models:
            self.models[mtype] = EdgeModel(mtype)
        return self.models[mtype]

    # -- state ------------------------------------------------------------
    def tick_no(self) -> int:
        r = self.db.execute(
            "SELECT MAX(t) FROM (SELECT MAX(tick) AS t FROM readings UNION ALL SELECT MAX(tick) FROM ticks)"
        ).fetchone()[0]
        return -1 if r is None else r

    def now(self, tick: int | None = None) -> datetime:
        tick = self.tick_no() if tick is None else tick
        start = datetime.fromisoformat(self.cfg["start"])
        return start + timedelta(hours=self.cfg["tick_hours"] * max(tick, 0))

    def mode(self, mid: str) -> tuple[str, float]:
        r = self.db.execute("SELECT mode, mix FROM state WHERE machine=?", (mid,)).fetchone()
        return (r["mode"], r["mix"]) if r else ("normal", 0.0)

    def set_mode(self, mid: str, mode: str, mix: float = 0.0, step: float = ONSET_STEP) -> None:
        """`step`: onset strength added per reading (SYNTHETIC onset only)."""
        run, sensor = self.operating(mid)
        self.db.execute(
            "INSERT OR REPLACE INTO state (machine, mode, mix, step, run, sensor) VALUES (?,?,?,?,?,?)",
            (mid, mode, mix, step, run, sensor),
        )
        self.db.commit()

    def operating(self, mid: str) -> tuple[str, str]:
        """(run, sensor): 'running'|'stopped' and 'ok'|'lost'. SIMULATED controls; default running and ok."""
        r = self.db.execute("SELECT run, sensor FROM state WHERE machine=?", (mid,)).fetchone()
        return ((r["run"] or "running"), (r["sensor"] or "ok")) if r else ("running", "ok")

    def set_operating(self, mid: str, run: str | None = None, sensor: str | None = None) -> tuple[str, str]:
        """A stopped machine and a machine whose sensor is lost both produce no reading; the difference is
        what is known: stopped is confirmed (the owner or the machine's own quiet reading said so), a lost
        sensor means nothing is known since the last reading."""
        if run not in (None, "running", "stopped") or sensor not in (None, "ok", "lost"):
            raise ValueError("run: running|stopped, sensor: ok|lost")
        cur_run, cur_sensor = self.operating(mid)
        mode, mix = self.mode(mid)
        row = self.db.execute("SELECT step FROM state WHERE machine=?", (mid,)).fetchone()
        self.db.execute(
            "INSERT OR REPLACE INTO state (machine, mode, mix, step, run, sensor) VALUES (?,?,?,?,?,?)",
            (mid, mode, mix, row["step"] if row else ONSET_STEP, run or cur_run, sensor or cur_sensor),
        )
        self.db.commit()
        return self.operating(mid)

    def reset(self) -> None:
        self.db.executescript(
            "DELETE FROM readings; DELETE FROM state; DELETE FROM tool_calls; DELETE FROM messages;"
            " DELETE FROM ticks;"
        )
        self.reg.executescript("DELETE FROM fingerprints; DELETE FROM weak_labels;")
        self.db.commit()
        self.reg.commit()

    # -- one tick ---------------------------------------------------------
    def audio(self, mid: str, tick: int, mode: str, mix: float) -> tuple[np.ndarray, str]:
        """Rebuild the exact 10 s the machine played at `tick` (also used for spectrograms)."""
        if mid in self.ims:  # Demo mode: a real run-to-failure, read from NASA IMS snapshots
            return self.ims[mid].audio(tick), self.ims[mid].clip(tick)
        if mid not in self.pools():
            raise FileNotFoundError(f"no recordings for {mid}: run .\\dev.ps1 demo-data (or make demo-data)")
        pool = self.pools()[mid]
        normal = pool[0][tick % len(pool[0])]
        if mode == "normal":
            return features.load(normal), normal.name
        abnormal = pool[1][tick % len(pool[1])]
        if mode == "fault":
            return features.load(abnormal), abnormal.name
        audio = features.onset_mix(features.load(normal), features.load(abnormal), mix)
        return audio, f"{normal.name} + {mix:.1f} x {abnormal.name}"

    def next_mode(self, mid: str) -> tuple[str, float]:
        mode, mix = self.mode(mid)
        if mode == "onset":
            row = self.db.execute("SELECT step FROM state WHERE machine=?", (mid,)).fetchone()
            step = row["step"] if row and row["step"] is not None else ONSET_STEP
            mix = min(1.0, mix + step)
            self.set_mode(mid, "onset", mix, step)
        return mode, (1.0 if mode == "fault" else mix)

    def scorer(self, mid: str) -> EdgeModel:
        if self.low_mem:
            return self.model(self.machines[mid]["type"])
        if mid not in self._scorers:
            self._scorers[mid] = EdgeModel(self.machines[mid]["type"])
        return self._scorers[mid]

    def step(self) -> dict[str, tuple[np.ndarray, dict[str, Any]]]:
        """Play and score one reading per machine. Returns {machine: (audio, score_audio result)}."""
        plan = self.plan()
        return self.save(plan, self.play(plan))

    # The three parts of a reading. Scoring takes seconds on a small server, so the live server holds its lock
    # for the first and the last only (server/app.py, Live._reading), and pages keep opening meanwhile.
    def plan(self) -> dict[str, Any]:
        """The next reading: its time, and what each machine plays."""
        tick = self.tick_no() + 1
        # a stopped machine makes no sound to score, a lost sensor sends nothing, and a machine whose
        # recordings are not installed has nothing to replay
        live = [
            mid for mid in self.machines if self.operating(mid) == ("running", "ok") and self.has_clips(mid)
        ]
        return {
            "tick": tick,
            "ts": self.now(tick).isoformat(timespec="minutes"),
            "modes": {mid: self.next_mode(mid) for mid in live},
        }

    def clip_key(self, mid: str, clip: str, mode: str) -> tuple[str, str, str] | None:
        """What a small server may remember this reading by. None: every reading is new (always so on a computer)."""
        if not self.low_mem or mid in self.ims or mode == "onset":  # onset mixes change every reading
            return None
        return (self.machines[mid]["source"], clip, mode)

    def hear(self, mid: str, tick: int, audio: np.ndarray) -> dict[str, Any]:
        """Score one 10 s sound, and let the listeners measure it."""
        ims = self.ims.get(mid)
        r = ims.result(tick) if ims else self.scorer(mid).score_audio(audio, self.machines[mid]["source"])
        for listen in self.on_sound:
            listen(mid, audio, r)
        return r

    def play(self, plan: dict[str, Any]) -> dict[str, tuple[str, np.ndarray, dict[str, Any]]]:
        """{machine: (clip, audio, result)}. Sound and models only: no database, nothing shared is changed."""

        def one(item: tuple[str, tuple[str, float]]) -> tuple[str, np.ndarray, dict[str, Any]]:
            mid, (mode, mix) = item
            audio, clip = self.audio(mid, plan["tick"], mode, mix)
            key = self.clip_key(mid, clip, mode)
            if key is None:
                return clip, audio, self.hear(mid, plan["tick"], audio)
            if key not in self._clip_scores:
                self._clip_scores[key] = self.hear(mid, plan["tick"], audio)
            return clip, audio, copy.deepcopy(self._clip_scores[key])

        return dict(zip(plan["modes"], self._pool.map(one, plan["modes"].items()), strict=True))

    def save(
        self, plan: dict[str, Any], played: dict[str, tuple[str, np.ndarray, dict[str, Any]]]
    ) -> dict[str, tuple[np.ndarray, dict[str, Any]]]:
        """Compare with the registry, write the readings and tell the callbacks."""
        tick, ts = plan["tick"], plan["ts"]
        out = {}
        self.db.execute(
            "INSERT OR REPLACE INTO ticks VALUES (?,?)", (tick, ts)
        )  # the clock moves even if all are quiet
        for mid, (clip, audio, r) in played.items():
            if self.operating(mid) != ("running", "ok"):
                continue  # stopped, or its sensor went, while the sound was scored
            m = self.machines[mid]
            mode, mix = plan["modes"][mid]
            em = self.model(m["type"])
            out[mid] = (audio, r)
            cos, level, fp_id = None, None, None
            matches = (
                registry.match(self.reg, m["type"], r["embedding"], exclude_machine=mid)
                if r["embedding"]
                else []
            )
            if matches:
                best = matches[0]
                fp = next(
                    f for f in registry.fingerprints(self.reg, m["type"]) if f["id"] == best["fingerprint_id"]
                )
                cos, fp_id = best["cosine"], best["fingerprint_id"]
                level = em.match_level(m["source"], fp["embedding"])
            self.db.execute(
                "INSERT INTO readings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    tick,
                    ts,
                    mid,
                    clip,
                    mode,
                    mix,
                    r["score"],
                    r["threshold"],
                    r["risk"],
                    cos,
                    level,
                    fp_id,
                    json.dumps(r["embedding"]),
                ),
            )
        self.db.commit()
        for cb in self.on_step:
            cb(tick, out)
        return out

    # -- queries ----------------------------------------------------------
    def changes(self) -> tuple[Any, ...]:
        """Different whenever a reading, a state, a fingerprint or the clock's setup has changed, whichever connection
        wrote it: what was worked out for one value holds until the next (server/app.py, Live.ranking)."""
        marks = [v for db in (self.db, self.reg)
                 for v in (db.total_changes, db.execute("PRAGMA data_version").fetchone()[0])]  # fmt: skip
        return (*marks, *(self.cfg.get(k) for k in ("start", "tick_hours", "learning_days")), len(self.ims),
                *((m["source"], m["name"]) for m in self.machines.values()))  # fmt: skip

    def history(self, mid: str, last: int | None = None) -> list[dict[str, Any]]:
        q = "SELECT * FROM readings WHERE machine=? ORDER BY tick"
        rows = [dict(r) for r in self.db.execute(q, (mid,))]
        return rows[-last:] if last else rows

    def confirmed_embedding(self, mid: str, last: int = 4) -> list[float]:
        """Fingerprint from a machine's last few readings (the ones the owner confirmed)."""
        embs = [json.loads(r["embedding"]) for r in self.history(mid, last)]
        return embed.fingerprint(np.array(embs)).tolist()
