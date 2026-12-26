"""Live server for the web dashboard: the simulated cluster over HTTP + WebSocket.

    uvicorn dhadkan.live:create_app --factory --port 8600    # also serves web/dist if built

Every 0.5 s the WebSocket sends, per machine, the slice of its latest 10 s
reading under the play cursor: log-mel column, the 1 s window's anomaly score
over that machine's alarm level, and loudness. A reading is one real clip
scored by the exported .tflite model (sim.Cluster.step); nothing here makes
numbers up. State snapshots and discrete events (fault, label, fingerprint
published, early match, agent tool calls, route, owner reply) go out when they
happen.

Demo replay: resets, then plays one reading every 10 s (one clip in real time)
with a scripted fault on A-F1 at 0:40, the owner's voice note transcribed by
local Whisper, the fingerprint published, a SYNTHETIC onset on B-F1, and the
rules agent once B-F1 matches (or after 20 readings).
"""

import asyncio
import base64
import copy
import hashlib
import io
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import librosa
import numpy as np
import soundfile as sf
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from edge import adapt, embed, features
from edge.config import HOP, MODELS, N_MELS, SR
from edge.config import latest_eval as merged_eval
from edge.outbox import Outbox
from edge.runtime import EdgeModel

from . import (
    agent,
    auth,
    costs,
    diagnosis,
    folk,
    forecast,
    private,
    provider,
    public,
    registry,
    report,
    route,
)
from . import explain as sound
from .config import NODE_DB, VOICE_NOTE, WEB_DIST
from .notify import env, whatsapp
from .owner_alerts import ALERT_DIR, OwnerAlerts
from .sim import Cluster

SLICES = 20  # 10 s reading -> 20 slices of 0.5 s (the 2 Hz stream)
FRAME_S = 0.5
SEND_TIMEOUT_S = 2.0
FAULT_MACHINE, SIMILAR_MACHINE = "A-F1", "B-F1"
IMS_MACHINE = "A-G1"  # Loom 1: Demo mode plays the NASA IMS bearing failure as its motor bearing
REPLAY_FAULT_AT, REPLAY_LABEL_AT, REPLAY_PUBLISH_AT, REPLAY_MAX = 4, 5, 7, 20  # live readings
# Before the live part, the replay records 14 simulated days (fast) in which A-F1's
# bearing sound grows slowly: a SYNTHETIC onset from day 6, +0.03 strength per reading.
SEED_DAYS, SEED_ONSET_AT, SEED_ONSET_STEP = 14, 15, 0.03
TIME_MACHINE_DAYS = 14


def _wav(audio: np.ndarray) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, audio, SR, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def latest_eval() -> dict[str, Any] | None:
    ev, _ = merged_eval()
    if ev is None:
        return None
    out = {
        "run_id": ev["run_id"],
        "code_sha256": ev["code_sha256"][:12],
        "assumptions": ev["assumptions"],
        "types": {},
    }
    for t, rep in ev["types"].items():
        out["types"][t] = {
            "headline": rep["headline_condition"],
            "conditions": {
                c: m
                and {
                    k: m.get(k)
                    for k in ("auc", "pauc", "n_normal", "n_anomalous", "false_alarm_rate", "detection_rate")
                }
                for c, m in rep["conditions"].items()
            },
            "per_unit": rep["per_unit"],
            "registry": [
                {
                    "from": r["from"],
                    "to": r["to"],
                    "case": r["case"],
                    "false_flags": r["registry_false_flag_rate"],
                    **r["by_mix"]["0.25"],
                }
                for r in rep["registry_transfer"]
            ],
            "tflite": rep["tflite"],
        }
    return out


def slices(audio: np.ndarray, r: dict[str, Any], em: EdgeModel) -> dict[str, Any]:
    """One reading -> SLICES x (log-mel column, window risk, loudness), plus band deviations."""
    mel = features.log_mel(audio)
    z = (mel - em.mu) / em.sd  # vs the model's training normal
    n_fr = mel.shape[1]
    step = int(0.5 * SR / HOP)
    spec, risk, energy = [], [], []
    for i in range(SLICES):
        a = int(i * n_fr / SLICES)
        b = max(int((i + 1) * n_fr / SLICES), a + 1)
        spec.append(np.clip((z[:, a:b].mean(axis=1) + 3) / 6, 0, 1).round(3).tolist())
        w = int(np.clip(round(((a + b) / 2 - 16) / step), 0, len(r["window_errors"]) - 1))
        risk.append(round(r["window_errors"][w] / r["threshold"], 3))
        seg = audio[int(i * FRAME_S * SR) : int((i + 1) * FRAME_S * SR)]
        energy.append(round(float(10 * np.log10(np.mean(seg**2) + 1e-12)), 1))
    return {"spec": spec, "risk": risk, "energy": energy, "band_z": np.round(r["band_z"], 2).tolist()}


