"""The factory brain: the simulated cluster's readings go through the agents on every tick.

    brain = Brain(live)          # hooks into live.c.on_step; restores everything from SQLite on restart
    brain.state()                # what the command centre shows (/api/cc/state)

Per tick, per machine that produced a reading:
    Observation   quality + summary of the 10 s recording -> this machine's learned normal (edge/baseline)
    Intelligence  health: persistent?, how sure, what changed (server/health)
    Prediction    time to the maintenance threshold or "not enough data" (edge/rul)
    Orchestrator  opens / escalates a case, runs its steps through the other agents (server/maint/agent)
Then the outbox and the audit replica sync if the link is up (the link switch in the top bar).

Events (server/planner/events): an urgency change is a health_change event, a rise to inspect or above
an alarm, a new factory day a daily_tick; owner decisions, replies, voice notes and the agent's own
events (repair done, verify result, ...) join them. The planner (server/planner/agent) handles each one:
with Granite on the local Ollama on a worker thread (Granite chooses the tool calls, outside the tick lock), without
one at the end of the tick (the rules: the fixed plan runs exactly as before).

State lives in data/brain_edge.db (readings, baselines), data/brain_maint.db (cases, steps, actions,
approvals, repairs, agent runs, audit) and data/brain_cloud.db (the cloud replica). The clock is the
factory clock of the simulation. Readings are recorded MIMII clips replayed by the simulator, so they
carry source "simulated"; the machines, owners and technicians are demo data.
"""

import contextlib
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

from edge import adapt, attribute, classify, rul, summary
from edge.baseline import BaselineStore
from edge.detectors import AE_COL, WIDTH
from edge.summary import S

from . import health, kb
from .agents import OPEN, Activity
from .config import NODE_DB
from .maint import agent as ag
from .maint.store import Store
from .maint.sync import Cloud, SyncClient
from .maint.tools import Network, Transport
from .planner import llm as planner_llm
from .planner.agent import Planner
from .planner.events import Event, EventBus

RISK_THRESHOLD = health.ASSUMPTIONS["severe"]
BACKFILL_TICKS = 60
PRESET = {"pump": "pump_set", "fan": "flour_mill", "gearbox": "machine_shop"}
KIND = {"pump": "pump", "fan": "blower", "gearbox": "mill"}

OP_SCHEMA = """
CREATE TABLE IF NOT EXISTS op_log (tick INTEGER, ts REAL, machine TEXT, run TEXT, sensor TEXT, reading INTEGER,
  status TEXT, urgency TEXT, PRIMARY KEY (tick, machine));
"""