class Live:
    """Owns the cluster, the per-reading analysis the stream plays, and the event list."""

    def __init__(self, node_db: Path | None = None, registry_db: Path | None = None) -> None:
        kw = {k: v for k, v in (("node_db", node_db), ("registry_db", registry_db)) if v}
        self.c = Cluster(**kw)
        self.lock = threading.RLock()
        # one reading at a time, and no reset or change of demo halfway through one. Taken before `lock`, never
        # after it. Pages do not wait for it, so they open while a reading is being scored (see _reading).
        self.reading_lock = threading.RLock()
        # fingerprints leave the factory through the phone's outbox; `link_up` simulates signal
        self.link_up = True
        self.outbox = Outbox(Path(node_db or NODE_DB).with_name("outbox.db"), self._send)
        self.alerts = OwnerAlerts(self, node_db)
        from .factory.flow import Flow

        self.flow = Flow(self)  # who gets which WhatsApp per stage (server/factory/contacts.yaml)
        self.demo: dict[str, Any] = {"on": False, "phase": "off",
                                     "name": (self.c.cfg.get("demo_machine_name") or {}).get("name")}  # fmt: skip
        self.last_agent: dict[str, Any] | None = None  # the owner agent's last run (timeline, checklist)
        self._ims_saved: dict[str, Any] | None = None
        self._ims_names: dict[str, dict[str, Any]] = {}
        self.cache = {}  # machine -> analysis of its latest reading
        # Demo mode's machine -> what belongs to earlier runs (_close_demo_repairs)
        self.earlier: dict[str, dict[str, Any]] = {}
        self._ranked: tuple[Any, list[dict[str, Any]]] | None = None  # see ranking()
        self._readings: dict[tuple[str, int], dict[str, Any]] = {}  # rebuilt past readings (LRU-ish)
        self._explained: dict[tuple[str, int], dict[str, Any]] = {}
        self.tick = -1  # tick of the cached analysis (read by the stream without the DB)
        self.cursor = 0
        self.events, self.seq = [], 0
        self.version = 0
        self._snap: dict[str, Any] | None = None  # last state(), served while the lock is busy
        self.pending_label = None
        self.replay: dict[str, Any] = {"on": False, "started": None, "phase": "off", "progress": 0.0}
        self._seed_run = 0  # goes up when a replay ends, so a recording still in its thread knows to stop
        self.prev_status = {}
        self.mel_hz = librosa.mel_frequencies(N_MELS + 2, fmin=0, fmax=SR / 2)[1:-1].tolist()
        with self.lock:
            # A Demo-mode run (NASA IMS readings on Loom 1) cannot be resumed after a restart: its source is
            # gone, so its readings would be scored as the wrong machine. Start clean instead.
            if self.c.db.execute("SELECT 1 FROM readings WHERE mode='ims' LIMIT 1").fetchone():
                self.reset()
            if self.c.tick_no() >= 0:
                self._analyse()
                self.prev_status = {r["machine_id"]: r["status"] for r in self.ranking()}

    # -- analysis of the latest reading -------------------------------------
    def _reading(self) -> dict[str, dict[str, Any]]:
        """One reading of every machine: planned and saved under the lock, scored without it (that is the slow
        part). Returns the per-slice views of what was scored."""
        with self.reading_lock:
            with self.lock:
                plan = self.c.plan()
            played = self.c.play(plan)
            views = {
                mid: self._view(mid, clip, plan["modes"][mid][0], audio, r)
                for mid, (clip, audio, r) in played.items()
            }
            with self.lock:
                self.c.save(plan, played)
            return views

    def _view(self, mid: str, clip: str, mode: str, audio: np.ndarray, r: dict[str, Any]) -> dict[str, Any]:
        """slices(), and on a small server once per clip: the same sound always looks the same."""
        em, key = self.c.model(self.c.machines[mid]["type"]), self.c.clip_key(mid, clip, mode)
        if key is None:
            return slices(audio, r, em)
        if key not in self.c.clip_views:
            self.c.clip_views[key] = json.dumps(slices(audio, r, em))
        view: dict[str, Any] = json.loads(self.c.clip_views[key])
        return view

    def _analyse(self, views: dict[str, dict[str, Any]] | None = None) -> None:
        """Per-slice view of the latest reading. `views`: the ones _reading() made."""
        tick = self.c.tick_no()
        feed = getattr(getattr(self, "brain", None), "feed", None)
        for mid, m in self.c.machines.items():
            if feed is not None and feed.is_live(mid):
                continue  # the live recorder's clip is in the cache already
            if self.c.operating(mid) != ("running", "ok") or not self.c.history(mid, 1):
                self.cache.pop(mid, None)  # nothing live: never stream an old reading as if it were now
                continue
            view = (views or {}).get(mid)
            if view is None:
                row = self.c.history(mid, 1)[0]
                audio, _ = self.c.audio(mid, tick, row["mode"], row["mix"])
                view = slices(audio, self._score(mid, tick, audio), self.c.model(m["type"]))
            self.cache[mid] = {"tick": tick, **view}
        self.tick, self.cursor = tick, 0

    def _score(self, mid: str, tick: int, audio: np.ndarray) -> dict[str, Any]:
        if mid in self.c.ims:
            return self.c.ims[mid].result(tick)
        return self.c.scorer(mid).score_audio(audio, self.c.machines[mid]["source"])

    # -- state ----------------------------------------------------------------
    def ranking(self) -> list[dict[str, Any]]:
        """Every machine's risk, worst first. One reading asks for it half a dozen times (the screen, the messages, the
        planner), so it is worked out once per change; the caller gets a copy of its own."""
        with self.lock:
            now = self.c.changes()
            if self._ranked is None or self._ranked[0] != now:
                rows = agent.Tools(self.c, "view", "live").get_risk_ranking() if self.c.tick_no() >= 0 else []
                self._ranked = (now, rows)
            return copy.deepcopy(self._ranked[1])

    def event(self, kind: str, **data_: Any) -> None:
        with self.lock:
            self._event(kind, **data_)

    def _event(self, kind: str, **data_: Any) -> None:
        self.seq += 1
        self.events.append(
            {
                "seq": self.seq,
                "kind": kind,
                "clock": self.c.now().isoformat(timespec="minutes"),
                "replay_t": self.replay_t(),
                **data_,
            }
        )
        self.events = self.events[-60:]
        self.version += 1

    def replay_t(self) -> float | None:
        s = self.replay["started"]
        return None if s is None else round(time.monotonic() - s, 1)

    def route(self) -> dict[str, Any] | None:
        row = self.c.db.execute(
            "SELECT output, ts FROM tool_calls WHERE tool='plan_technician_route' " "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        p = json.loads(row["output"])
        tech, cfg = self.c.cfg["technician"], self.c.cfg
        ids = [s.split()[0] for s in p["stops"]]
        stops = [
            {
                "id": i,
                "xy_km": self.c.factories[self.c.machines[i]["factory"]]["xy_km"],
                "service_h": cfg["service_hours"][self.c.machines[i]["type"]],
            }
            for i in ids
        ]
        start = datetime.fromisoformat(f"{p['date']}T{tech.get('day_start', '09:00')}")
        tl = route.timeline(stops, tech["xy_km"], cfg["road_kmph"], start)
        now = self.c.now()
        return {
            **p,
            "planned_at": row["ts"],
            "base_xy": tech["xy_km"],
            "legs": [
                {
                    "machine": s["id"],
                    "factory": self.c.machines[s["id"]]["factory"],
                    "xy_km": st["xy_km"],
                    "arrive": s["arrive"].isoformat(timespec="minutes"),
                    "leave": s["leave"].isoformat(timespec="minutes"),
                    "passed": s["leave"] <= now,
                }
                for s, st in zip(tl, stops, strict=False)
            ],
            "not_today_ids": [s.split()[0] for s in p["not_today"]],
        }

    def messages(self) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self.c.db.execute("SELECT * FROM messages ORDER BY id")]
        drafts = {}
        for t in self.c.db.execute(
            "SELECT run_id, input, output FROM tool_calls WHERE tool='draft_owner_alert'"
        ):
            out = json.loads(t["output"])
            if "text" in out:
                drafts[(t["run_id"], out["text"])] = out.get("text_en")
        for r in rows:
            r["machine"], r["visit_day"] = r["ask"].split("|")
            r["text_en"] = drafts.get((r["run_id"], r["body"]))
        return rows

    def state(self) -> dict[str, Any]:
        """The cluster as the screen shows it. While a reading is being scored (the lock is held; on a small
        server that takes many seconds), callers get the last snapshot instead of waiting: a page opened then
        shows at once, and the 2 Hz stream keeps playing instead of freezing until the scoring ends."""
        if not self.lock.acquire(blocking=False):
            if self._snap is not None:
                return self._snap
            self.lock.acquire()
        try:
            self._snap = self._state()
            return self._snap
        finally:
            self.lock.release()

    def _state(self) -> dict[str, Any]:
        with self.lock:
            rank = {r["machine_id"]: r for r in self.ranking()}
            machines = []
            for mid, m in self.c.machines.items():
                hist = self.c.history(mid)
                last = hist[-1] if hist else None
                mode, mix = self.c.mode(mid)
                r = rank.get(mid, {})
                machines.append(
                    {
                        **{
                            k: m[k]
                            for k in ("id", "factory", "name", "name_local", "type", "source", "shape")
                        },
                        "mode": mode,
                        "mix": mix,
                        "risk3": r.get("risk"),
                        "status": r.get("status", "no_data"),
                        "days_rising": r.get("days_rising", 0),
                        "known_fault": r.get("known_fault"),
                        "learning": r.get("learning"),
                        "fault_name": self._fault_name(mid, r.get("known_fault")),
                        "registry": r.get("registry"),
                        "forecast": self._forecast(mid, hist),
                        "rupees_at_risk": r.get("rupees_at_risk", 0),
                        "latest": last
                        and {
                            k: last[k]
                            for k in (
                                "tick",
                                "ts",
                                "clip",
                                "score",
                                "threshold",
                                "risk",
                                "match_cos",
                                "match_level",
                                "mode",
                                "mix",
                            )
                        },
                        "history": [
                            {
                                "tick": h["tick"],
                                "ts": h["ts"],
                                "risk": round(h["risk"], 3),
                                "match": h["match_cos"] is not None and h["match_cos"] > h["match_level"],
                            }
                            for h in hist
                        ],
                        "band_z": self.cache.get(mid, {}).get("band_z"),
                        "operating": self._operating(mid, last),
                        "maintenance": self._maintenance(mid),
                    }
                )
            feed = getattr(getattr(self, "brain", None), "feed", None)
            for m in machines:  # a machine the live recorder feeds: its view comes from its live readings
                live = feed is not None and feed.is_live(m["id"])
                m.update(feed.twin_entry(m["id"]) if live else {"live": None})
                if live:
                    m["band_z"] = (self.cache.get(m["id"]) or {}).get("band_z")
            calls = [
                dict(r)
                for r in self.c.db.execute(
                    "SELECT id, run_id, ts, actor, tool, input, output FROM tool_calls ORDER BY id DESC LIMIT 40"
                )
            ]
            return {
                "version": self.version,
                "tick": self.c.tick_no(),
                "clock": self.c.now().isoformat(timespec="minutes") if self.c.tick_no() >= 0 else None,
                "tick_hours": self.c.cfg["tick_hours"],
                "machines": machines,
                "fingerprints": registry.fingerprints(self.c.reg),
                "pending_label": self.pending_label,
                "messages": self.messages(),
                "route": self.route(),
                "tool_calls": calls,
                "events": self.events,
                "replay": {**self.replay, "started": None, "t": self.replay_t()},
                "link": {"up": self.link_up, "pending": len(self.outbox.pending())},
                "alerts": self.alerts.notifier.recent(20),
                "whatsapp": {"provider": self.alerts.provider, "link": self.alerts.link()},
                "demo": self.demo,
            }

    def reading(self, mid: str, tick: int | None = None) -> dict[str, Any]:
        """Rebuild one past reading exactly (same clips, same mix) and slice it like the live stream."""
        with self.lock:
            hist = self.c.history(mid)
            if not hist:
                raise HTTPException(404, "no reading yet")
            row = hist[-1] if tick is None else next((h for h in hist if h["tick"] == tick), None)
            if row is None:
                raise HTTPException(404, f"no reading {tick} for {mid}")
            key = (mid, row["tick"])
            if key not in self._readings:
                audio, _ = self.c.audio(mid, row["tick"], row["mode"], row["mix"])
                r = self._score(mid, row["tick"], audio)
                self._readings[key] = slices(audio, r, self.c.model(self.c.machines[mid]["type"]))
                if len(self._readings) > 256:
                    self._readings.pop(next(iter(self._readings)))
            return {
                "machine": mid,
                "tick": row["tick"],
                "ts": row["ts"],
                "mode": row["mode"],
                "mix": row["mix"],
                "clip": row["clip"],
                "score": row["score"],
                "threshold": row["threshold"],
                "risk": row["risk"],
                **{k: v for k, v in self._readings[key].items() if k != "risk"},
                "risk_slices": self._readings[key]["risk"],
            }

    def _forecast(self, mid: str, hist: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not hist:
            return None
        src = self.c.machines[mid]["source"]
        est = forecast.public(forecast.from_history(hist, self.c.cfg["tick_hours"], src))
        return {**est, "fault_level_clips": forecast.fault_levels().get(src, {}).get("n")}

    def history(self, mid: str, days: float = TIME_MACHINE_DAYS) -> dict[str, Any]:
        """Each reading of the last `days`, with the status and estimate as they stood at that moment."""
        with self.lock:
            hist = self.c.history(mid)
        m, th = self.c.machines[mid], self.c.cfg["tick_hours"]
        learn_days = self.c.cfg.get("learning_days", adapt.LEARNING_DAYS)
        rows = []
        for i, h in enumerate(hist):
            risk3, _, status = agent.status_of(hist[max(0, i - 2) : i + 1])
            days_in = (h["tick"] - hist[0]["tick"] + 1) * th / 24
            if not m["source"].startswith("ims/") and adapt.learning_progress(days_in, learn_days):
                status = "learning"  # as the screen showed it then: no alarms before it knows its normal
            rows.append(
                {
                    "tick": h["tick"],
                    "ts": h["ts"],
                    "risk": round(h["risk"], 3),
                    "risk3": round(risk3, 3),
                    "status": status,
                    "mode": h["mode"],
                    "mix": round(h["mix"], 3),
                    "match": h["match_cos"] is not None and h["match_cos"] > h["match_level"],
                }
            )
        keep = int(days * 24 / th)
        shown = rows[-keep:]  # the marks belong to the readings on the chart
        warn = next((r for r in shown if r["status"] in ("alarm", "early_match")), None)
        broke = next((r for r in shown if r["mode"] == "fault" or r["mix"] >= 1.0), None)
        for i in range(max(0, len(rows) - keep), len(rows)):
            rows[i]["forecast"] = forecast.public(forecast.from_history(hist[: i + 1], th, m["source"]))
        return {
            "machine": mid,
            "days": days,
            "tick_hours": th,
            "rows": rows[-keep:],
            "first_warning": warn and {k: warn[k] for k in ("tick", "ts", "status")},
            "fault_sound": broke and {k: broke[k] for k in ("tick", "ts", "mode", "mix")},
            "fault_level": forecast.fault_levels().get(m["source"])
            or {"level": forecast.EXTRA.get(m["source"], {}).get("level"), "healthy": None, "n": None},
        }

    def _audio_of(self, mid: str, row: dict[str, Any]) -> np.ndarray:
        audio, _ = self.c.audio(mid, row["tick"], row["mode"], row["mix"])
        return audio

    def explain(self, mid: str) -> dict[str, Any]:
        """Why this machine is flagged, by sound: band, change vs its earliest normal reading, words."""
        with self.lock:
            hist = self.c.history(mid)
            if not hist:
                raise HTTPException(404, "no reading yet")
            now = hist[-1]
            key = (mid, now["tick"])
            if key in self._explained:
                return self._explained[key]
            before = next((h for h in hist if h["mode"] == "normal"), None)
            m = self.c.machines[mid]
            now_audio = self._audio_of(mid, now)
            if mid in self.c.ims:  # vibration: compare each band with the bearing's own first reading
                before = hist[0]
                b_mel = features.log_mel(self._audio_of(mid, before))
                band_z = (
                    (features.log_mel(now_audio).mean(axis=1) - b_mel.mean(axis=1))
                    / (b_mel.std(axis=1) + 1e-6)
                ).tolist()
            else:
                band_z = self.c.scorer(mid).score_audio(now_audio, m["source"])["band_z"]
            if before is None or before["tick"] == now["tick"]:
                out: dict[str, Any] = {"status": "no_normal_reading"}
            else:
                out = sound.explain(now_audio, self._audio_of(mid, before), band_z, self.mel_hz)
            fp = next((f for f in reversed(registry.fingerprints(self.c.reg)) if f["machine"] == mid), None)
            rank = next((x for x in self.ranking() if x["machine_id"] == mid), {})
            out.update(
                machine=mid,
                now={k: now[k] for k in ("tick", "ts", "clip", "mode", "mix")},
                before=before and {k: before[k] for k in ("tick", "ts", "clip", "mode", "mix")},
                owner_said=(fp or (rank.get("registry") or {})).get("owner_label"),
                fault=rank.get("known_fault"),
            )
            self._explained[key] = out
            return out

    def explain_clip(self, mid: str, which: str) -> np.ndarray:
        ex = self.explain(mid)
        if ex.get("status") != "ok":
            raise HTTPException(404, "no clear band to play")
        row = ex["now"] if which == "now" else ex["before"]
        with self.lock:
            audio = self._audio_of(mid, row)
        return sound.cut(audio, ex["start_s"])

    def savings(self, factory: str) -> dict[str, Any]:
        """Numbers for the owner's savings report: approved visits, each counted once, and what is at risk now."""
        if factory not in self.c.factories:
            raise HTTPException(404, "unknown factory")
        with self.lock:
            f = self.c.factories[factory]
            rank = {r["machine_id"]: r for r in self.ranking()}
            route = self.route()
            legs = {leg["machine"]: leg for leg in (route or {}).get("legs", [])}
            visits, seen = [], set()
            for msg in self.messages():
                mid = msg["machine"]
                if msg["factory"] != factory or msg["approved"] != 1 or mid in seen:
                    continue
                seen.add(mid)
                m = self.c.machines[mid]
                h = self.history(mid)
                r = rank.get(mid, {})
                cost = costs.breakdown(
                    factory, m["type"], r.get("known_fault"), self.c.cfg["service_hours"][m["type"]]
                )
                reg = r.get("registry") or {}
                if (h["first_warning"] or {}).get("status") == "early_match":
                    fault = (reg.get("fault") or "a").replace("_", " ")
                    how = f"sounded like the {fault} fault confirmed at {reg.get('from_area', 'another factory')}, before its own alarm"
                else:
                    how = "its own sound crossed its alarm level"
                    if r.get("known_fault"):
                        how += f"; owner's word: {r['known_fault'].replace('_', ' ')}"
                visits.append(
                    {
                        "machine": mid,
                        "name": m["name"],
                        "first_warning": h["first_warning"] and h["first_warning"]["ts"].replace("T", " "),
                        "how": how,
                        "visit": (legs.get(mid) or {}).get("arrive", msg["visit_day"]).replace("T", " "),
                        **cost,
                    }
                )
            keys = ("output_inr", "part_markup_inr", "wages_inr", "saved_inr", "downtime_avoided_h")
            totals = {k: sum(v[k] for v in visits) for k in keys}
            watch = []
            for mid, m in self.c.machines.items():
                if m["factory"] != factory or mid not in rank:
                    continue
                est = rank[mid]["days_to_fault_level"]
                days = {
                    "estimate": (
                        ("likely today" if est["high"] <= 0.5 else f"likely {est['low']}-{est['high']} days")
                        if est.get("high") is not None
                        else f"at least {est['low']} days"
                    ),
                    "at_fault_level": "sounds like its recorded fault now",
                    "no_trend": "no upward trend",
                    "too_few": "too few readings yet",
                    "not_separable": "no estimate: faults score below alarm here",
                }[est["status"]]
                watch.append(
                    {
                        "machine": mid,
                        "name": m["name"],
                        "status": rank[mid]["status"],
                        "days": days,
                        "rupees_at_risk": rank[mid]["rupees_at_risk"],
                    }
                )
            c = costs.load()
            first, last = self.c.now(0), self.c.now()
            month = last.strftime("%B %Y")
            period = (
                f"{month} (month to date: readings {first:%d %b} - {last:%d %b %Y})"
                if first.month == last.month
                else f"readings {first:%d %b %Y} - {last:%d %b %Y}"
            )
            return {
                "factory": f,
                "period_label": period,
                "visits": visits,
                "totals": totals,
                "watch": watch,
                "assumptions": [
                    ("lost output per hour, this factory", f"Rs {c['output_per_hour_inr'][factory]:,}"),
                    (
                        "unplanned downtime (pump / blower / gearbox)",
                        " / ".join(
                            f"{c['unplanned_downtime_hours'][t]} h" for t in ("pump", "fan", "gearbox")
                        ),
                    ),
                    (
                        "idle workers (pump / blower / gearbox)",
                        " / ".join(str(c["workers_idle"][t]) for t in ("pump", "fan", "gearbox")),
                    ),
                    ("wage per worker-hour", f"Rs {c['wage_per_hour_inr']}"),
                    (
                        "emergency part markup",
                        f"{round(c['emergency_part_markup'] * 100)}% on MOCK dealer prices",
                    ),
                    (
                        "planned service time",
                        " / ".join(f"{self.c.cfg['service_hours'][t]} h" for t in ("pump", "fan", "gearbox")),
                    ),
                ],
                "generated": time.strftime("%Y-%m-%d %H:%M"),
                "source": "node.db (readings, messages), registry.db, data/sim/costs.json",
            }

    def _operating(self, mid: str, last: dict[str, Any] | None) -> dict[str, Any]:
        """Running and sensor state for the twin. `running` is None when nothing is known (sensor lost)."""
        run, sensor = self.c.operating(mid)
        now = self.c.tick_no()
        since = None if last is None else now - last["tick"]
        if sensor == "lost":
            sensor_status, running = "lost", None
        elif last is None:
            sensor_status, running = "none", None
        else:
            sensor_status, running = ("live" if since == 0 else "stale"), run == "running"
        if run == "stopped" and sensor == "ok":
            running = False
        return {"running": running, "run": run, "sensor": sensor_status,
                "last_ts": last["ts"] if last else None, "ticks_since": since,
                "simulated": run != "running" or sensor != "ok"}  # fmt: skip

    def _maintenance(self, mid: str) -> dict[str, Any]:
        """Booked jobs and verified repairs for this machine (from the alert log and signed records)."""
        from . import prove

        jobs = [a for a in self.alerts.notifier.recent(50) if a["machine"] == mid and a["kind"] == "job"]
        try:
            recs = prove.records(self, mid)[self.earlier.get(mid, {}).get("records", 0) :]
        except Exception:
            recs = []
        last = recs[-1]["record"] if recs else None
        brain = getattr(self, "brain", None)
        loop = brain.modules.modules.get("repair") if brain is not None else None
        return {"job_booked": bool(jobs), "job_status": jobs[0]["status"] if jobs else None,
                "visit": loop.replans.visit(mid) if loop is not None else None,
                "last_repair": last and {"at": last.get("repaired_at"),
                                         "outcome": (last.get("verification") or {}).get("outcome")}}  # fmt: skip

    def set_operating(self, mid: str, run: str | None, sensor: str | None) -> dict[str, Any]:
        if mid not in self.c.machines:
            raise HTTPException(404, "unknown machine")
        with self.lock:
            try:
                r, sn = self.c.set_operating(mid, run, sensor)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
            if (r, sn) != ("running", "ok"):
                self.cache.pop(mid, None)
            self.event(
                "operating", machine=mid, run=r, sensor=sn, simulated=True
            )  # the change itself was simulated
            self.version += 1
            return {"machine": mid, "run": r, "sensor": sn, "simulated": (r, sn) != ("running", "ok")}

    def meta(self) -> dict[str, Any]:
        cfg = self.c.cfg
        return {
            "factories": cfg["factories"],
            "technician": cfg["technician"],
            "mel_hz": self.mel_hz,
            "slices": SLICES,
            "frame_s": FRAME_S,
            "fault_machine": FAULT_MACHINE,
            "similar_machine": SIMILAR_MACHINE,
            "nominal_rpm": cfg.get("nominal_rpm", {}),
            "rpm_note": cfg.get("_rpm_note", ""),
            "has_llm": provider.available(),
            "llm": {"provider": "ollama", "model": provider.chat_model()},
            "note": cfg.get("_note", ""),
            "eval": latest_eval(),
        }

    def frame(self) -> dict[str, Any]:
        i = self.cursor
        out = {}
        for mid, a in list(self.cache.items()):  # a copy: a reading may rewrite the cache meanwhile
            out[mid] = {"risk": a["risk"][i], "energy": a["energy"][i], "spec": a["spec"][i]}
        return {"type": "frame", "tick": self.tick, "slice": i, "machines": out}

    # -- actions --------------------------------------------------------------
    def step(self, n: int = 1) -> None:
        with self.reading_lock:
            views = None
            for _ in range(n):
                views = self._reading()
            self._after(views)

    def _after(self, views: dict[str, dict[str, Any]] | None) -> None:
        """What follows a reading: the stream's view, due messages, early matches and alarms, the snapshot."""
        with self.lock:
            self._analyse(views)
            self.alerts.release_due()  # quiet hours / power cuts end and the daily digest, on the factory clock
            rank = self.ranking()
            for r in rank:
                was = self.prev_status.get(r["machine_id"])
                if r["status"] == "early_match" and was != "early_match":
                    src = None
                    fid = self.c.history(r["machine_id"], 1)[0]["match_fp"]
                    if fid is not None:
                        src = next(
                            (f["machine"] for f in registry.fingerprints(self.c.reg) if f["id"] == fid), None
                        )
                    self.event(
                        "early_match",
                        machine=r["machine_id"],
                        source=src,
                        cosine=r["registry"]["cosine"],
                        level=r["registry"]["flag_level"],
                        fault=r["registry"]["fault"],
                    )
                if r["status"] == "alarm" and was not in ("alarm", None):
                    self.event("alarm", machine=r["machine_id"], risk=r["risk"])
            self.prev_status = {r["machine_id"]: r["status"] for r in rank}
            self.event("reading", tick=self.c.tick_no())
            # the snapshot state() serves while the next reading is scored: in Demo mode the readings follow
            # each other back to back, so without this the screen would keep the one from before the replay
            self._snap = self._state()

    def set_mode(self, mid: str, mode: str) -> None:
        if mid not in self.c.machines or mode not in ("normal", "fault", "onset"):
            raise HTTPException(400, "unknown machine or mode")
        with self.lock:
            self.c.set_mode(mid, mode, 0.0)
            self.event("mode", machine=mid, mode=mode, synthetic=mode == "onset")

    def label(
        self, text: str | None = None, factory: str = "A", machine: str = FAULT_MACHINE
    ) -> dict[str, Any]:
        """Owner's note -> weak label. No text: the sample voice note through local Whisper."""
        lang = None
        if not text:
            text, lang = folk.transcribe(str(VOICE_NOTE), language=self.c.factories[factory]["language"])
        llm = folk.llm_label if provider.available() else None
        lab = folk.label_text(text, folk.load_lexicon(), llm)
        with self.lock:
            wid = registry.add_weak_label(self.c.reg, factory, machine, text, lang, lab)
            self.pending_label = {
                **lab,
                "id": wid,
                "text": text,
                "machine": machine,
                "factory": factory,
                "via": "whisper" if lang else "typed",
            }
            self.event("label", **self.pending_label)
        return self.pending_label

    def publish(self, last: int = 4) -> dict[str, Any]:
        """Owner confirmed the label: queue the fingerprint for the registry and try to send it."""
        with self.lock:
            lab = self.pending_label
            if not lab or lab["fault"] == "unknown":
                raise HTTPException(400, "no usable label to confirm")
            mid = lab["machine"]
            payload = {
                "machine_type": self.c.machines[mid]["type"],
                "fault": lab["fault"],
                "owner_label": lab["sound"],
                "factory": lab["factory"],
                "machine": mid,
                "embedding": self.c.confirmed_embedding(mid, last),
                "weak_label_id": lab["id"],
            }
            idem = self.outbox.put("fingerprint", payload)
            self.pending_label = None
            return {"queued": idem, **self.sync()}

    def _send(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """In-process transport to the registry; fails like a dead network while the link is down."""
        if not self.link_up:
            raise ConnectionError("no signal at the shed")
        p = payload
        fid = registry.publish(
            self.c.reg,
            p["machine_type"],
            p["fault"],
            p["owner_label"],
            p["factory"],
            p["machine"],
            p["embedding"],
            p.get("weak_label_id"),
            p["idem"],
        )
        return {"id": fid}

    def sync(self, force: bool = False) -> dict[str, Any]:
        """Flush the outbox; every fingerprint that arrives is checked against other sheds."""
        with self.lock:
            out = self.outbox.flush(force=force)
            published = [self._published(i["result"]["id"], i["payload"]) for i in out["sent"]]
            if out["pending"]:
                self.event("queued", pending=out["pending"])
            return {"published": published, "pending": out["pending"], "rejected": out["rejected"]}

    def _published(self, fid: int, p: dict[str, Any]) -> dict[str, Any]:
        mid, fp = p["machine"], p["embedding"]
        m = self.c.machines[mid]
        checks = []  # what the registry says about each same-type machine elsewhere, right now
        for oid, o in self.c.machines.items():
            if o["type"] != m["type"] or o["factory"] == m["factory"] or not self.c.history(oid):
                continue
            emb = json.loads(self.c.history(oid, 1)[0]["embedding"])
            cos = float(embed.cosine(emb, [fp])[0])
            level = self.c.model(o["type"]).match_level(o["source"], fp)
            checks.append(
                {
                    "machine": oid,
                    "cosine": round(cos, 3),
                    "level": round(level, 3),
                    "match": cos > level,
                    "same_model": o["source"] == m["source"],
                }
            )
        self.event(
            "published", fingerprint=fid, machine=mid, fault=p["fault"], sound=p["owner_label"], checks=checks
        )
        return {"fingerprint": fid, "machine": mid, "checks": checks}

    def set_link(self, up: bool) -> dict[str, Any]:
        with self.lock:
            self.link_up = up
            self.event("link", up=up)
            if up:
                return self.sync(force=True)
            return {"published": [], "pending": len(self.outbox.pending()), "rejected": []}

    def run_agent(self, engine: str = "rules") -> dict[str, Any]:
        """The fixed-plan alert writer (server/agent.py): drafts one owner message per machine past its alarm
        and sends each on WhatsApp once. The planner calls it (Brain._alert_owner) as its executor; the model's
        decisions are the planner's (server/planner), so there is no LLM path here (`engine` is kept for callers).
        """
        with self.lock:
            before = self.c.db.execute("SELECT COALESCE(MAX(id), 0) FROM tool_calls").fetchone()[0]
            run_id, note = agent.run_rules(self.c)
            for t in self.c.db.execute(
                "SELECT id, tool, input FROM tool_calls WHERE id>? ORDER BY id", (before,)
            ):
                self.event(
                    "tool_call", id=t["id"], tool=t["tool"], input=json.loads(t["input"]), run_id=run_id
                )
            planned = any(
                e["kind"] == "tool_call" and e["tool"] == "plan_technician_route" and e["run_id"] == run_id
                for e in self.events
            )
            if planned:
                self.event("route", run_id=run_id, machines=[leg["machine"] for leg in self.route()["legs"]])
            self.event("digest", run_id=run_id, note=note)
        # each owner message also goes out on WhatsApp (or is logged as dry run / no contact)
        sent = self.alerts.after_digest(run_id)
        for a in sent:
            self.event(
                "whatsapp",
                machine=a["machine"],
                status=a["status"],
                channel=a["channel"],
                severity=a["severity"],
            )
        return {"run_id": run_id, "note": note, "alerts": [a["id"] for a in sent]}

    def reply(self, message_id: int, text: str) -> dict[str, Any]:
        with self.lock:
            ok = agent.record_reply(self.c, message_id, text)
            row = self.c.db.execute("SELECT ask FROM messages WHERE id=?", (message_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "no such message")
            mid = row["ask"].split("|")[0]
            self.event("reply", message_id=message_id, machine=mid, reply=text, approved=ok)
        brain = getattr(self, "brain", None)
        if brain is not None:  # the owner's button answer, in the planner's one trace
            brain.planner.note("owner_reply", machine=mid, factory=self.c.machines.get(mid, {}).get("factory"),
                               engine="code", source="owner", payload={"text": text, "channel": "screen"},
                               tools=[{"tool": "record_approval", "input": {"message": message_id, "reply": text},
                                       "ok": bool(ok), "result": {"summary": "approved" if ok else "not approved"}}],
                               outcome="owner approved the visit" if ok else "owner answered: not now",
                               reasoning="only the owner's own answer approves a booking (logged)")  # fmt: skip
        return {"approved": ok}

    def reset(self) -> None:
        with self.reading_lock, self.lock:
            self.c.reset()
            self._end_ims()
            self.cache, self.pending_label, self.prev_status, self.tick = {}, None, {}, -1
            self._readings, self._explained = {}, {}
            self.outbox.db.execute("DELETE FROM outbox")
            self.outbox.db.commit()
            self.alerts.notifier.clear()  # WhatsApp alerts from an earlier replay must not show in this one
            if hasattr(self, "flow"):
                self.flow.reset()
            self.alerts.expert.clear()
            self.link_up = True
            self.events = []
            self.event("reset")

    # -- Demo mode: a real bearing failure (NASA IMS) on Loom 1, and a real WhatsApp alert ----------
    def _fault_name(self, mid: str, owner_word: str | None) -> dict[str, str] | None:
        """The fault the diagnosis card names (classifier first, then the owner's word), in hi/mr/en."""
        key = diagnosis.fault_for(owner_word, self.alerts.classified.get(mid))
        return diagnosis.load()["faults"][key]["name"] if key else None

    def _close_demo_repairs(self, mid: str) -> None:
        """A new Demo-mode run starts from nothing: a repair the last run's owner started on this machine is closed.
        Stop does the same."""
        from . import prove

        brain = getattr(self, "brain", None)
        if brain is None:
            return
        with self.lock:
            for c in brain.store.cases(mid, open_only=True):
                if c["context"].get("source") == "alert":
                    brain.agent._close(c["id"], "demo_restarted")
                    brain.store.db.execute("UPDATE mech_jobs SET status='cancelled' WHERE case_id=? AND status IN "
                                           "('sent','accepted','on_the_way')", (c["id"],))  # fmt: skip
                    brain.store.db.commit()
            # Repairs, signed records and messages are kept; the screens show this run's only.
            # A case still open is an alarm nobody answered: this run's yes takes it over, so it is not an earlier one.
            self.earlier[mid] = {
                "cases": {c["id"] for c in brain.store.cases(mid) if c["state"] == "closed"},
                "records": len(prove.records(self, mid)),
                "messages": time.time(),
            }

    def _end_ims(self) -> None:
        if self._ims_saved is not None:
            self.c.cfg.update(self._ims_saved["cfg"])
            for mid, src in self._ims_saved["sources"].items():
                self.c.machines[mid]["source"] = src
            self._ims_saved = None
        self.c.ims.clear()
        for mid, names in (
            self._ims_names or {}
        ).items():  # Demo mode's display name ("Loom 4") back to the cluster's
            self.c.machines[mid].update(names)
            self._agent_calls_it(mid)
        self._ims_names = {}
        self.alerts.contact_override.clear()
        self.alerts.lang_override.clear()
        self.c.card_lang.clear()
        self.alerts.classified.clear()

    def _rehearsal_phone(self, mid: str) -> str | None:
        """No number was given and none is set, and nothing is really sent (dry run): the owner is the demo phone
        (+0 ..., nobody's number), so the alert can be answered on the screen."""
        from .notify.service import is_demo_number
        from .wa_loops import owner_phone

        phone = owner_phone(self.alerts, self.c.machines[mid]["factory"], machine=mid)
        return phone if phone and is_demo_number(phone) else None

    def _agent_calls_it(self, mid: str) -> None:
        """The agent keeps its own list of machines: it uses the name the screen shows."""
        brain = getattr(self, "brain", None)
        if brain is not None:
            brain.store.rename_machine(mid, self.c.machines[mid]["name"])

    async def run_ims_demo(
        self, to: str | None, lang: str | None = None, tick_s: float | None = None, day_seconds: float = 5.0
    ) -> None:
        """Replay NASA IMS test 2, bearing 1 (outer race failure, Feb 2004) as Loom 1's motor bearing.

        At the first alarm the CWRU-trained classifier names the fault from the real vibration, the rules
        agent plans the visit, and the WhatsApp alert goes to `to` (a judge's phone) in `lang`.
        """
        from .imsdemo import ImsSource

        src = await asyncio.to_thread(ImsSource)
        await asyncio.to_thread(self.reset)
        mid = IMS_MACHINE
        await asyncio.to_thread(self._close_demo_repairs, mid)
        with self.reading_lock, self.lock:
            self.c.pools()  # share out the recordings before this machine's source changes: it needs its own after
            m = self.c.machines[mid]
            self._ims_saved = {
                "cfg": {k: self.c.cfg[k] for k in ("start", "tick_hours")},
                "sources": {mid: m["source"]},
            }
            first = datetime.strptime(src.meta["first_snapshot"], "%Y.%m.%d.%H.%M.%S")
            first += timedelta(days=src.start_day)  # the clock starts after the learning window
            self.c.cfg.update(start=first.isoformat(), tick_hours=src.tick_hours)
            m["source"] = src.unit
            forecast.register(
                src.unit,
                src.meta["failure_level"],
                src.meta["window_days"],
                log=True,
                ratios_log10=src.meta.get("ratios_log10"),
            )
            self.c.ims[mid] = src
            self.c.set_mode(mid, "ims")
            name = self.c.cfg.get("demo_machine_name") or {}
            if name:  # shown as "Loom 4, Shed A" in Demo mode (data/sim/cluster.json)
                self._ims_names = {mid: {k: m[k] for k in name if k in m}}
                m.update(name)
                self._agent_calls_it(mid)
            to = to or self._rehearsal_phone(mid)
            if to:
                self.alerts.contact_override[mid] = to
            if lang:
                self.alerts.lang_override[mid] = self.c.card_lang[mid] = lang
        self.demo.update(
            on=True,
            hold=False,
            phase="replaying NASA IMS test 2",
            machine=mid,
            lang=lang
            or self.alerts.owner_lang(mid),  # shown on the panel: the language every message goes in
            alerted=False,
            readings=src.readings,
            at=0,
        )
        self.version += 1
        if tick_s is None:  # 1 real day of the IMS run ~ day_seconds of replay
            tick_s = src.tick_hours / 24 * day_seconds
        try:
            for k in range(src.readings):
                t0 = time.monotonic()
                if self.demo.get("hold"):  # the owner said 1: the repair runs now; the replay's clock waits
                    self.demo["phase"] = "repair under way (the agent runs it; the replay is paused)"
                    break
                while self.demo.get("stopped") or self.demo.get("muted"):  # a curveball: no readings arrive
                    self.demo["phase"] = ("machine stopped (DEMO): readings paused" if self.demo.get("stopped")
                                          else "sensor muted (DEMO): no readings arriving")  # fmt: skip
                    await asyncio.sleep(0.5)
                await asyncio.to_thread(self.step)
                self.demo["at"] = k + 1
                self.flow.on_reading(mid, background=tick_s > 0)  # stage messages, once per stage
                self.flow.tick()  # reminders for unanswered owner decisions
                row = next(r for r in self.ranking() if r["machine_id"] == mid)
                if self.demo["alerted"] or row["status"] == "alarm":
                    # name the fault from the last hour of vibration; after the alarm, every reading
                    # (the classifier's answer changes as the damage grows; the UI shows the latest)
                    guess = src.classify(k)  # computed from the real vibration by edge/ims.py
                    self.alerts.classified[mid] = guess["class"]
                    first_alarm = not self.demo["alerted"]
                    if first_alarm or guess["class"] != (self.demo.get("classified") or {}).get("class"):
                        self.event("classified", machine=mid, **guess, true_fault=src.meta["true_fault"])
                    self.demo.update(classified=guess)
                    if first_alarm:
                        self.demo.update(phase="alert", alerted=True, first_classified=guess, alarm_at=k)
                        from . import owner_agent  # one alarm event: the planner alerts the owner and decides

                        await asyncio.to_thread(owner_agent.on_alarm, self, mid, True)
                await asyncio.sleep(max(0.0, tick_s - (time.monotonic() - t0)))
            if not self.demo.get("hold"):
                self.demo["phase"] = "bearing failed (end of IMS test 2)"
        except asyncio.CancelledError:
            self.demo["phase"] = "stopped"
            raise
        except Exception as e:
            import traceback

            traceback.print_exc()  # the phase shows only the message; the log keeps where it happened
            self.demo["phase"] = f"error: {e}"
            raise
        finally:
            self.demo["on"] = False
            self.version += 1

    # -- demo replay ----------------------------------------------------------
    def _seed(self, days: float) -> None:
        """Record `days` of history quickly; A-F1's bearing sound starts growing (SYNTHETIC) on day 6."""
        n = int(days * 24 / self.c.cfg["tick_hours"])
        run = self._seed_run
        for k in range(n):
            with self.reading_lock:
                if run != self._seed_run:  # stopped, or stopped and started again
                    return
                if k == SEED_ONSET_AT:
                    with self.lock:
                        self.c.set_mode(FAULT_MACHINE, "onset", 0.0, SEED_ONSET_STEP)
                self._reading()
                self.replay["progress"] = round((k + 1) / n, 3)
                if k == 0 or k % 3 == 2:  # the screen shows the recording move
                    with self.lock:
                        self.version += 1
                        self._snap = self._state()
        with self.lock:
            self._analyse()
            self.prev_status = {r["machine_id"]: r["status"] for r in self.ranking()}
            self.event("seeded", days=days, readings=n)

    async def run_replay(self, tick_s: float = SLICES * FRAME_S, seed_days: float = SEED_DAYS) -> None:
        """Scripted demo on recorded MIMII clips: 14 recorded days, then live with A-F1's fault at 0:40."""
        await asyncio.to_thread(self.reset)
        self.replay.update(on=True, started=None, phase="recording 14 days", progress=0.0)
        self.version += 1
        label_task = None
        try:
            await asyncio.to_thread(self._seed, seed_days)
            self.replay.update(started=time.monotonic(), phase="live", progress=1.0)
            for k in range(REPLAY_MAX + 1):
                t0 = time.monotonic()
                if k == REPLAY_FAULT_AT:
                    self.replay["phase"] = "fault"
                    await asyncio.to_thread(self.set_mode, FAULT_MACHINE, "fault")
                if k == REPLAY_LABEL_AT:
                    self.replay["phase"] = "voice note"
                    label_task = asyncio.create_task(asyncio.to_thread(self.label))
                if k == REPLAY_PUBLISH_AT:
                    if label_task:
                        await label_task
                    self.replay["phase"] = "published"
                    await asyncio.to_thread(self.publish, REPLAY_PUBLISH_AT - REPLAY_FAULT_AT)
                    await asyncio.to_thread(self.set_mode, SIMILAR_MACHINE, "onset")
                await asyncio.to_thread(self.step)
                b = next(m for m in self.ranking() if m["machine_id"] == SIMILAR_MACHINE)
                if k > REPLAY_PUBLISH_AT and (b["status"] == "early_match" or k == REPLAY_MAX):
                    await asyncio.sleep(min(2.5, tick_s))  # let the match pulse land before the route
                    self.replay["phase"] = "digest"
                    from . import owner_agent  # one alarm event: the planner alerts the owner and decides

                    await asyncio.to_thread(owner_agent.on_alarm, self, SIMILAR_MACHINE, True)
                    break
                await asyncio.sleep(max(0.0, tick_s - (time.monotonic() - t0)))
            self.replay["phase"] = "awaiting owner"
            self.version += 1
        except asyncio.CancelledError:
            self.replay["phase"] = "stopped"
            raise
        except Exception as e:  # show it in the UI instead of dying silently
            self.replay["phase"] = f"error: {e}"
            raise
        finally:
            self.replay["on"] = False
            self._seed_run += 1
            self.version += 1


def public_view(st: dict[str, Any]) -> dict[str, Any]:
    """The state as every browser gets it. Anyone may open the site, so an alert's phone number is masked, and
    what only this computer needs stays here: file paths, the provider's message ids and its error text (which
    can quote the number). A number inside any other text, such as an owner's reply, is hidden too."""
    from .cc_whatsapp import mask

    alerts = []
    for a in st["alerts"]:
        a = {k: v for k, v in a.items() if k not in ("error", "provider_ids")}
        a["to_phone"] = mask(a["to_phone"]) if a["to_phone"] else a["to_phone"]
        a["media"] = [{k: v for k, v in m.items() if k != "path"} for m in a.get("media") or []]
        alerts.append(a)
    return private.hide({**st, "alerts": alerts})


class Hub:
    def __init__(self, live: Live) -> None:
        self.live, self.clients = live, set()
        self._sent_version, self._sent_tick = -1, None
        self._last_alert_tick = time.monotonic()
        self._closing: set[asyncio.Task[None]] = set()

    async def send_all(self, msg: dict[str, Any]) -> None:
        """To every viewer at once. One that takes nothing for SEND_TIMEOUT_S (a phone with its screen off) is
        let go, so the others never wait for it; its page connects again when it wakes."""
        text = json.dumps(msg, ensure_ascii=False)

        async def one(ws: Any) -> None:
            try:
                await asyncio.wait_for(ws.send_text(text), SEND_TIMEOUT_S)
            except Exception:  # gone, or too slow to keep up
                self.clients.discard(ws)
                t = asyncio.create_task(self._close(ws))
                self._closing.add(t)
                t.add_done_callback(self._closing.discard)

        await asyncio.gather(*(one(ws) for ws in list(self.clients)))

    async def _close(self, ws: Any) -> None:
        with suppress(Exception):  # else the page keeps a dead line open and never asks for a new one
            await ws.close(1013)

    async def loop(self) -> None:
        """2 Hz: frame every tick; state whenever something changed."""
        while True:
            try:
                await self._beat()
            except Exception as e:  # one bad beat must not stop the picture for everyone
                print(f"stream: {type(e).__name__}: {e}", flush=True)
            await asyncio.sleep(FRAME_S)

    async def _beat(self) -> None:
        lv = self.live
        if time.monotonic() - self._last_alert_tick > 60:  # escalations and queued alerts, once a minute
            self._last_alert_tick = time.monotonic()
            await asyncio.to_thread(lv.alerts.tick)
            ph = getattr(getattr(lv, "brain", None), "phone", None)
            if ph is not None:  # the daily "check these machines with your phone" reminder
                await asyncio.to_thread(ph.tick)
        if lv.tick != self._sent_tick:
            lv.cursor, self._sent_tick = 0, lv.tick
        if self.clients:
            if lv.version != self._sent_version:
                st = await asyncio.to_thread(lv.state)  # the last snapshot while a reading is scored
                if st["version"] != self._sent_version:
                    self._sent_version = st["version"]
                    await self.send_all({"type": "state", "state": public_view(st)})
            if lv.cache:
                await self.send_all(lv.frame())
        lv.cursor = (lv.cursor + 1) % SLICES


class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n: int = 1


class ModeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine: str
    mode: str


class LabelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = None


class AgentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: str = "rules"


class ReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: int
    reply: str


class DemoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool = True
    to: str | None = Field(default=None, max_length=24)
    lang: str | None = Field(default=None, pattern="^(" + "|".join(diagnosis.LANGS) + ")$")


class AlertReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str
    text: str


class OperatingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str | None = None
    sensor: str | None = None


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    up: bool


class ReplayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


def create_app(node_db: Path | None = None, registry_db: Path | None = None, stream: bool = True) -> FastAPI:
    live = Live(node_db, registry_db)
    hub = Hub(live)
    tasks = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if stream:
            tasks["loop"] = asyncio.create_task(hub.loop())
        if public.on() and public.reset_minutes() > 0:
            tasks["public_reset"] = asyncio.create_task(public_reset_loop())
        if stream:  # load what the first question needs before somebody asks it (a small server takes long)
            threading.Thread(target=warm_ask, daemon=True).start()
        yield
        for t in tasks.values():
            t.cancel()

    def warm_ask() -> None:
        from .ask import answer

        with suppress(Exception):  # a question will load it, and say what is wrong
            answer(live, "How is Loom 4?", client=False)

    app = FastAPI(title="Dhadkan live", lifespan=lifespan)
    app.add_middleware(private.HidePhoneNumbers)  # a visitor gets no phone number, whatever the page

    @app.exception_handler(folk.NoEars)
    async def no_ears(_: Request, e: folk.NoEars) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=503)

    app.state.live = live
    from . import cc_api, ingest, mill_api, phone
    from .brain import Brain

    brain = Brain(live, Path(node_db or NODE_DB).parent)
    app.state.brain = brain
    app.include_router(mill_api.router())
    app.include_router(ingest.router(brain=brain))
    app.include_router(phone.router(brain))
    app.include_router(cc_api.router(brain))

    from .a2a import router as a2a_router

    app.include_router(a2a_router.router(live))

    def busy() -> None:
        if live.replay["on"] or live.demo.get("on"):
            raise HTTPException(409, "a demo is running; stop it first")

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {**live.meta(), "site": public.info()}

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return public_view(live.state())

    @app.post("/api/step", dependencies=[Depends(auth.owner)])
    async def step(body: StepIn) -> dict[str, Any]:
        busy()
        await asyncio.to_thread(live.step, max(1, min(body.n, 9)))
        return {"tick": live.tick}

    @app.post("/api/mode", dependencies=[Depends(auth.owner)])
    def mode(body: ModeIn) -> dict[str, Any]:
        busy()
        live.set_mode(body.machine, body.mode)
        return {"ok": True}

    @app.post("/api/label", dependencies=[Depends(auth.owner)])
    async def label(body: LabelIn) -> dict[str, Any]:
        busy()
        return await asyncio.to_thread(live.label, body.text)

    @app.post("/api/publish", dependencies=[Depends(auth.owner)])
    def publish() -> dict[str, Any]:
        busy()
        return live.publish()

    @app.post("/api/machine/{mid}/operating", dependencies=[Depends(auth.owner)])
    def operating(mid: str, body: OperatingIn) -> dict[str, Any]:
        """SIMULATED: stop/start a machine or drop/restore its sensor (demo controls, labelled on screen)."""
        return live.set_operating(mid, body.run, body.sensor)

    @app.post("/api/link", dependencies=[Depends(auth.owner)])
    def link(body: LinkIn) -> dict[str, Any]:
        """Simulate the shed losing / regaining signal (the outbox holds fingerprints meanwhile)."""
        return live.set_link(body.up)

    @app.post("/api/agent", dependencies=[Depends(auth.owner)])
    async def run_agent(body: AgentIn) -> dict[str, Any]:
        busy()
        if body.engine not in ("rules", provider.NAME):
            raise HTTPException(400, f"engine is rules or {provider.NAME}")
        if body.engine == provider.NAME and not provider.available():
            raise HTTPException(400, "no local LLM: start Ollama and pull " + provider.chat_model())
        brain = getattr(live, "brain", None)
        if brain is not None:  # one planner event (alert writer, then the planner's turn), in the one trace
            return await asyncio.to_thread(brain.manual_run, body.engine == provider.NAME)
        return await asyncio.to_thread(live.run_agent, "rules")

    @app.post("/api/reply", dependencies=[Depends(auth.owner)])
    def reply(body: ReplyIn) -> dict[str, Any]:
        return live.alerts.on_screen(body.message_id, body.reply)

    @app.post("/api/reset", dependencies=[Depends(auth.owner)])
    def reset() -> dict[str, Any]:
        busy()
        live.reset()
        return {"ok": True}

    @app.post("/api/replay", dependencies=[Depends(auth.owner)])
    async def replay(body: ReplayIn) -> dict[str, Any]:
        for name in ("replay", "demo") if body.on else ("replay",):  # one demo at a time
            t = tasks.get(name)
            if t and not t.done():
                t.cancel()
                with suppress(asyncio.CancelledError):
                    await t
        if body.on:
            tasks["replay"] = asyncio.create_task(live.run_replay())
        return {"on": body.on}

    @app.get("/api/audio/{mid}/{kind}.wav")
    def audio(mid: str, kind: str, tick: int | None = None) -> Response:
        """live: the 10 s the model scored last. normal: a held-out normal clip of the same unit."""
        if mid not in live.c.machines or kind not in ("live", "normal"):
            raise HTTPException(404)
        m = live.c.machines[mid]
        if kind == "normal":
            own = (live._ims_saved or {}).get("sources", {})  # Demo mode plays a bearing on this machine
            ref = live.c.normal_clip(own.get(mid, m["source"]))
            if ref is None:
                raise HTTPException(404, "no normal recording of this machine on this computer")
            return Response(
                _wav(features.load(ref)),
                media_type="audio/wav",
                headers={"X-Clip": f"{ref.parent.name}/{ref.name}"},  # DCASE reuses names across splits
            )
        with live.lock:
            hist = live.c.history(mid, 1)
            if not hist:
                raise HTTPException(404, "no reading yet")
            h = hist[0]
            if tick is not None:  # a past reading, for the time machine
                h = next((x for x in live.c.history(mid) if x["tick"] == tick), None)
                if h is None:
                    raise HTTPException(404, f"no reading {tick}")
            a, name = live.c.audio(mid, h["tick"], h["mode"], h["mix"])
        return Response(_wav(a), media_type="audio/wav", headers={"X-Clip": name})

    @app.get("/api/reading/{mid}")
    def reading(mid: str, tick: int | None = None) -> dict[str, Any]:
        if mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        return live.reading(mid, tick)

    @app.get("/api/history/{mid}")
    def history(mid: str) -> dict[str, Any]:
        if mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        return live.history(mid)

    @app.get("/api/explain/{mid}")
    def explain(mid: str) -> dict[str, Any]:
        if mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        return live.explain(mid)

    @app.get("/api/explain/{mid}/{which}.wav")
    def explain_clip(mid: str, which: str) -> Response:
        if mid not in live.c.machines or which not in ("before", "now"):
            raise HTTPException(404)
        return Response(_wav(live.explain_clip(mid, which)), media_type="audio/wav")

    @app.get("/api/report/{factory}.pdf")
    def report_pdf(factory: str) -> Response:
        pdf = report.render(live.savings(factory))
        name = f"dhadkan-savings-{factory}.pdf"
        return Response(
            pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'}
        )

    @app.get("/api/report/{factory}")
    def report_json(factory: str) -> dict[str, Any]:
        return live.savings(factory)

    @app.post("/api/demo", dependencies=[Depends(auth.owner)])
    async def demo(body: DemoIn) -> dict[str, Any]:
        """Demo mode: replay the NASA IMS bearing failure on Loom 1 and alert `to` on WhatsApp."""
        return await start_demo(body)

    async def start_demo(body: DemoIn) -> dict[str, Any]:
        for name in ("replay", "demo"):
            t = tasks.get(name)
            if t and not t.done():
                t.cancel()
                with suppress(asyncio.CancelledError):
                    await t
        if not body.on:
            await asyncio.to_thread(live._close_demo_repairs, IMS_MACHINE)
            # On a hosted site, Stop keeps the readings so visitors never land on an empty plant;
            # Start always begins from a clean plant (run_ims_demo resets).
            if env.get("DHADKAN_KEEP_READINGS", "").strip() != "1":
                await asyncio.to_thread(live.reset)
            live.demo.update(on=False, hold=False, phase="stopped")
            live.version += 1
            return {"on": False}
        if not (MODELS / "ims_replay.json").exists():
            raise HTTPException(
                409, "IMS data not prepared: run python -m data.real ims && python -m edge.ims"
            )
        to = body.to or env.get("DHADKAN_DEMO_TO")
        link = live.alerts.link()
        # with the built-in link down the alert would only sit "queued": say why, before the replay
        if to and link and not link["linked"]:
            raise HTTPException(409, f"WhatsApp not sent: {link['hint']}, then start Demo mode again.")
        tasks["demo"] = asyncio.create_task(live.run_ims_demo(to, body.lang))
        return {"on": True, "to": bool(to), "provider": live.alerts.provider}

    async def public_reset_loop() -> None:
        """Public site only (server/public.py): restart the DEMO every few minutes, from a clean state."""
        while True:
            await asyncio.sleep(public.reset_minutes() * 60)
            try:
                await start_demo(DemoIn(on=False))
                await start_demo(DemoIn(on=True, lang="hi_latn"))
            except Exception as e:  # a failed restart must not stop the site; the next one tries again
                print(f"public demo restart failed: {type(e).__name__}: {e}", flush=True)

    @app.post("/api/demo/curveball/{kind}", dependencies=[Depends(auth.owner)])
    async def curveball(kind: str) -> dict[str, Any]:
        """A SIMULATED surprise in Demo mode (server/curveballs.py): the agent re-plans and the trace says why."""
        from . import curveballs
        from .notify.service import is_demo_number

        mid = live.demo.get("machine")
        f = live.c.machines[mid]["factory"] if mid else "A"

        def simulated_ok(phone: str) -> bool:  # the rule of /api/wa/simulate
            return live.alerts.provider == "dry_run" or is_demo_number(phone)

        try:
            return await asyncio.to_thread(curveballs.apply, live, kind, _phones(f), simulated_ok)
        except curveballs.Refused as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/alert-media/{name}")
    def alert_media(name: str) -> Response:
        path = ALERT_DIR / name
        if "/" in name or ".." in name or not path.is_file() or path.suffix not in (".ogg", ".png"):
            raise HTTPException(404)
        return Response(path.read_bytes(), media_type="audio/ogg" if path.suffix == ".ogg" else "image/png")

    @app.get("/api/machine/{mid}/learned")
    def machine_learned(mid: str) -> dict[str, Any]:
        """What the agent has learned from verified repairs on this kind of machine (server/learn.py): verified
        (field) and demo labels counted apart, and the latest few."""
        from . import learn

        brain = getattr(live, "brain", None)
        if brain is None or mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        with brain.lock:
            try:
                mtype = brain.store.machine(mid)["mtype"]
            except KeyError as e:
                raise HTTPException(404, "unknown machine") from e
            rows = brain.store.labels(mtype=mtype)
            return {"machine": mid, "machine_type": mtype, **learn.counts(brain.store, mtype=mtype),
                    "latest": [{k: r[k] for k in ("machine", "fault", "outcome", "source", "case_id")} for r in rows[:5]]}  # fmt: skip

    @app.get("/api/machine/{mid}/twin")
    def machine_twin(mid: str, lang: str | None = None) -> dict[str, Any]:
        """The machine-level digital twin: parts with health, the diagnosis card, the planner's trace and the
        signed repair records for one machine (server/machine_twin.py). Readings come from the live state."""
        from . import machine_twin

        if mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        with live.lock:
            return machine_twin.summary(live, mid, lang)

    @app.get("/api/story")
    def agent_story(lang: str | None = None) -> dict[str, Any]:
        """The agent's story for the Digital Twin's dock: observe -> diagnose -> plan -> ask owner -> act ->
        verify for the machine that matters most now, each line from a tool result (server/agent_story.py)."""
        from . import agent_story as story_mod

        with live.lock:
            return story_mod.story(live, lang)

    @app.get("/api/diagnosis/{mid}")
    def diagnosis_card(mid: str, lang: str | None = None) -> dict[str, Any]:
        if mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        lang = lang or live.c.factories[live.c.machines[mid]["factory"]]["language"]
        card = live.alerts.card(mid, lang)
        return {
            "card": card,
            "text": live.alerts.text(mid, lang) if card else None,
            "alerted": live.flow.alerted(mid, lang),
        }

    class RepairIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        mechanic: str | None = Field(default=None, max_length=60)
        part: str | None = Field(default=None, max_length=120)

    @app.post("/api/repair/{mid}", dependencies=[Depends(auth.staff)])
    def repair(mid: str, body: RepairIn) -> dict[str, Any]:
        """After a repair: the 60 s re-record (demo: the unit's own normal recordings), verified, signed."""
        from . import prove

        if mid not in live.c.machines:
            raise HTTPException(404)
        after, note = prove.demo_after_readings(live, mid)
        rec = prove.make_record(live, mid, after, body.mechanic, body.part, demo_note=note)
        live.event("repair_verified", machine=mid, outcome=rec["record"]["verification"]["outcome"])
        return rec

    @app.get("/api/records")
    def list_records(machine: str | None = None) -> list[dict[str, Any]]:
        from . import prove

        return [{k: v for k, v in r.items() if k != "mechanic"} for r in prove.records(live, machine)]

    @app.get("/api/records/public-key")
    def records_public_key() -> Response:
        from . import prove

        return Response(prove.public_key_pem(), media_type="application/x-pem-file")

    class VerifyIn(BaseModel):
        record: dict[str, Any]
        signature: str = Field(max_length=200)

    @app.post("/api/records/verify")
    def verify_record(body: VerifyIn) -> dict[str, bool]:
        from . import prove

        return {"valid": prove.verify_signature(body.record, body.signature)}

    @app.get("/api/records/{rid}.pdf")
    def record_pdf(rid: int) -> Response:
        from . import prove

        rec = next((r for r in prove.records(live) if r["id"] == rid), None)
        if rec is None:
            raise HTTPException(404)
        return Response(prove.record_pdf(rec), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="repair-{rid}.pdf"'})  # fmt: skip

    @app.get("/api/passport/{mid}")
    def passport(mid: str) -> dict[str, Any]:
        from . import prove

        if mid not in live.c.machines:
            raise HTTPException(404)
        return prove.passport(live, mid)

    class DecideIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        machine: str = Field(max_length=16)
        choice: str = Field(pattern="^(book|later|details|claim)$")
        lang: str | None = Field(default=None, pattern="^(" + "|".join(diagnosis.LANGS) + ")$")

    @app.post("/api/owner/decide", dependencies=[Depends(auth.owner)])
    def owner_decide(body: DecideIn) -> dict[str, Any]:
        """Owner screen buttons (Mechanic bulao / Kal / Details): the same path as a WhatsApp reply."""
        if body.machine not in live.c.machines:
            raise HTTPException(404)
        return live.alerts.decide(body.machine, body.choice, body.lang)

    @app.get("/api/owner/{factory}/mechanics", dependencies=[Depends(auth.owner)])
    def owner_mechanics(factory: str) -> list[dict[str, Any]]:
        """Owner only (the owner screen); never part of the shareable passport."""
        from . import prove

        if factory not in live.c.factories:
            raise HTTPException(404)
        return prove.mechanic_stats(live, factory)

    @app.post("/whatsapp/twilio")
    async def whatsapp_twilio(request: Request) -> Response:
        """Replies from the Twilio sandbox: 1/2/3, Haan/Nahi, voice notes (MediaUrl0). Signature checked."""
        from . import whatsapp as wa_send

        form = {k: str(v) for k, v in (await request.form()).items()}
        token = env.get("TWILIO_TOKEN")
        url = (env.get("PUBLIC_BASE_URL") or str(request.base_url).rstrip("/")) + "/whatsapp/twilio"
        if not token or not whatsapp.verify_twilio_signature(
            token, url, form, request.headers.get("X-Twilio-Signature")
        ):
            raise HTTPException(403, "bad signature")
        phone = form.get("From", "")
        audio = None
        if form.get("NumMedia", "0") != "0" and form.get("MediaContentType0", "").startswith("audio/"):
            audio = await asyncio.to_thread(wa_send.download, form.get("MediaUrl0", ""))
        with wa_send.reply_to(phone) as out:
            if audio is None and await asyncio.to_thread(
                brain.modules.replies.route, phone, form.get("Body"), lambda t: wa_send.send(phone, t)
            ):
                return Response(wa_send.twiml(out), media_type="application/xml")
            # the command centre's booking question, when this "1"/"2" answers it (the newest question wins)
            if audio is None:
                open_t = live.flow.latest_open(phone)
                got = await asyncio.to_thread(app.state.brain.wa.inbound, phone, form.get("Body"),
                                              form.get("MessageSid"), open_t["ts"] if open_t else None)  # fmt: skip
                if got is not None:
                    return Response(wa_send.twiml(out), media_type="application/xml")
            # queued messages are stale by now: the flow answers with the current alert (or handles 1/2/3, done,
            # voice notes), and everything it sends this person goes back in this TwiML reply
            wa_send.take_pending(phone)
            await asyncio.to_thread(live.flow.inbound, phone, form.get("Body") or None, audio)
        return Response(wa_send.twiml(out), media_type="application/xml")

    @app.get("/api/messages/{mid}")
    def machine_messages(mid: str) -> list[dict[str, Any]]:
        """Every WhatsApp sent / received and every agent step for this machine (Messages timeline)."""
        if mid not in live.c.machines:
            raise HTTPException(404)
        return live.flow.timeline(mid)

    @app.post("/api/whatsapp/test", dependencies=[Depends(auth.owner)])
    def whatsapp_test() -> dict[str, Any]:
        """Setup check: 'Dhadkan connected' to OWNER_PHONE through the Twilio sandbox."""
        from . import whatsapp as wa_send

        to = env.get("OWNER_PHONE")
        if not to:
            raise HTTPException(400, "OWNER_PHONE is not set in .env")
        res = wa_send.send(to, "Dhadkan connected. Aapki machines ki khabar yahin aayegi.")
        from .factory.flow import mask

        return {**res, "to": mask(to)}

    @app.get("/api/whatsapp/status/{sid}")
    def whatsapp_status(sid: str) -> dict[str, Any]:
        from . import whatsapp as wa_send

        return {"sid": sid, "status": wa_send.status(sid)}

    @app.get("/api/plant")
    def plant_layout() -> dict[str, Any]:
        """The simulated factory layout (utilities, links between machines) and each machine's cascade
        estimate: what else stops with it and the rupees, from costs.json only (server/plant.py)."""
        from . import plant

        return plant.summary()

    @app.get("/api/twin")
    def twin(focus: str | None = None) -> dict[str, Any]:
        """Everything the Digital Twin HUD panels show, from the live readings."""
        from . import twin as twin_mod

        with live.lock:
            return twin_mod.summary(live, focus)

    class ChatIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        text: str = Field(min_length=1, max_length=600)
        factory: str | None = Field(default=None, max_length=4)
        lang: str | None = Field(default=None, pattern="^(" + "|".join(diagnosis.LANGS) + ")$")

    # it can act (send the owner a question, log a decision), so it is the owner's; visitors have /api/agent/ask
    @app.post("/api/agent/chat", dependencies=[Depends(auth.owner)])
    async def agent_chat(body: ChatIn) -> dict[str, Any]:
        """The owner's question in their language -> the agent's reply and its tool timeline."""
        from . import owner_agent

        return await asyncio.to_thread(owner_agent.chat, live, body.text, body.factory, body.lang)

    class AskIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        text: str = Field(min_length=1, max_length=400)
        lang: str | None = Field(default=None, max_length=8)
        machine: str | None = Field(default=None, max_length=12)  # the open panel's, or the last answer's
        topic: str | None = Field(default=None, max_length=40)  # the last answer's topic
        pick: str | None = Field(default=None, max_length=40)  # the id of a pressed question
        say_in: str | None = Field(
            default=None, pattern="^(" + "|".join(diagnosis.LANGS) + ")$"
        )  # the chosen language

    @app.post("/api/agent/ask")
    async def agent_ask(body: AskIn, request: Request) -> dict[str, Any]:
        """Ask Dhadkan (server/ask): an answer with what it rests on, or "I don't know". Read-only: it books, sends and
        writes nothing, so a visitor of the public site may use it; a visitor never sees a policy or phone number.
        `say`: the same answer for the ear, in letters a voice can read, and its id for /api/agent/ask/voice.
        """
        role = auth.current(request)["role"]
        out = await asyncio.to_thread(ask_answer, body, role)
        return {k: v for k, v in out.items() if k != "trace"}

    # what may be read aloud: only answers given here, never a visitor's own text (a hosted voice costs money)
    said: OrderedDict[str, tuple[str, str]] = OrderedDict()

    def ask_answer(body: AskIn, role: str) -> dict[str, Any]:
        from . import voice
        from .ask import World, answer

        ctx = {"machine": body.machine, "topic": body.topic}
        how: dict[str, Any] = {"context": ctx, "pick": body.pick, "world": World(live, role)}
        out = answer(live, body.text, body.lang, say_in=body.say_in, **how)
        lang, text = out["said_in"], out["reply"]
        if out["lang"] == "hi_latn" and out["engine"] in (
            "live",
            "card",
            "none",
        ):  # a voice needs Hindi letters
            aloud = answer(live, body.text, body.lang, say_in="hi", client=False, **how)
            lang, text = aloud["said_in"], aloud["reply"]
        key = hashlib.sha256(f"{lang}|{text}".encode()).hexdigest()[:20]
        said[key] = (lang, text)
        while len(said) > 200:
            said.popitem(last=False)
        sounds = "none" if public.on() else voice.quality(voice.engine_for(lang) if voice.enabled() else None)
        return out | {"say": {"id": key, "lang": lang, "text": voice.spoken(text, lang), "sounds": sounds}}

    @app.get("/api/agent/ask/start")
    async def agent_ask_start(lang: str | None = None, machine: str | None = None) -> dict[str, Any]:
        """Questions to begin with in this language, and whether this server can hear a spoken one itself."""
        from . import stt
        from .ask import first_questions

        lg = lang if lang in diagnosis.LANGS else "en"
        return {
            "suggestions": await asyncio.to_thread(first_questions, live, lg, machine),
            "hears": not public.on() and stt.can_hear(lg),
        }

    @app.get("/api/agent/ask/voice/{key}.ogg")
    async def agent_ask_voice(key: str) -> Response:
        """An answer given on this screen, read aloud by the same voices as the WhatsApp voice notes."""
        if key not in said or public.on():
            raise HTTPException(404, "no such answer")
        lang, text = said[key]
        vm = await asyncio.to_thread(live.alerts.voice_media, "ask_answer", "-", lang, text)
        if not vm:
            raise HTTPException(503, "no voice for this language right now")
        return Response(Path(vm[0]["path"]).read_bytes(), media_type="audio/ogg", headers={"X-Voice-Engine": str(vm[0].get("engine"))})  # fmt: skip

    @app.get("/api/agent/trace")
    def agent_trace(machine: str | None = None, case: str | None = None) -> dict[str, Any]:
        """The planner's trace for a machine or case (read-only): event, reasoning, tools, approvals, ₹."""
        if machine is not None and machine not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        return brain.planner_trace(case, machine, limit=4)

    @app.post("/api/agent/voice")
    async def agent_voice(
        request: Request, factory: str | None = None, lang: str | None = None
    ) -> dict[str, Any]:
        """A voice note (raw audio body): local Whisper -> the same agent. lang = Whisper's language hint."""
        public.no_voice_upload()
        from . import folk, owner_agent

        raw = await request.body()
        if not raw or len(raw) > 8_000_000:
            raise HTTPException(400, "send 1 byte to 8 MB of audio")
        ALERT_DIR.mkdir(parents=True, exist_ok=True)
        path = ALERT_DIR / f"agent_voice_{int(time.time() * 1000)}.audio"
        path.write_bytes(raw)
        from .owner_alerts import WHISPER_LANGS

        hint = lang if lang in WHISPER_LANGS else None
        text, heard = await asyncio.to_thread(folk.transcribe, str(path), hint)
        out = await asyncio.to_thread(owner_agent.chat, live, text, factory, None)
        return {**out, "heard": text, "whisper_language": heard}

    @app.get("/api/forecast/parts")
    def parts_forecast(days: float = 14.0) -> dict[str, Any]:
        """Cluster parts forecast for dealers: counts of machines whose days-to-fault range reaches `days`."""
        from . import fix

        rows = fix.parts_forecast(live, days)
        return {"horizon_days": days, "rows": rows, "text": fix.forecast_text(rows, days),
                "stock_note": "dealer stock is mock data (data/sim/parts_mock.json)"}  # fmt: skip

    @app.post("/api/alerts/reply", dependencies=[Depends(auth.owner)])
    def alert_reply(body: AlertReplyIn) -> dict[str, Any]:
        """The same path a WhatsApp reply takes (for testing without a public webhook)."""
        got = brain.modules.replies.route(body.phone, body.text) or live.alerts.on_reply(
            body.phone, body.text
        )
        if got is None:
            raise HTTPException(404, "no open alert for that number")
        brain.settle()
        return got

    def _media(m: dict[str, Any], provider: Any) -> bytes:
        """The message's bytes: inline for simulated replies (/api/wa/simulate), else fetched from the provider."""
        if "data" in m:
            return base64.b64decode(m["data"])
        return provider.download(m)

    async def _incoming(
        msgs: list[dict[str, Any]], provider: Any, simulated: bool = False
    ) -> list[dict[str, Any]]:
        """Text replies go to the reply path; voice notes are downloaded and transcribed locally; photos are
        stored for the case. The demo phones come through here too (simulated=True), so both take one path."""
        from .wa_loops import log_incoming

        out = []
        for m in msgs:
            kind = "audio" if m.get("audio") else "image" if m.get("image") else "text"
            with live.lock:
                log_incoming(live.c.db, m["from"], m.get("text"), kind, (m.get("audio") or m.get("image") or {}).get("mime"),
                             simulated)  # fmt: skip
            if m.get("audio") and (hasattr(provider, "download") or "data" in m["audio"]):
                try:
                    audio = await asyncio.to_thread(_media, m["audio"], provider)
                    got = await asyncio.to_thread(
                        live.alerts.on_audio, m["from"], audio, m["audio"].get("mime", "")
                    )
                except Exception as e:  # a failed download or transcription must not drop the webhook
                    live.event("owner_voice_failed", error=type(e).__name__)
                    got = None
            elif m.get("image") and (hasattr(provider, "download") or "data" in m["image"]):
                img = b""
                try:
                    img = await asyncio.to_thread(_media, m["image"], provider)
                    got = await asyncio.to_thread(live.alerts.on_image, m["from"], img, m["image"].get("mime", ""),
                                                  m.get("text"))  # fmt: skip
                except Exception as e:
                    live.event("photo_failed", error=type(e).__name__)
                    got = None
                if got is None and img and m.get("paper"):  # not a part or case photo: maybe a warranty card
                    try:
                        got = await asyncio.to_thread(live.alerts.on_paper, m["from"], img, m["paper"])
                    except Exception as e:
                        live.event("owner_paper_failed", error=type(e).__name__)
                        got = None
            elif m.get("paper") and hasattr(provider, "download"):
                try:  # a photo / PDF of a warranty card or policy: read it, file it, answer with the verdict
                    data_ = await asyncio.to_thread(provider.download, m["paper"])
                    got = await asyncio.to_thread(live.alerts.on_paper, m["from"], data_, m["paper"])
                except Exception as e:
                    live.event("owner_paper_failed", error=type(e).__name__)
                    got = None
            elif m.get("text") is not None:
                got = live.alerts.on_message(m["from"], m["text"])
            else:
                got = None
            if got:
                out.append(got)
        if live_brain := getattr(live, "brain", None):  # decide what the messages set off (one trace)
            await asyncio.to_thread(live_brain.settle)
        return out

    @app.get("/webhooks/whatsapp")
    def wa_verify(request: Request) -> Response:
        q = request.query_params
        if (
            q.get("hub.mode") == "subscribe"
            and q.get("hub.verify_token")
            and q.get("hub.verify_token") == env.get("WA_VERIFY_TOKEN")
        ):
            return Response(q.get("hub.challenge", ""), media_type="text/plain")
        raise HTTPException(403, "verify token mismatch")

    @app.post("/webhooks/whatsapp")
    async def wa_incoming(request: Request) -> dict[str, Any]:
        raw = await request.body()
        secret = env.get("WA_APP_SECRET")
        if not secret or not whatsapp.verify_meta_signature(
            secret, raw, request.headers.get("X-Hub-Signature-256")
        ):
            raise HTTPException(403, "bad signature")
        return {"handled": await _incoming(whatsapp.parse_meta(json.loads(raw)), live.alerts.notifier.wa)}

    @app.post("/webhooks/twilio")
    async def twilio_incoming(request: Request) -> Response:
        form = {k: str(v) for k, v in (await request.form()).items()}
        token = env.get("TWILIO_AUTH_TOKEN")
        url = (env.get("PUBLIC_BASE_URL") or str(request.base_url).rstrip("/")) + "/webhooks/twilio"
        if not token or not whatsapp.verify_twilio_signature(
            token, url, form, request.headers.get("X-Twilio-Signature")
        ):
            raise HTTPException(403, "bad signature")
        await _incoming(whatsapp.parse_twilio(form), live.alerts.notifier.wa)
        return Response("<Response/>", media_type="application/xml")

    @app.post("/webhooks/waweb")
    async def waweb_incoming(request: Request) -> dict[str, Any]:
        """Replies from the owner's own WhatsApp, forwarded by tools/wa-web (local only, token checked)."""
        token = env.get("WA_WEB_TOKEN")
        host = request.client.host if request.client else ""
        if token:
            if request.headers.get("Authorization") != f"Bearer {token}":
                raise HTTPException(403, "bad token")
        elif host not in ("127.0.0.1", "::1", "localhost"):
            raise HTTPException(403, "set WA_WEB_TOKEN to accept replies from another machine")
        msgs = whatsapp.parse_waweb(await request.json())
        return {"handled": await _incoming(msgs, live.alerts.notifier.wa)}

    class WaSimIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        role: str = Field(pattern="^(owner|mechanic)$")
        factory: str = Field(default="A", min_length=1, max_length=8)
        text: str | None = Field(default=None, max_length=600)
        image_b64: str | None = Field(default=None, max_length=8_000_000)
        audio_b64: str | None = Field(default=None, max_length=8_000_000)
        mime: str | None = Field(default=None, max_length=40)

    def _phones(factory: str) -> dict[str, Any]:
        from .wa_loops import mechanic_phone, owner_phone

        alerts = live.alerts
        jobs = [j for j in brain.desk.jobs() if j["factory"] == factory]
        if jobs:
            tech = brain.agent.t.technicians.get(jobs[-1]["technician"])
            mech = jobs[-1]["phone"]
        else:
            tech = next(
                (t for t in brain.agent.t.technicians.people if t.get("role") == "own_mechanic"), None
            )
            mech = mechanic_phone(alerts, tech, factory) if tech else None
        demo_to = next((ph for m, ph in alerts.contact_override.items() if live.c.machines.get(m, {}).get("factory") == factory),
                       None)  # fmt: skip
        # the number Demo mode was started with first: that is where its alert and every reply go
        owner = demo_to or owner_phone(alerts, factory)
        return {"owner": owner, "mechanic": mech, "technician": tech and tech["name"], "provider": alerts.provider,
                **_phone_modes(owner, mech, alerts.provider)}  # fmt: skip

    def _phone_modes(owner: str | None, mech: str | None, provider: str) -> dict[str, Any]:
        """How each pane works: "real" mirrors a real WhatsApp chat (replies come from the phone, read only here),
        "demo" is played on screen (dry run, or a +0 number nobody owns), "none" has no number."""
        from .notify.service import is_demo_number
        from .wa_loops import digits

        def mode(ph: str | None) -> str:
            if not ph:
                return "none"
            return "demo" if provider == "dry_run" or is_demo_number(ph) else "real"

        link = live.alerts.link()
        return {"owner_mode": mode(owner), "mechanic_mode": mode(mech),
                "same_number": bool(owner and mech and digits(owner) == digits(mech)),
                "link_up": None if link is None else bool(link.get("linked"))}  # fmt: skip

    @app.get("/api/wa/phones", dependencies=[Depends(auth.owner)])
    def wa_phones(factory: str = "A") -> dict[str, Any]:
        """The owner's and the mechanic's threads (the Demo mode drawer's mechanic row reads this)."""
        from .wa_loops import thread

        if factory not in live.c.factories:
            raise HTTPException(404, "unknown factory")
        ph = _phones(factory)
        loop = brain.modules.modules.get("repair")
        mid = live.demo.get("machine")
        with live.lock:
            asks = loop.replans.owner_asks(mid) if loop is not None and mid else None  # type: ignore[attr-defined]
            began = max(
                (e["messages"] for m, e in live.earlier.items() if live.c.machines[m]["factory"] == factory),
                default=0,
            )
            both = {
                f"{who}_thread": thread(live.c.db, ph[who], since=began) if ph[who] else []
                for who in ("owner", "mechanic")
            }
            return {**ph, "owner_asks": asks, **both}

    @app.post("/api/wa/simulate", dependencies=[Depends(auth.owner)])
    async def wa_simulate(body: WaSimIn) -> dict[str, Any]:
        """A message from the owner's or the mechanic's phone, through the same code path as the webhook.
        Only with the dry-run provider: a demo must never pose as a real person on a real account."""
        from .notify.service import is_demo_number

        ph = _phones(body.factory)
        who = ph[body.role]
        # a demo phone (+0 ..., DHADKAN_DEMO_MECHANIC=1) can be played even next to a real link: it is nobody's number
        if live.alerts.provider != "dry_run" and not (who and is_demo_number(who)):
            raise HTTPException(
                409, "simulated phones only work with the dry-run provider (DHADKAN_DRY_RUN=1)"
            )
        if not who:
            raise HTTPException(409, f"no {body.role} phone for factory {body.factory}")
        msg: dict[str, Any] = {"from": who, "text": body.text, "id": f"sim-{time.time_ns()}"}
        if body.image_b64:
            msg["image"] = {"data": body.image_b64, "mime": body.mime or "image/jpeg"}
        elif body.audio_b64:
            msg["audio"] = {"data": body.audio_b64, "mime": body.mime or "audio/wav"}
            msg["text"] = None
        elif not body.text:
            raise HTTPException(422, "text, image_b64 or audio_b64 is needed")
        handled = await _incoming([msg], live.alerts.notifier.wa, simulated=True)
        return {"handled": handled, "from": who, "role": body.role}

    @app.get("/api/voice/note/{name}")
    def voice_note_file(name: str) -> Response:
        """A cached voice note (Twilio fetches media by URL). Only cache file names, nothing else."""
        from . import voice

        if not re.fullmatch(r"[0-9a-f]{24}\.ogg", name) or not (voice.CACHE / name).exists():
            raise HTTPException(404, "no such voice note")
        return Response((voice.CACHE / name).read_bytes(), media_type="audio/ogg")

    @app.get("/api/voice/coverage")
    def voice_coverage() -> dict[str, Any]:
        """Which voice reads each owner language on this machine now, and whether it sounds natural."""
        from . import voice

        rows = voice.coverage()
        return {"enabled": voice.enabled(), "languages": rows,
                "natural_now": sum(r["sounds"] == "natural" for r in rows), "doc": "docs/VOICE_NOTES.md"}  # fmt: skip

    @app.get("/api/voice/replies")
    def voice_replies() -> dict[str, Any]:
        """Owners answering alerts by voice note: the speech-to-text engines on this machine and, per language, who
        hears it and how complete its spoken-reply words are."""
        from . import stt, voice_reply

        return {"engines": stt.status(), "languages": voice_reply.coverage(), "doc": "docs/VOICE_REPLIES.md"}

    @app.get("/api/voice/understand")
    def voice_understand(text: str, lang: str = "hi_latn") -> dict[str, Any]:
        """What a spoken reply means (the same rules a voice note's transcript goes through). Changes nothing."""
        from . import voice_reply

        if lang not in diagnosis.LANGS:
            raise HTTPException(400, "unknown language")
        u = voice_reply.understand(text[:500], lang)
        return {**u, "preview": voice_reply.preview(u, lang)}

    @app.post("/api/voice/try")
    async def voice_try(request: Request, lang: str = "hi") -> dict[str, Any]:
        """The site's "try a voice reply": a recording (raw audio body, WAV from the browser) heard by the same
        speech-to-text and rules as an owner's WhatsApp voice note. Changes nothing and sends nothing."""
        public.no_voice_upload()
        from . import stt, voice_reply

        if lang not in diagnosis.LANGS:
            raise HTTPException(400, "unknown language")
        if not stt.can_hear(lang):
            raise HTTPException(503, folk.NO_EARS)
        raw = await request.body()
        if not raw or len(raw) > 8_000_000:
            raise HTTPException(400, "send 1 byte to 8 MB of audio")
        ALERT_DIR.mkdir(parents=True, exist_ok=True)
        path = ALERT_DIR / f"voice_try_{time.time_ns()}.wav"
        path.write_bytes(raw)
        try:
            heard = await asyncio.to_thread(stt.transcribe, path, lang)
            u = voice_reply.understand(heard["text"], lang, heard["heard"])
            if u["intent"] in ("unclear", "none"):  # the same second hearing a WhatsApp voice note gets
                again = await asyncio.to_thread(stt.second_opinion, path, lang)
                u2 = (
                    voice_reply.understand(again["text"], lang, again["heard"])
                    if again and again["text"]
                    else None
                )
                if u2 and u2["intent"] not in ("unclear", "none"):
                    heard, u = again, u2
        finally:
            path.unlink(missing_ok=True)  # a try is not kept
        return {
            **u,
            "heard_by": heard["engine"],
            "tried": heard["tried"],
            "preview": voice_reply.preview(u, lang),
        }

    @app.get("/api/voice/machine/{mid}.ogg")
    async def voice_for_machine(mid: str, lang: str | None = None) -> Response:
        """The owner screen's "suno": this machine's alert text, read aloud from the same template."""
        if mid not in live.c.machines:
            raise HTTPException(404, "unknown machine")
        alerts = live.alerts
        lg = lang if lang in diagnosis.LANGS else alerts.owner_lang(mid)
        text = await asyncio.to_thread(alerts.text, mid, lg)
        if not text:
            raise HTTPException(404, "no alert for this machine right now")
        vm = await asyncio.to_thread(alerts.voice_media, "alert", mid, lg, text)
        if not vm:
            raise HTTPException(
                503,
                "no voice for this language right now (DHADKAN_VOICE, or the models: .\\dev.ps1 voice-models)",
            )
        return Response(Path(vm[0]["path"]).read_bytes(), media_type="audio/ogg",
                        headers={"X-Voice-Engine": str(vm[0].get("engine")), "X-Voice-Seconds": str(vm[0].get("seconds"))})  # fmt: skip

    @app.get("/api/voice_note.wav")
    def voice_note() -> Response:
        return Response(VOICE_NOTE.read_bytes(), media_type="audio/wav")

    @app.websocket("/ws")
    async def ws(sock: WebSocket) -> None:
        await sock.accept()
        first = public_view(await asyncio.to_thread(live.state))
        await sock.send_text(json.dumps({"type": "state", "state": first}, ensure_ascii=False))
        hub.clients.add(sock)
        try:
            while True:
                await sock.receive_text()  # nothing expected; keeps the socket open
        except WebSocketDisconnect:
            hub.clients.discard(sock)

    brain.modules.install_routes(app)
    from . import walink

    app.include_router(walink.router())  # the WhatsApp QR on a page, for a server (docs/HOSTING.md)

    def phone_page() -> FileResponse:
        if not (WEB_DIST / "index.html").exists():
            raise HTTPException(404, "build the web app first (.\\dev.ps1 serve builds it)")
        return FileResponse(WEB_DIST / "index.html")

    for path in ("/record", "/record/stickers", "/record/trial"):  # the phone pages (server/phone.py)
        app.get(path, include_in_schema=False)(phone_page)
    if WEB_DIST.exists():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app