class Brain:
    def __init__(self, live: Any, workdir: Path | None = None, backfill: bool = True) -> None:
        self.live = live
        self.c = live.c
        wd = workdir or Path(NODE_DB).parent
        # one lock with the live server: the simulator's SQLite connection is shared between threads
        self.lock = getattr(live, "lock", None) or threading.RLock()
        self.clock = lambda: self.c.now().timestamp()
        self.base = BaselineStore(wd / "brain_edge.db")
        self._start_cache: dict[tuple[Any, ...], dict[str, Any] | None] = {}
        self._normal_cache: dict[tuple[str, Any], np.ndarray] = {}
        self.store = Store(wd / "brain_maint.db", clock=self.clock)
        self.store.db.executescript(OP_SCHEMA)
        self.activity = Activity(self.store)
        cfg = self.c.cfg
        self.factories = {f["id"]: f for f in cfg["factories"]}
        start = datetime.fromisoformat(cfg["start"]).timestamp()
        for mid, m in self.c.machines.items():
            self.base.register(mid, m["type"], learning_days=cfg.get("learning_days", 7), now=start)
            self.store.add_machine(mid, m["name"], m["factory"], PRESET.get(m["type"], "flour_mill"), m["type"],
                                   float(m.get("motor_hp", 5)), KIND.get(m["type"], "mill"))  # fmt: skip
        self.net = Network(probe=lambda: bool(self.live.link_up))
        from .cc_whatsapp import CCWhatsApp

        self.wa = CCWhatsApp(self)  # owner/supervisor/mechanic messages on WhatsApp (opt-in, see module)
        self.transport = Transport(network=self.net, send=lambda kind, payload: self.wa.send(kind, payload))
        tools = ag.Tools(transport=self.transport, factories=self.factories,
                         service_hours=cfg.get("service_hours", {}))  # fmt: skip
        self.agent = ag.MaintenanceAgent(
            self.store, self.base, tools, clock=self.clock, activity=self.activity
        )
        self.cloud = Cloud(wd / "brain_cloud.db")
        self.sync = SyncClient(self.store, self.agent, self._cloud_send, node="cluster-node")
        self.health: dict[str, dict[str, Any]] = {}
        self.version = 0
        # the planner: one event-driven brain over the agent (Granite when Ollama answers, the fixed plan otherwise)
        self.bus = EventBus(self.store, lock=self.lock)
        self.agent.emit_hook = self.bus.emit
        tech = cfg.get("technician", {})
        self.planner = Planner(self.store, self.agent, self.bus, client=planner_llm.make_client(),
                               factories=self.factories, health_of=self._health_for_planner, live=live,
                               route_cfg={"start_xy": tech.get("xy_km", [0, 0]), "hours": tech.get("hours_per_day", 7),
                                          "kmph": cfg.get("road_kmph", 22)},
                               lock=self.lock, rules_reply=self._rules_reply, score_audio=self._score_audio,
                               executors={"alert_owner": self._alert_owner,
                                          "ask_check_sensor": self._ask_check_sensor})  # fmt: skip
        if self.planner.llm_on:
            self.agent.driver = "planner"
            self._stop = threading.Event()
            threading.Thread(target=self._planner_worker, name="planner", daemon=True).start()
            # the knowledge-base vectors, off the start-up path (keyword search until they are ready)
            threading.Thread(target=kb.ensure_index, name="kb-index", daemon=True).start()
        from .live_feed import LiveFeed

        self.feed = LiveFeed(self)  # machines a live recorder feeds (server/live_feed.py)
        from .phone import PhoneChecks

        self.phone = PhoneChecks(self)  # the owner's phone as the sensor (server/phone.py)
        from .wa_loops import MechanicDesk

        self.desk = MechanicDesk(self)  # the mechanic's job on WhatsApp (server/wa_loops.py)
        self.transport.send = self._send_out
        self.agent.on_verified = self._signed_record
        live.brain = self
        from .modules.consent import ConsentModule
        from .modules.load import LoadModule
        from .modules.papers import PapersModule
        from .modules.registry import CORE_KINDS, Registry

        self.core_kinds = CORE_KINDS
        self.modules = Registry(self)  # the add-on modules (server/modules)
        from .modules.repair import RepairModule

        self.modules.load([lambda: ConsentModule(self.modules), lambda: PapersModule(self.modules),
                           lambda: RepairModule(self.modules), lambda: LoadModule(self.modules)])  # fmt: skip
        if backfill:
            self.backfill()
        for mid in self.c.machines:  # health from what is already stored, before the next reading arrives
            self.health[mid] = self.assess(mid)
        self.c.on_step.append(self.on_tick)
        self.c.on_sound.append(self._hear)

    # ------------------------------------------------------------------ planner plumbing
    def _planner_worker(self) -> None:
        """With an LLM: events are handled here, so a slow model call never holds the tick lock. What they changed is
        carried out at once: Demo mode holds its clock during a repair, so no next reading would do it."""
        while not self._stop.is_set():
            self.bus.wake.wait(5.0)
            self.bus.wake.clear()
            with contextlib.suppress(Exception):
                if self.bus.drain():
                    self._carry_on()

    def _carry_on(self) -> None:
        with self.lock:
            self.agent.tick()
            self.version += 1
            self.live.version += 1

    def _handle_now(self, ev: Event) -> None:
        """A re-plan somebody waits for: beside the worker, which may be in the middle of a slow model turn. The bus
        lets one thread have an event; whichever it is, the case then goes on."""
        with contextlib.suppress(Exception):  # recorded on the event
            self.bus.handle(ev)
        with contextlib.suppress(Exception):
            self._carry_on()

    def ingest(self, type_: str, **kw: Any) -> dict[str, Any] | None:
        """An event from outside the tick (owner reply, voice note, mechanic). Without an LLM it is handled
        at once; with one the worker picks it up."""
        ev = self.bus.emit(type_, **kw)
        if ev is None:
            return None
        self.planner.act_now(ev)  # an alarm's owner alert goes out now (recorded as a decision)
        if self.planner.llm_on:
            if self.planner.loop is not None and self.planner.loop.waited_for(ev):
                threading.Thread(target=self._handle_now, args=(ev,), name="replan", daemon=True).start()
            return {"queued": ev.idem}
        out = self.bus.handle(ev)
        with self.lock:  # what it set off (an investigation_result, a re-plan's events) runs now too
            self.bus.drain()
            self.agent.tick()
            self.version += 1
            self.live.version += 1
        return out

    def settle(self) -> int:
        """After a message from outside the tick (a WhatsApp reply, a mechanic's message): without an LLM the
        events it set off (repair_done, verify_result, ...) are decided now, not at the next tick (Demo mode holds
        its clock during a repair). With an LLM the planner's worker picks them up."""
        if self.planner.llm_on:
            return 0
        with self.lock:
            n = self.bus.drain()
            if n:
                self.version += 1
                self.live.version += 1
        return n

    def manual_run(self, want_llm: bool) -> dict[str, Any]:
        """The screen's "run the agent" button: one planner event. The fixed-plan alert writer tells the owner
        about every machine past its alarm (the executor, engine "code"), then the planner takes its turn
        (Granite when asked and available, the rules otherwise). Same shape as the old Live.run_agent result.
        """
        import uuid

        got = self.ingest("daily_tick", idem=f"manual:{uuid.uuid4().hex[:10]}", source="screen",
                          payload={"reason": "manual run from the screen", "alert_owner": True, "want_llm": want_llm})  # fmt: skip
        with self.lock:
            last = next((d for d in self.store.decisions(limit=20) if d["engine"] == "code"
                         and d["tool_calls"] and d["tool_calls"][0]["tool"] == "alert_owner"), None)  # fmt: skip
        res = ((last or {}).get("tool_calls") or [{}])[0].get("result") or {}
        return {"run_id": res.get("run_id") or f"planner-{(got or {}).get('queued', '-')}",
                "note": "planner event: alert writer, then the planner's turn", "alerts": res.get("alerts", []),
                "decision": (got or {}).get("decision")}  # fmt: skip

    def _alert_owner(self, mid: str | None) -> dict[str, Any]:
        """The planner's alert executor: the fixed-plan writer drafts the owner's message for every machine
        past its alarm (server/agent.run_rules) and server/owner_alerts sends each once on WhatsApp."""
        got = self.live.run_agent("rules")
        return {"alerts": got["alerts"], "run_id": got["run_id"], "provider": self.live.alerts.provider}

    SENSOR_TEXT: ClassVar[dict[str, str]] = {
        "en": "{name}: no readings are arriving from its phone or sensor. The machine itself may be fine. Please check "
        "that the phone is on, charged and in place.",
        "hi": "{name}: फ़ोन या सेंसर से रीडिंग नहीं आ रही है। मशीन शायद ठीक है। कृपया देखें कि फ़ोन चालू है, चार्ज है "
        "और अपनी जगह पर है।",
        "hi_latn": "{name}: phone ya sensor se reading nahi aa rahi. Machine shayad theek hai. Kripya dekhein ki phone "
        "chalu hai, charge hai aur apni jagah par hai.",
    }  # other languages: English until a native speaker reviews a translation (server/regional_langs.yaml)

    def _ask_check_sensor(self, mid: str) -> str | None:
        """The planner's executor for a quiet sensor: one WhatsApp to the owner (informational, nothing paid,
        nothing controlled), in the owner's language where a text exists. Returns the text, or None (no contact).
        """
        a = self.live.alerts
        m = self.live.c.machines.get(mid)
        to = a.contact(m["factory"], machine=mid) if m else None
        if not m or not to:
            return None
        lang = a.owner_lang(mid)
        body = self.SENSOR_TEXT.get(lang, self.SENSOR_TEXT["en"]).format(name=m["name"])
        a.notifier.send(
            machine=mid, factory=m["factory"], severity="info", to=to, lang=lang, body=body, kind="sensor"
        )
        return body

    def _rules_reply(self, ev: Event) -> dict[str, Any] | None:
        """The rules reply to the owner (owner_agent.run_rules: tools in a fixed order, templates)."""
        from . import owner_agent

        mid = ev.machine
        text = str(ev.payload.get("text") or (self.c.machines[mid]["name"] if mid in self.c.machines else ""))
        if not text:
            return None
        lang = str(ev.payload.get("lang") or owner_agent.detect_lang(text))
        return owner_agent.run_rules(self.live, text, ev.factory, lang)

    def _score_audio(self, mid: str, path: str) -> float | None:
        """A recording the owner sent back: scored against this machine's own normal (1.0 = its alarm)."""
        from edge import features

        model = self.base.model(mid)
        if model is None:
            return None
        audio = features.load(path)
        row = np.full(WIDTH, np.nan)
        row[: summary.DIM] = summary.summarise(
            audio, gate=summary.gate_for(self.c.machines.get(mid, {}).get("type"))
        )
        return float(np.asarray(model.risk(row[None, :]))[0])

    def _cloud_send(self, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.live.link_up:
            raise ConnectionError("link down (top-bar switch)")
        return self.cloud.handle(op, payload)

    # ------------------------------------------------------------------ the agents, per tick
    def backfill(self) -> int:
        """First start on an existing cluster: learn each machine's normal from its recorded history."""
        n = 0
        for mid in self.c.machines:
            if (
                self.base.history(mid, last=1)
                or self.feed.is_live(mid)
                or self.c.machines[mid].get("source") == "live"
            ):
                continue
            rows = [h for h in self.c.history(mid) if h["mode"] != "ims"][-BACKFILL_TICKS:]
            for h in rows:
                with contextlib.suppress(Exception):
                    audio, _ = self.c.audio(mid, h["tick"], h["mode"], h["mix"])
                    self._observe(mid, h["tick"], audio, h["score"], run_agents=False)
                    n += 1
        if n:
            self.activity.record("memory", f"learn normal from {n} recorded readings (first start)", "completed",
                                 reasoning=f"{n} readings replayed into per-machine baselines", tools=["baseline.observe"])  # fmt: skip
        return n

    def _measure(self, mid: str, audio: np.ndarray) -> tuple[dict[str, Any], np.ndarray]:
        gate = summary.gate_for(self.c.machines.get(mid, {}).get("type"))
        return summary.quality(audio, gate=gate), summary.summarise(audio, gate=gate)

    def _hear(self, mid: str, audio: np.ndarray, r: dict[str, Any]) -> None:
        """While the sound is scored (server/sim.py, on_sound): measure it for on_tick, so that the server's
        lock is not held for it."""
        if mid not in self.c.ims:
            r["measured"] = self._measure(mid, audio)

    def _observe(self, mid: str, tick: int, audio: np.ndarray, ae_score: float | None, run_agents: bool = True,
                 measured: tuple[dict[str, Any], np.ndarray] | None = None) -> dict[str, Any]:  # fmt: skip
        row = np.full(WIDTH, np.nan)
        q, row[: summary.DIM] = measured or self._measure(mid, audio)
        row[AE_COL] = np.nan if ae_score is None else ae_score
        ts = self.c.now(tick).timestamp()
        obs = self.base.observe(mid, row, q, ts=ts, source="simulated", reading_id=f"{mid}@{tick}")
        for ev in obs.get("events") or []:
            if ev.get("kind") == "baseline_learned":
                self.activity.record("memory", "store the learned normal", "completed", machine=mid,
                                     reasoning=f"baseline v{ev['version']} from {ev['n']} readings",
                                     tools=["baseline.versions"])  # fmt: skip
            elif ev.get("kind") == "drift":
                self.activity.record("memory", "drift check", "completed", machine=mid,
                                     reasoning=f"drift {ev['drift']}: {ev['result']}", tools=["baseline.drift_check"])  # fmt: skip
        return obs

    def assess(self, mid: str) -> dict[str, Any]:
        hist = self.base.history(mid)
        cases = [c for c in self.store.cases(mid) if "repair" in c["context"]]
        if cases:  # after a repair, judge the machine on what it sounds like now
            at = max(c["context"]["repair"]["at"] for c in cases)
            hist = [h for h in hist if h["ts"] >= at] or hist[-1:]
        last = hist[-1] if hist else None
        v = self._normal(mid, last)
        model = self.base.model(mid, self.base.nearest(mid, last["id"])) if last else None
        ex = None
        if model is not None and last and last["risk"] is not None:
            ex = model.explain(self.base.vectors([last["id"]])[0])
        t = [(h["ts"] - hist[0]["ts"]) / 86400 for h in hist] if hist else []
        est = rul.estimate(t, [h["risk"] if h["risk"] is not None else np.nan for h in hist], RISK_THRESHOLD,
                           window_days=3.0, gap_days=1.0) if hist else None  # fmt: skip
        noisy = False
        if ex and v and last:
            learned = self.base.vectors(v["reading_ids"])
            row = self.base.vectors([last["id"]])[0]
            noisy = adapt.noisy_shed(10.0 * (row[S.mel_mean] - np.median(learned[:, S.mel_mean], axis=0)))
        shed = self._shed_wide(mid)
        source = self._source(mid) if last and last["risk"] is not None and last["risk"] >= 1.0 else None
        reps = [{"what": r["work"], "date": datetime.fromtimestamp(r["done"]).date().isoformat(),
                 "result": r["outcome"]} for r in self.store.repairs(mid)]  # fmt: skip
        now = datetime.now() if self.feed.is_live(mid) else self.c.now()
        h = health.assess(mid, hist, now=now, preset=PRESET.get(self.c.machines[mid]["type"], "flour_mill"),
                          explanation=ex, rul=est, baseline_rows=v["n_rows"] if v else None, noisy_shed=noisy,
                          shed_wide=shed, repairs=reps, source=source).as_dict()  # fmt: skip
        try:  # off / idle / loaded from loudness (edge/baseline.operating_state): the planner's machine_state tool
            state = self.base.operating_state(mid)
        except KeyError:
            state = None
        verdict = None
        if (
            v and last and last["risk"] is not None
        ):  # second opinion: the supervised classifier (edge/classify.py)
            try:
                verdict = classify.judge(self.c.machines[mid]["type"], self.base.vectors([last["id"]])[0],
                                         self.base.vectors(v["reading_ids"]), last["risk"])  # fmt: skip
            except Exception:  # a missing or incompatible model never breaks the assessment
                verdict = None
        start = self._start_check(mid)
        if start and start["far"] and isinstance(h.get("evidence"), list):
            h["evidence"] = [*h["evidence"], f"Start check: its learned normal sounds unlike the other {start['peers']} "
                             f"{self.c.machines[mid]['type']}s here ({start['ratio']}x the usual difference). It may "
                             "already have been worn while Dhadkan learned it: ask a mechanic to check it once."]  # fmt: skip
        h |= {
            "explanation": ex,
            "operating_state": state,
            "classifier": verdict,
            "start_check": start,
            "source": source,
        }
        return self._ask_first(mid, h, hist)

    def _ask_first(self, mid: str, h: dict[str, Any], hist: list[dict[str, Any]]) -> dict[str, Any]:
        """Mostly its loudness changed: the owner is asked about its work before an alarm (server/modules/load.py)."""
        load = self.modules.modules.get("load")
        if load is None:
            return h
        try:
            return load.review(mid, h, hist)
        except Exception as e:  # the question failed: the alarm goes ahead as it is
            self.store.log(
                "system", "module_failed", None, module="load", at="review", error=type(e).__name__
            )
            return h

    def recheck(self, mid: str, ref: str) -> dict[str, Any]:
        """Assess a machine again between two readings: the owner told Dhadkan something about it."""
        with self.lock:
            prev = self.health.get(mid, {}).get("urgency")
            h = self.health[mid] = self.assess(mid)
            if prev != h["urgency"]:
                self.agent.observe(mid, h, reading_ref=ref)
                self._emit_health(ref, mid, prev, h)
                if not self.planner.llm_on:
                    self.bus.drain()
            self.version += 1
            self.live.version += 1
        if self.planner.llm_on:
            self.bus.wake.set()
        return h

    def _normal(self, mid: str, reading: dict[str, Any] | None) -> dict[str, Any] | None:
        """The learned normal a reading is judged by: the machine's first, or, once the owner said its work changed,
        the one the reading is most like (edge/baseline.py, CHANGED WORK)."""
        vs = self.base.versions(mid)
        if not vs or reading is None or len(self.base.loads(mid)) < 2:
            return vs[0] if vs else None
        near = self.base.nearest(mid, reading["id"])
        return next(x for x in vs if x["version"] == near)

    def _loud_db(self, mid: str) -> tuple[float, float] | None:
        """(ts, dB) of this machine's last usable running reading: loudness versus its own learned normal. The
        readings that are not learned from (too loud, or a case is open) count: they are the ones in question.
        """
        rows = [r for r in self.base.history(mid, last=3) if r["running"]]
        try:
            model = self.base.model(mid, self.base.nearest(mid, rows[-1]["id"])) if rows else None
        except KeyError:
            return None
        if model is None:
            return None
        vec = self.base.vectors([rows[-1]["id"]])[0]
        return float(rows[-1]["ts"]), float(20.0 * (vec[S.log_rms][0] - model.loud[0][0]))

    def _shed_wide(self, mid: str) -> bool:
        """This machine and most other running machines in its shed got louder together (edge/adapt.shed_wide)."""
        me = self._loud_db(mid)
        if me is None:
            return False
        f = self.c.machines[mid]["factory"]
        others = []
        for o, m in self.c.machines.items():
            if o == mid or m["factory"] != f:
                continue
            got = self._loud_db(o)
            if got is not None and abs(got[0] - me[0]) <= adapt.SHED_WIDE_WINDOW_S:
                others.append(got[1])
        return adapt.shed_wide(me[1], others)

    def _now_normal(self, mid: str) -> tuple[float, np.ndarray, np.ndarray] | None:
        """(ts, mel_mean of the last usable running reading, learned normal bands) or None."""
        rows = [r for r in self.base.history(mid, last=3) if r["running"]]
        v = self._normal(mid, rows[-1]) if rows else None
        if v is None:
            return None
        key = (mid, v["version"])
        if key not in self._normal_cache:
            self._normal_cache[key] = attribute.normal_bands(self.base.vectors(v["reading_ids"]))
        return (
            float(rows[-1]["ts"]),
            self.base.vectors([rows[-1]["id"]])[0][S.mel_mean],
            self._normal_cache[key],
        )

    def _source(self, mid: str) -> dict[str, Any] | None:
        """Whose sound is this machine's change? Compares the change at every sensor in its shed (edge/attribute)."""
        me = self._now_normal(mid)
        if me is None:
            return None
        f = self.c.machines[mid]["factory"]
        now, normal = {mid: me[1]}, {mid: me[2]}
        for o, m in self.c.machines.items():
            if o == mid or m["factory"] != f:
                continue
            got = self._now_normal(o)
            if got is not None and abs(got[0] - me[0]) <= adapt.SHED_WIDE_WINDOW_S:
                now[o], normal[o] = got[1], got[2]
        if len(now) < 2:
            return None
        return attribute.verdict(mid, now, normal)

    def _start_check(self, mid: str) -> dict[str, Any] | None:
        """Is this machine's learned normal unlike every other machine of its type (edge/adapt.start_check)?"""

        def learned(m: str) -> tuple[int, np.ndarray] | None:
            v = self.base.versions(m)
            if not v:
                return None
            return int(v[0]["version"]), np.median(
                self.base.vectors(v[0]["reading_ids"])[:, S.mel_mean], axis=0
            )

        mine = learned(mid)
        if mine is None:
            return None
        mtype = self.c.machines[mid]["type"]
        peers = {o: learned(o) for o, m in self.c.machines.items() if o != mid and m["type"] == mtype}
        peers = {o: p for o, p in peers.items() if p is not None}
        key = (mid, mine[0], tuple(sorted((o, p[0]) for o, p in peers.items())))
        if key not in self._start_cache:
            self._start_cache[key] = adapt.start_check(mine[1], {o: p[1] for o, p in peers.items()})
        return self._start_cache[key]

    def on_tick(self, tick: int, out: dict[str, tuple[np.ndarray, dict[str, Any]]]) -> None:
        with self.lock:
            t0 = time.perf_counter()
            seen = []
            for mid, (audio, r) in out.items():
                if mid in self.c.ims or self.feed.is_live(mid):
                    continue  # IMS: the classic screen handles it; live: the recorder feeds it (live_feed)
                self._observe(mid, tick, audio, r.get("score"), measured=r.get("measured"))
                seen.append(mid)
            changed = []
            for mid in self.c.machines:
                if self.feed.is_live(mid):
                    continue  # assessed when its own clip arrives (live_feed.reading)
                prev = self.health.get(mid, {}).get("urgency")
                self.health[mid] = self.assess(mid)
                h = self.health[mid]
                run, sensor = self.c.operating(mid)
                self.store.db.execute("INSERT OR REPLACE INTO op_log VALUES (?,?,?,?,?,?,?,?)",
                                      (tick, self.clock(), mid, run, sensor, int(mid in out), h["status"], h["urgency"]))  # fmt: skip
                if h["status"] not in ("learning", "no_signal", "not_running") and mid in out:
                    self.agent.observe(mid, h, reading_ref=f"{mid}@{tick}")
                if prev != h["urgency"]:
                    changed.append(f"{mid}: {prev or '-'} -> {h['urgency']}")
                    self._emit_health(tick, mid, prev, h)
            day = self.c.now().date().isoformat()
            if self.store.meta("planner_day") != day:
                self.store.meta("planner_day", day)
                self.bus.emit("daily_tick", idem=f"day:{day}", payload={"day": day,
                              "open_cases": len(self.store.cases(open_only=True))}, source="brain")  # fmt: skip
            self.store.db.commit()
            quiet = [m for m in self.c.machines if m not in out]
            self.activity.record("observation", f"tick {tick}: read {len(seen)} machines", "completed",
                                 reasoning=f"{len(seen)} readings scored against their own normal"
                                           + (f"; no reading from {', '.join(quiet)}" if quiet else ""),
                                 tools=["summary.quality", "summary.summarise", "baseline.observe"],
                                 running_status="monitoring")  # fmt: skip
            if changed:
                self.activity.record("intelligence", f"tick {tick}: reassess health", "completed",
                                     reasoning="; ".join(changed)[:400], tools=["health.assess", "detectors.explain"])  # fmt: skip
                est = {
                    m: (self.health[m].get("time_to_threshold") or {}).get("status") for m in self.c.machines
                }
                rising = [m for m, s in est.items() if s in ("estimate", "at_threshold")]
                self.activity.record("prediction", f"tick {tick}: time to threshold", "completed",
                                     reasoning=(f"rising trend on {', '.join(rising)}" if rising
                                                else "no rising trend with enough data"), tools=["rul.estimate"])  # fmt: skip
            self.agent.tick()
            self.desk.tick()  # jobs nobody answered in time -> mechanic_no_show
            self.sync.run()
            if not self.planner.llm_on:
                self.bus.drain()  # rules: cheap, deterministic, in the tick
            self.version += 1
            self.live.version += 1
            self.last_tick_ms = round((time.perf_counter() - t0) * 1000, 1)
        if self.planner.llm_on:
            self.bus.wake.set()

    def _emit_health(self, tick: int | str, mid: str, prev: str | None, h: dict[str, Any]) -> None:
        f = self.c.machines[mid]["factory"]
        case = self.store.open_case(mid)
        base = {"machine": mid, "factory": f, "case_id": case and case["id"], "source": "brain"}
        p = {"from": prev, "to": h["urgency"], "status": h["status"], "confidence": h.get("confidence"),
             "evidence": (h.get("evidence") or [])[:3]}  # fmt: skip
        self.bus.emit("health_change", idem=f"health:{mid}:{tick}", payload=p, **base)
        if ag.RANK.get(h["urgency"], 0) >= ag.RANK["inspect"] > ag.RANK.get(prev or "none", 0):
            self.bus.emit("alarm", idem=f"alarm:{mid}:{tick}", payload=p, **base)

    # ------------------------------------------------------------------ the outside world
    def _send_out(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """The agent's and the planner's transport (after the approval gate): owner messages and the
        mechanic's job go over WhatsApp (or the labelled dry run). DHADKAN_AGENT_WHATSAPP=0 keeps them
        internal (the earlier behaviour), except for machines the live recorder feeds."""
        from .notify import env
        from .wa_loops import owner_phone

        if kind not in self.core_kinds:  # a module's action, or nothing: an unknown kind is never "done"
            return self.modules.send(kind, payload)
        mid = payload.get("machine")
        # the command centre's own Twilio path (server/cc_whatsapp.py, DHADKAN_CC_WHATSAPP=1): booking question with
        # a ref, the owner's "1" / "2" decides it. Off, it only logs (status "off") and the WhatsApp loops below run.
        cc = self.wa.send(kind, payload)
        if self.wa.enabled():
            return cc
        if self.feed.is_live(str(mid)) and kind == "notify":
            return self.feed.send(kind, payload)
        if kind == "order_part" and (rep := self.modules.modules.get("repair")) is not None:
            return rep.place_order(payload)  # type: ignore[attr-defined]
        if env.get("DHADKAN_AGENT_WHATSAPP") == "0" or not mid or mid not in self.c.machines:
            return {"id": f"{kind}:{str(payload.get('idem', ''))[:10]}", "dry_run": True}
        if kind == "book_job":
            return self.desk.send_job(payload)
        if kind == "notify":
            alerts = self.live.alerts
            f = self.c.machines[mid]["factory"]
            a = alerts.notifier.send(machine=mid, factory=f, severity="planner", to=owner_phone(alerts, f, mid),
                                     lang=alerts.owner_lang(mid), body=str(payload.get("text", "")), kind="planner")  # fmt: skip
            return {"id": f"alert:{a['id']}", "status": a.get("status"), "provider": alerts.provider}
        return {"id": f"{kind}:{str(payload.get('idem', ''))[:10]}", "dry_run": True}

    def _signed_record(
        self, c: dict[str, Any], res: dict[str, Any], repair_id: int, after_risk: list[float]
    ) -> dict[str, Any]:
        """After verification against baseline v1: the signed repair record (server/prove), with the
        mechanic's photo of the old part (its sha256) and note."""
        import json as _json

        from . import prove

        m = self.c.machines[c["machine"]]
        rep = c["context"].get("repair", {})
        jobs = [j for j in self.desk.jobs(c["id"]) if j["status"] == "done"]
        job = jobs[-1] if jobs else {}
        sim = next(
            (
                r["detail"].get("note")
                for r in self.store.audit(c["id"])
                if r["event"] == "simulated_recovery"
            ),
            None,
        )
        doc = {
            "kind": "dhadkan.repair_record.v1",
            "machine": {"id": c["machine"], "name": m["name"], "type": m["type"], "factory": self.c.factories[m["factory"]]["name"]},
            "case": c["id"], "fault": c["context"].get("fault"),
            "technician": rep.get("technician"), "work": rep.get("work"),
            "old_part_photo_sha256": job.get("photo_sha256"),
            "repaired_at": datetime.fromtimestamp(rep.get("at") or self.clock()).isoformat(timespec="minutes"),
            "verification": res, "against_baseline_version": 1, "after_risk": [round(x, 3) for x in after_risk],
            "demo_note": (f"DEMO: {sim}" if sim else None),
        }  # fmt: skip
        sig = prove.sign(doc)
        self.live.c.db.executescript(prove.SCHEMA)
        cur = self.live.c.db.execute(
            "INSERT INTO repair_records (machine, factory, created, record, sha256, signature, mechanic) VALUES (?,?,?,?,?,?,?)",
            (c["machine"], m["factory"], time.time(), _json.dumps(doc, ensure_ascii=False), sig["sha256"],
             sig["signature"], rep.get("technician")),
        )  # fmt: skip
        self.live.c.db.commit()
        rid = int(cur.lastrowid or 0)
        self.store.log(
            "agent", "repair_record_signed", c["id"], record=rid, sha256=sig["sha256"], repair=repair_id
        )
        return {"id": rid, **sig}

    def open_approval(self, factory: str) -> dict[str, Any] | None:
        """A booking or purchase approval waiting for this factory's owner (answered with 1 / 2)."""
        for a in self.store.approvals(status="requested"):
            if (
                a["kind"] in ("booking", "purchase")
                and a["case_id"]
                and not a["case_id"].startswith("mod:")
                and not self.store.coded(a["id"])
            ):  # a coded question's approval: only "1 <code>" answers it
                c = self.store.case(a["case_id"])
                if self.c.machines.get(c["machine"], {}).get("factory") == factory:
                    return a
        return None

    def open_investigation(self, factory: str) -> dict[str, Any] | None:
        """The newest measurement the planner asked this factory's owner for and has not had back."""
        best = None
        for c in self.store.cases(open_only=True):
            if self.c.machines.get(c["machine"], {}).get("factory") != factory:
                continue
            for meas in c["context"].get("measurements", []):
                if meas["status"] == "asked" and (best is None or meas["asked"] > best[1]["asked"]):
                    best = (c, meas)
        return {"case": best[0], "measurement": best[1]} if best else None

    # ------------------------------------------------------------------ people
    def decide(
        self, approval_id: str, decision: str, by: str, channel: str, ref: str | None = None
    ) -> dict[str, Any]:
        with self.lock:
            row = self.store.approval(approval_id)
            if row is None or str(row["case_id"]).startswith(
                "mod:"
            ):  # a module's question: the coded reply decides
                raise KeyError(approval_id)
            out = self.agent.decide(
                approval_id, decision, by=by, channel=channel, ref=ref or f"{channel}:{int(time.time())}"
            )
            a = self.store.approval(approval_id) or {}
            case = self.store.case(a["case_id"]) if a.get("case_id") else None
            self.ingest("owner_reply", case_id=a.get("case_id"), machine=case and case["machine"],
                        factory=case and self.c.machines.get(case["machine"], {}).get("factory"),
                        idem=f"decide:{approval_id}:{decision}:{channel}", source="owner",
                        payload={"approval_id": approval_id, "decision": decision, "channel": channel, "by": by})  # fmt: skip
            self.agent.tick()
            self.version += 1
            self.live.version += 1
            return out

    def repair_done(self, case_id: str, technician: str, work: str, simulate_recovery: bool) -> None:
        with self.lock:
            c = self.store.case(case_id)
            self.agent.repair_done(case_id, technician, work)
            if self.feed.is_live(c["machine"]):  # live readings carry wall-clock times: so must the repair
                cur = self.store.case(case_id)
                hist = [
                    h
                    for h in self.base.history(c["machine"])
                    if h["source"] == "live" and h["risk"] is not None
                ]
                over = [h["ts"] for h in hist if h["risk"] >= 1.0]
                ctx = cur["context"] | {"repair": {**cur["context"]["repair"], "at": time.time()},
                                        "verify_since": over[0] if over else (hist[0]["ts"] if hist else time.time())}  # fmt: skip
                self.store.update_case(case_id, cur["version"], context=ctx)
            if (
                simulate_recovery and c["machine"] in self.c.ims
            ):  # Demo mode: verified on the replay's readings
                self.store.log("system", "simulated_recovery", case_id, machine=c["machine"],
                               note="after-repair readings are the healthy start of the same NASA IMS run")  # fmt: skip
            elif simulate_recovery:  # SIMULATED: the machine's recordings go back to its normal clips
                self.c.set_mode(c["machine"], "normal", 0.0)
                self.store.log("system", "simulated_recovery", case_id, machine=c["machine"],
                               note="after-repair readings are the unit's recorded normal clips; no real repair happened")  # fmt: skip
            self.agent.tick()
            self.version += 1
            self.live.version += 1

    # ------------------------------------------------------------------ what the command centre shows
    def _shown_health(self) -> dict[str, dict[str, Any]]:
        """Health for the screens. Demo mode's bearing (NASA IMS) has its own score and never went through the
        sound baselines here, so it is shown as the home screen ranks it (Live.ranking), not as "no signal".
        """
        out = dict(self.health)
        if not self.c.ims:
            return out
        for r in self.live.ranking():
            mid = r["machine_id"]
            if mid not in self.c.ims:
                continue
            status, urgency, severity = {
                "alarm": ("repair_soon", "maintenance", "marked"),
                "watch": ("watch", "monitor", "mild"),
            }.get(r["status"], ("normal", "none", "none"))
            out[mid] = {
                **(out.get(mid) or {}),
                "status": status, "urgency": urgency, "severity": severity, "risk": r["risk"],
                "trend": "rising" if r["days_rising"] else "steady", "confidence": "medium",
                "confidence_reasons": ["Demo mode: a recorded bearing test (NASA IMS), not this machine's sound"],
                "evidence": [f"score {r['risk']:.2f}x its alarm level, rising {r['days_rising']} days"],
                "note": "Demo mode: judged on the recorded bearing's own vibration score",
            }  # fmt: skip
        return out

    def _health_for_planner(self, mid: str) -> dict[str, Any] | None:
        """The planner judges Demo mode's bearing as the screens show it, not as a machine nobody has heard."""
        return self._shown_health().get(mid) if mid in self.c.ims else self.health.get(mid)

    def machine_rows(self) -> list[dict[str, Any]]:
        rpm = self.c.cfg.get("nominal_rpm", {})
        out = []
        shown = self._shown_health()
        for mid, m in self.c.machines.items():
            h = shown.get(mid) or {}
            if mid in self.c.ims and (row := next(iter(self.c.history(mid, 1)), None)):
                last = {"risk": h.get("risk"), "source": "simulated",
                        "ts": datetime.fromisoformat(row["ts"]).timestamp()}  # fmt: skip
            else:
                last = next(iter(self.base.history(mid, last=1)), None)
            run, sensor = self.c.operating(mid)
            out.append({
                "id": mid, "name": m["name"], "factory": m["factory"], "type": m["type"], "shape": m["shape"],
                "sound_risk": None if not last or last["risk"] is None else round(last["risk"], 3),
                "temperature_c": None, "vibration": None,  # no such sensors on these machines
                "rpm": rpm.get(m["type"]), "rpm_basis": "nameplate (assumption)",
                "health": h.get("status", "no_signal"), "urgency": h.get("urgency"), "confidence": h.get("confidence"),
                "last_ts": datetime.fromtimestamp(last["ts"]).isoformat(timespec="minutes") if last else None,
                "run": run, "sensor": sensor, "source": last["source"] if last else None,
                "case": (self.store.open_case(mid) or {}).get("id"),
                "live": self.feed.status(mid) if self.feed.is_live(mid) else None,
            })  # fmt: skip
        return out

    def recommendations(self) -> list[dict[str, Any]]:
        out = []
        for mid, h in self._shown_health().items():
            if h.get("urgency") in (None, "none"):
                continue
            case = self.store.open_case(mid)
            pend = self.store.approvals(case["id"], status="requested") if case else []
            plan = (case or {}).get("context", {}).get("plan")
            out.append({"machine": mid, "name": self.c.machines[mid]["name"], "condition": h["status"],
                        "severity": h.get("severity"), "evidence": h.get("evidence", [])[:4],
                        "action": ACTION[h.get("waiting_for") or h["urgency"]], "urgency": h["urgency"], "confidence": h.get("confidence"),
                        "confidence_reasons": h.get("confidence_reasons", []),
                        "approval_required": [a["kind"] for a in pend] or (["booking"] if case and "book_job" in case["plan"] else []),
                        "plan": plan, "case": case and case["id"], "by": "intelligence + planning agents",
                        "note": h.get("note")})  # fmt: skip
        return sorted(out, key=lambda r: -ag.RANK[r["urgency"]])

    def workflows(self) -> list[dict[str, Any]]:
        out = []
        for c in self.store.cases()[-12:]:
            steps = self.store.steps(c["id"])
            stages = []
            for name, members in STAGES:
                st = [s for s in steps if s["name"] in members]
                if name == "Observation":
                    stages.append(
                        {"stage": name, "status": "done", "at": c["opened"], "detail": "case opened"}
                    )
                    continue
                if not st:
                    stages.append({"stage": name, "status": "n/a", "at": None, "detail": None})
                    continue
                live_ = [s for s in st if s["status"] not in ("done", "skipped")]
                status = ("done" if not live_ and any(s["status"] == "done" for s in st) else
                          "skipped" if all(s["status"] == "skipped" for s in st) else live_[0]["status"] if live_ else "done")  # fmt: skip
                at = max((s["updated"] or 0) for s in st)
                detail = next(
                    (ag.summarise(s["name"], s["result"]) for s in reversed(st) if s["result"]), None
                )
                stages.append({"stage": name, "status": status, "at": at, "detail": detail,
                               "error": next((s["error"] for s in live_ if s["error"]), None)})  # fmt: skip
            out.append({"case": c["id"], "machine": c["machine"], "urgency": c["urgency"], "state": c["state"],
                        "technician": c["context"].get("technician"),
                        "outcome": c["outcome"], "opened": c["opened"], "closed": c["closed"], "stages": stages})  # fmt: skip
        return out[::-1]

    def performance(self) -> dict[str, Any]:
        """From the op log only: share of ticks each machine was reported running with a working sensor."""
        th = float(self.c.cfg["tick_hours"])
        rows = self.store.db.execute(
            "SELECT machine, COUNT(*) n, SUM(run='running') running, SUM(run='stopped') stopped,"
            " SUM(sensor='lost') lost, SUM(reading) readings, SUM(urgency NOT IN ('none')) flagged FROM op_log GROUP BY machine"
        ).fetchall()  # fmt: skip
        per = []
        for r in rows:
            n = r["n"] or 1
            per.append({"machine": r["machine"], "ticks": r["n"], "running_share": round(r["running"] / n, 3),
                        "downtime_h": r["stopped"] * th, "no_signal_h": r["lost"] * th,
                        "monitored_share": round(r["readings"] / n, 3), "flagged_share": round((r["flagged"] or 0) / n, 3),
                        "repairs": len(self.store.repairs(r["machine"])),
                        "cases": len(self.store.cases(r["machine"]))})  # fmt: skip
        days = self.store.db.execute(
            "SELECT CAST(ts/86400 AS INTEGER) d, AVG(run='running') running, AVG(urgency NOT IN ('none')) flagged,"
            " SUM(run='stopped') stopped FROM op_log GROUP BY d ORDER BY d"
        ).fetchall()  # fmt: skip
        trend = [{"day": datetime.fromtimestamp(r["d"] * 86400).date().isoformat(), "running_share": round(r["running"], 3),
                  "flagged_share": round(r["flagged"], 3), "downtime_h": r["stopped"] * th} for r in days]  # fmt: skip
        return {"per_machine": per, "trend": trend, "tick_hours": th,
                "note": "Measured only as 'reported running' per reading cycle (simulated stops). There is no "
                        "production counter, so availability, utilisation and OEE are not measured."}  # fmt: skip

    def trends(self, mid: str, last: int = 90) -> list[dict[str, Any]]:
        if mid in self.c.ims:
            return [{"ts": h["ts"], "risk": h["risk"], "excluded": None, "clean": h["risk"] < 1.0}
                    for h in self.c.history(mid, last)]  # fmt: skip
        return [{"ts": datetime.fromtimestamp(h["ts"]).isoformat(timespec="minutes"), "risk": h["risk"],
                 "excluded": h["excluded"], "clean": h["clean"]} for h in self.base.history(mid, last=last)]  # fmt: skip

    def kpis(self) -> dict[str, Any]:
        rows = self.machine_rows()
        board = self.activity.board()
        status = [r["health"] for r in rows]
        healthy = sum(s == "normal" for s in status)
        return {"machines": len(rows), "healthy": healthy,
                "watch": sum(s == "watch" for s in status),
                "alerts": sum(s in ("inspect", "repair_soon", "urgent") for s in status),
                "learning": sum(s == "learning" for s in status),
                "offline": sum(r["run"] == "stopped" or r["sensor"] == "lost" for r in rows),
                "factory_health": f"{healthy} of {len(rows)} machines normal",
                "agents_active": sum(b["status"] in OPEN for b in board),
                "pending_approvals": len(self.store.approvals(status="requested")),
                "open_cases": len(self.store.cases(open_only=True)),
                "link_up": bool(self.live.link_up), "sync": self.sync.status(),
                "mode": "DEMO factory replaying recorded sounds (MIMII / MIMII DUE)"}  # fmt: skip

    def state(self) -> dict[str, Any]:
        with self.lock:
            return {"version": self.version, "clock": self.c.now().isoformat(timespec="minutes"),
                    "kpis": self.kpis(), "machines": self.machine_rows(), "recommendations": self.recommendations(),
                    "agents": self.activity.board(), "timeline": self.activity.runs(60),
                    "workflows": self.workflows(), "approvals": self.store.approvals(),
                    "performance": self.performance(), "messages": self.transport.sent[-20:],
                    "whatsapp": {"mode": self.wa.mode(), "messages": self.wa.messages(20)},
                    "queued": [{"kind": a["kind"], "attempts": a["attempts"], "error": a["error"]}
                               for a in self.store.queued_actions()],
                    "audit_ok": self.store.verify_audit()["ok"], "cloud_events": self.cloud.count("cluster-node"),
                    "planner": planner_trace(self.store, self.planner, limit=6),
                    "last_tick_ms": getattr(self, "last_tick_ms", None)}  # fmt: skip

    def planner_trace(
        self, case_id: str | None = None, machine: str | None = None, limit: int = 8
    ) -> dict[str, Any]:
        """Per case: event -> reasoning -> tool calls -> approvals -> outcome, with tokens and rupees
        (the planner's decisions table; what the command centre and the twin's agent dock show)."""
        with self.lock:
            return planner_trace(self.store, self.planner, case_id, machine, limit)

    def machine_detail(self, mid: str) -> dict[str, Any]:
        with self.lock:
            cases = self.store.cases(mid)
            return {"machine": next(r for r in self.machine_rows() if r["id"] == mid), "health": self._shown_health().get(mid),
                    "trend": self.trends(mid), "baselines": [{k: v[k] for k in ("version", "reason", "status", "n_rows", "approval_ref")}
                                                             for v in self.base.versions(mid)],
                    "cases": [{k: c[k] for k in ("id", "urgency", "state", "outcome", "opened", "closed")} for c in cases],
                    "repairs": self.store.repairs(mid),
                    "agent_runs": [r for r in self.activity.runs(300) if r["machine"] == mid][:30]}  # fmt: skip


def planner_trace(store: Store, planner: Planner, case_id: str | None = None, machine: str | None = None,
                  limit: int = 8) -> dict[str, Any]:  # fmt: skip
    """The planner's decisions grouped by case, newest cases first."""
    rows = store.decisions(case_id=case_id, limit=400)
    if machine:
        rows = [d for d in rows if d["machine"] == machine]
    by: dict[str, list[dict[str, Any]]] = {}
    for d in rows:
        by.setdefault(d["case_id"] or "-", []).append(d)
    order = sorted(by, key=lambda k: max(x["id"] for x in by[k]), reverse=True)[:limit]
    cases = []
    for cid in order:
        ds = by[cid]
        steps = []
        for d in ds:
            ev = store.event(d["event"]) or {}
            steps.append({"decision": d["id"], "at": d["started"], "event": d["event_type"], "source": ev.get("source"),
                          "said": str((ev.get("payload") or {}).get("text") or "")[:200],
                          "engine": d["engine"], "model": d["model"], "status": d["status"],
                          "reasoning": (d["reasoning"] or "")[:600],
                          "tools": [{"tool": c["tool"], "ok": c["ok"], "input": c["input"],
                                     "summary": str((c["result"] or {}).get("summary") or (c["result"] or {}).get("error") or "")[:200]}
                                    for c in d["tool_calls"] or []],
                          "reply": d["reply"], "outcome": d["outcome"],
                          "grounding_ok": (d["grounding"] or {}).get("ok", True),
                          "investigation": ({k: (ev.get("payload") or {}).get(k) for k in ("kind", "asked", "answered",
                                             "confidence_before", "confidence_after")}
                                            if d["event_type"] == "investigation_result" else None),
                          "knowledge": list((d["grounding"] or {}).get("knowledge") or []),
                          "observed": list((d["grounding"] or {}).get("observed") or []),
                          "guardian": [{"target": v.get("target"), "ok": bool(v.get("ok")),
                                        "reasons": [f"{r['rule']}: {r['detail']}" for r in v.get("reasons", [])]}
                                       for v in (d["grounding"] or {}).get("guardian") or []],
                          "a2a": [{"partner": c["input"].get("partner"), "question": str(c["input"].get("question", ""))[:160],
                                   "said": str((c["result"] or {}).get("said") or (c["result"] or {}).get("error")
                                               or (c["result"] or {}).get("clipped", ""))[:240]}
                                  for c in d["tool_calls"] or [] if c["tool"] == "ask_partner_agent"]
                                 + [{"partner": o.get("agent"), "question": str(o.get("question", ""))[:160],
                                     "said": str(o.get("said") or o.get("error") or "")[:240]}
                                    for o in (d["grounding"] or {}).get("a2a_prefetch") or []],
                          "input_tokens": d["input_tokens"], "output_tokens": d["output_tokens"],
                          "cost_inr": d["cost_inr"], "latency_ms": d["latency_ms"]})  # fmt: skip
        c = store.case(cid) if cid != "-" else None
        cases.append({"case": cid, "machine": (c or {}).get("machine") or ds[-1]["machine"],
                      "state": (c or {}).get("state"), "driver": (c or {}).get("context", {}).get("driver"),
                      "approvals": [{k: a[k] for k in ("id", "kind", "status", "decided_by", "channel")}
                                    for a in store.approvals(cid)] if c else [],
                      "actions": [dict(r) for r in store.db.execute(
                          "SELECT kind, status, idem FROM actions WHERE case_id=? ORDER BY created", (cid,))] if c else [],
                      "steps": steps, "tokens": sum(s["input_tokens"] + s["output_tokens"] for s in steps),
                      "cost_inr": round(sum(s["cost_inr"] for s in steps), 4)})  # fmt: skip
    return {"llm": planner.llm_on, "models": {t: planner_llm.model_for(t)[0] for t in planner_llm.TIERS},
            "pending_events": len(store.events(status="pending")), "cases": cases,
            "note": "Granite (local Ollama) chooses the tool calls" if planner.llm_on
            else "no local LLM (Ollama not reachable, or DHADKAN_LLM=0): the fixed plan runs (rules); decisions are still logged"}  # fmt: skip


ACTION = {
    "load": "Waiting for the owner's answer: did its work change?",
    "monitor": "Keep running; watch the next readings (in today's digest).",
    "measure_again": "Record it again for 60 s before anyone is sent.",
    "inspect": "Book an inspection visit.",
    "maintenance": "Plan a repair in the next day.",
    "urgent_owner_attention": "Owner's attention today; whether to stop it is the owner's decision.",
}
STAGES = [
    ("Observation", []),
    ("Investigation", ["recall"]),
    ("Risk assessment", ["request_measurement", "notify_watch", "await_change", "notify_owner_urgent"]),
    ("Maintenance planning", ["plan_inspection", "planner"]),
    ("Technician discovery", ["find_technician", "check_parts", "estimate_cost"]),
    ("Owner approval", ["request_approval", "await_approval"]),
    ("Repair", ["book_job", "await_repair"]),
    ("Verification", ["request_post_repair_readings", "verify_repair"]),
]
