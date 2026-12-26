import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { MechanicScreen } from "./screens/Mechanic";
import { MillScreen } from "./screens/Mill";
import { CommandCentre } from "./cc/CommandCentre";
import { LANGS, type Lang } from "./langs";
import { OwnerScreen } from "./screens/Owner";
import { RecorderScreen } from "./screens/Recorder";
import { PhoneCheckScreen } from "./screens/PhoneCheck";
import { StickersScreen } from "./screens/Stickers";
import { FanTrialScreen } from "./screens/FanTrial";
import { ModulesScreen } from "./screens/Modules";
import { MachineTwinScreen } from "./machine/MachineTwin";
import { LazyMotion, domAnimation } from "framer-motion";
import { get, store, useConnected, useLive, useMeta, type Machine, type PastReading } from "./api";
import { SceneGuard } from "./scene/SceneGuard";
import type { View } from "./scene/CameraRig";
import { saved } from "./saved";
import {
  fmtClock,
  fmtT,
  inr,
  PHONE,
  topVisit,
  twinState,
  usePhone,
  useReducedMotion,
  useTouch,
} from "./theme";
import { ApprovalBar } from "./ui/ApprovalBar";
import { AskPanel, useAsk } from "./ui/Ask";
import { prime } from "./ui/speech";
import { Attention, sortByAttention } from "./ui/Attention";
import { DemoMode } from "./ui/DemoMode";
import { PhonePanel } from "./ui/PhonePanel";
import { Tabs } from "./ui/bits";
import { Drawer, Evaluation, Log, Operator } from "./ui/Drawers";
import { useExplain, useHistory, useKeyboard } from "./ui/hooks";
import { MachinePanel, type TM } from "./ui/MachinePanel";
import { PhoneList } from "./ui/PhoneList";
import { Guide, useGuide } from "./ui/Guide";
import { Help, useShortcuts } from "./ui/Shortcuts";
import { BootSkeleton } from "./ui/Skeleton";

// Desktop starts fetching the 3D code at once, in parallel with the first state; phones never download it.
const sceneChunk = window.matchMedia(PHONE).matches ? null : import("./scene/Scene");
const Scene = lazy(() => sceneChunk ?? import("./scene/Scene"));

/** The System drawer's tabs: what the agent did, how good the models are, the manual controls, the key. */
const SYSTEM = [
  ["log", "Log"],
  ["eval", "Scores"],
  ["operator", "Operator"],
  ["keys", "Help"],
] as const;
type SystemTab = (typeof SYSTEM)[number][0];
type DrawerName = SystemTab | "demo" | "phone" | "ask" | null;
const isSystem = (d: DrawerName): d is SystemTab => SYSTEM.some(([k]) => k === d);

export default function App() {
  const q = new URLSearchParams(location.search);
  const path = window.location.pathname.replace(/\/+$/, "");
  if (path === "/record") return <PhoneCheckScreen />; // the owner's phone as the sensor (server/phone.py)
  if (path === "/record/stickers") return <StickersScreen />;
  if (path === "/record/trial") return <FanTrialScreen />;
  const view = q.get("view"); // phone screens: ?view=owner&f=A&lang=hi, ?view=mechanic&f=A
  if (view === "owner") {
    const lang = (q.get("lang") ?? "hi") as Lang;
    return <OwnerScreen factory={q.get("f") ?? "A"} lang={LANGS.includes(lang) ? lang : "hi"} />;
  }
  if (view === "mechanic") return <MechanicScreen factory={q.get("f")} />;
  if (view === "modules") {
    const lang = (q.get("lang") ?? "hi") as Lang;
    return <ModulesScreen factory={q.get("f") ?? "A"} lang={LANGS.includes(lang) ? lang : "hi"} />;
  }
  if (view === "mill") return <MillScreen />;
  if (view === "record") return <RecorderScreen />; // live recorder (PWA): a phone or the laptop mic
  if (view === "machine" && q.get("m")) return <MachineTwinScreen id={q.get("m") as string} />; // one machine, close up
  // the command centre packs three dense columns: phones and portrait tablets get the factory floor instead
  const narrow = window.matchMedia("(max-width: 1023px)").matches;
  if (view === "cc" && !narrow) return <CommandCentre />;
  // The factory floor is the home page: the 3D digital twin, Needs attention, Demo mode (?view=floor and
  // the old ?view=twin open it too).
  return (
    <LazyMotion features={domAnimation} strict>
      <Main />
    </LazyMotion>
  );
}

/** True once the connection has been down for `ms`: the socket drops and comes back within a second or two
 * (a proxy's idle timeout, a phone waking), and a banner that came and went each time read as a flicker. */
function useLostFor(connected: boolean, ms: number) {
  const [lost, setLost] = useState(false);
  useEffect(() => {
    if (connected) {
      setLost(false);
      return;
    }
    const t = setTimeout(() => setLost(true), ms);
    return () => clearTimeout(t);
  }, [connected, ms]);
  return lost;
}

function Main() {
  const state = useLive();
  const meta = useMeta();
  const connected = useConnected();
  const lost = useLostFor(connected, 5000);
  const phone = usePhone();
  const touch = useTouch();
  const reduced = useReducedMotion();
  useKeyboard(phone);
  // phones open on the plain list; the light 3D factory is one tap away and only then downloaded
  const [phone3d, setPhone3d] = useState(() => saved("dhadkan.phoneView") === "3d");
  const pickPhoneView = (on: boolean) => {
    setPhone3d(on);
    saved("dhadkan.phoneView", on ? "3d" : "list");
  };
  const [view, setView] = useState<View>(() => {
    const m = new URLSearchParams(location.search).get("m"); // ?m=B-F1 opens a machine directly
    return m ? { kind: "machine", id: m } : { kind: "cluster" };
  });
  const [hover, setHover] = useState<string | null>(null);
  // ?panel=record opens "Record with phone" (the QR on the panel leads a phone here, inside the whole app)
  const [drawer, setDrawer] = useState<DrawerName>(() =>
    new URLSearchParams(location.search).get("panel") === "record" ? "phone" : null,
  );

  const selId = view.kind === "machine" ? view.id : null;
  // phone 3D: the machine panel starts low so the 3D machine stays in view; tap the grip for the whole panel
  const [sheetFull, setSheetFull] = useState(false);
  useEffect(() => setSheetFull(false), [selId]);
  const [inside, setInside] = useState(false); // phone 3D: the opened-up machine takes the panel's place
  const tick = state?.tick ?? -1;
  const hist = useHistory(selId, tick);
  const histRows = useMemo(
    () => (selId && hist.data?.machine === selId ? hist.data.rows : []),
    [selId, hist.data],
  );

  // ---- time machine: idx into the selected machine's history rows; null = live
  const [idx, setIdx] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [pastReading, setPastReading] = useState<PastReading | null>(null);
  const live = useCallback(() => {
    setIdx(null);
    setPlaying(false);
  }, []);
  useEffect(live, [selId, live]);
  const row = idx !== null ? histRows[idx] : undefined;
  useEffect(() => {
    if (!selId || !row) {
      store.backToLive();
      setPastReading(null);
      return;
    }
    let on = true;
    get<PastReading>(`/api/reading/${selId}?tick=${row.tick}`)
      .then((r) => {
        if (!on) return;
        store.travel(selId, r);
        setPastReading(r);
      })
      .catch(() => on && setPastReading(null));
    return () => {
      on = false;
    };
  }, [selId, row]);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      setIdx((i) => {
        const next = (i ?? -1) + 1;
        if (next >= histRows.length - 1) {
          setPlaying(false);
          return null;
        }
        return next;
      });
    }, 600);
    return () => clearInterval(t);
  }, [playing, histRows.length]);
  const step = useCallback(
    (n: number) => {
      if (!histRows.length) return;
      setPlaying(false);
      setIdx((i) => {
        const next = Math.max(0, Math.min(histRows.length - 1, (i ?? histRows.length - 1) + n));
        return next === histRows.length - 1 ? null : next;
      });
    },
    [histRows.length],
  );
  const play = useCallback(() => {
    if (playing) setPlaying(false);
    else {
      if (idx === null) setIdx(0);
      setPlaying(true);
    }
  }, [playing, idx]);
  const tm: TM = {
    idx,
    playing,
    setIdx: (i) => {
      setPlaying(false);
      setIdx(i >= histRows.length - 1 ? null : i);
    },
    play,
    live,
  };

  // the selected machine as it stood at the scrubbed reading
  const machines = useMemo<Machine[]>(() => {
    if (!state) return [];
    if (!row || !pastReading || !selId) return state.machines;
    return state.machines.map((m) =>
      m.id !== selId
        ? m
        : {
            ...m,
            risk3: row.risk3,
            status: row.status,
            mode: row.mode,
            mix: row.mix,
            band_z: pastReading.band_z,
            forecast: row.forecast ?? m.forecast,
            rupees_at_risk: 0,
            // only what was known then: the owner's label and registry matches came later
            known_fault: null,
            registry: null,
            days_rising: daysRising(histRows.slice(0, (idx ?? 0) + 1)),
            latest: m.latest && {
              ...m.latest,
              tick: row.tick,
              ts: row.ts,
              risk: row.risk,
              score: pastReading.score,
              clip: pastReading.clip,
              mode: row.mode,
              mix: row.mix,
              match_cos: null,
              match_level: null,
            },
          },
    );
  }, [state, row, pastReading, selId, histRows, idx]);

  const sel = selId ? machines.find((m) => m.id === selId) : undefined;
  const ex = useExplain(selId, tick, Boolean(sel && idx === null));
  const shed =
    meta && view.kind === "shed"
      ? meta.factories.find((f) => f.id === view.factory)
      : sel && meta
        ? meta.factories.find((f) => f.id === sel.factory)
        : undefined;

  const back = useCallback(() => {
    if (drawer) return setDrawer(null);
    setView({ kind: "cluster" });
  }, [drawer]);

  useShortcuts({
    back,
    help: () => setDrawer((d) => (d === "keys" ? null : "keys")),
    drawer: (d) => setDrawer((cur) => (cur === d ? null : d)),
    cluster: () => setView({ kind: "cluster" }),
    shed: (i) => {
      const f = meta?.factories[i];
      if (f) setView({ kind: "shed", factory: f.id });
    },
    machine: (dir) => {
      if (!state) return;
      const inShed = state.machines.filter((m) => m.factory === (sel?.factory ?? shed?.id));
      if (!inShed.length) return;
      const at = inShed.findIndex((m) => m.id === sel?.id);
      const next = inShed[(at + dir + inShed.length) % inShed.length];
      setView({ kind: "machine", id: next.id });
    },
    step: sel ? step : undefined,
    play: sel ? play : undefined,
    live: sel ? live : undefined,
    demo: () => setDrawer((d) => (d === "demo" ? null : "demo")),
  });

  const chat = useAsk(selId);
  const askAbout = (text: string) => {
    setDrawer("ask");
    chat.ask(text);
  };

  // the guide opens by itself on the first visit (not when a phone arrives from the QR to record)
  const guide = useGuide(Boolean(state && meta) && drawer !== "phone");
  const guidePick = useCallback(() => {
    const first = state ? sortByAttention(state.machines)[0] : undefined;
    setDrawer(null);
    if (first) setView({ kind: "machine", id: first.id });
  }, [state]);
  const guideUnpick = useCallback(() => setView({ kind: "cluster" }), []);
  const guideEl = guide.open && (
    <Guide
      phone={phone}
      onClose={guide.close}
      onPick={guidePick}
      onUnpick={guideUnpick}
      onKeys={() => setDrawer("keys")}
    />
  );

  if (!state || !meta) return <BootSkeleton phone={phone} connected={connected} />;

  const replay = state.replay;
  const openDemo = () => setDrawer("demo");
  const seeding = replay.on && replay.t === null && (replay.progress ?? 1) < 1;
  const panel = sel && (
    <MachinePanel
      m={sel}
      meta={meta}
      tickHours={state.tick_hours}
      onClose={back}
      flat={phone}
      hist={hist}
      ex={ex}
      tm={tm}
      messages={state.messages}
      route={state.route}
      alerts={state.alerts}
      tick={state.tick}
      version={state.version}
      onAsk={askAbout}
      onInside={
        phone
          ? () => {
              pickPhoneView(true);
              setView({ kind: "machine", id: sel.id, close: true });
            }
          : undefined
      }
      hotBands={
        idx === null && ex.data?.status === "ok" ? [ex.data.lo_band ?? 0, ex.data.hi_band ?? 0] : null
      }
    />
  );
  const toggle = (d: DrawerName) => {
    if (d === "ask" && chat.voice) prime(); // this tap lets an iPhone read the answers aloud later
    setDrawer(drawer === d ? null : d);
  };
  const closeDrawer = () => setDrawer(null);
  const right = isSystem(drawer) ? (
    <Drawer
      key="system"
      title="System"
      onClose={closeDrawer}
      reduced={reduced}
      tabs={<Tabs label="system" tabs={SYSTEM} value={drawer} onChange={setDrawer} />}
    >
      {drawer === "log" && <Log state={state} />}
      {drawer === "eval" && <Evaluation meta={meta} />}
      {drawer === "operator" && <Operator state={state} meta={meta} />}
      {drawer === "keys" && <Help meta={meta} />}
    </Drawer>
  ) : drawer === "demo" ? (
    <Drawer key="demo" title="Demo mode" onClose={closeDrawer} reduced={reduced}>
      <DemoMode state={state} faultMachine={meta.fault_machine} />
    </Drawer>
  ) : drawer === "phone" ? (
    <Drawer key="phone" title="Record with phone" onClose={closeDrawer} reduced={reduced}>
      <PhonePanel phone={phone} />
    </Drawer>
  ) : drawer === "ask" ? (
    <Drawer key="ask" title="Ask Dhadkan" onClose={closeDrawer} reduced={reduced}>
      <AskPanel
        chat={chat}
        machine={sel ?? null}
        nameOf={(id) => machines.find((m) => m.id === id)?.name ?? id}
        onOpen={(id) => {
          setView({ kind: "machine", id });
          setDrawer(null);
        }}
        focus={!touch && !phone}
      />
    </Drawer>
  ) : (
    panel
  );

  const banner = lost && (
    <div className="banner" role="status">
      Lost the connection to the server. Retrying every 1.5 s; the last readings stay on screen.
    </div>
  );

  if (phone)
    return (
      <div className={`app is-phone ${phone3d ? "phone-3d" : ""} ${right ? "panel-open" : ""}`}>
        <TopBar
          state={state}
          meta={meta}
          phone
          seeding={seeding}
          drawer={drawer}
          toggle={toggle}
          onGuide={guide.show}
        />
        <div className="phone-switch" role="group" aria-label="how to show the factories">
          <button
            className={`btn ghost ${phone3d ? "" : "on"}`}
            aria-pressed={!phone3d}
            onClick={() => pickPhoneView(false)}
          >
            List
          </button>
          <button
            className={`btn ghost ${phone3d ? "on" : ""}`}
            aria-pressed={phone3d}
            onClick={() => pickPhoneView(true)}
          >
            3D factory
          </button>
        </div>
        {banner}
        {phone3d ? (
          <main className="stage">
            <SceneGuard>
              <Suspense fallback={<div className="skel scene-skel" aria-label="loading the 3D view" />}>
                <Scene
                  state={state}
                  machines={machines}
                  meta={meta}
                  view={view}
                  reduced={reduced}
                  hover={hover}
                  onHover={setHover}
                  onView={setView}
                  onDemo={openDemo}
                  onInside={setInside}
                  lite
                  touch
                />
              </Suspense>
            </SceneGuard>
            {right && !(inside && right === panel) && (
              <section className={`sheet ${sheetFull ? "full" : ""}`} aria-label={sel ? sel.name : "panel"}>
                <button
                  className="sheet-grip"
                  aria-label={sheetFull ? "show more of the machine" : "show the whole panel"}
                  aria-expanded={sheetFull}
                  onClick={() => setSheetFull((v) => !v)}
                />
                {right}
              </section>
            )}
          </main>
        ) : (
          <main className="stage">
            {right ?? (
              <PhoneList state={state} meta={meta} onPick={(id) => setView({ kind: "machine", id })} />
            )}
          </main>
        )}
        {/* a machine's panel carries its own yes/no, and an open panel needs the whole screen */}
        {!right && (
          <ApprovalBar
            messages={state.messages}
            factories={meta.factories}
            machines={state.machines}
            route={state.route}
            reduced={reduced}
            compact
          />
        )}
        {guideEl}
      </div>
    );

  return (
    <div className="app desk">
      <TopBar
        state={state}
        meta={meta}
        phone={false}
        seeding={seeding}
        drawer={drawer}
        toggle={toggle}
        onGuide={guide.show}
      />
      {banner}
      <div className={`body ${right ? "with-right" : ""}`}>
        <Attention
          state={state}
          meta={meta}
          machines={machines}
          selected={selId}
          hover={hover}
          onPick={(id) => setView({ kind: "machine", id })}
          onHover={setHover}
        />
        <main className="stage">
          <SceneGuard>
            <Suspense fallback={<div className="skel scene-skel" aria-label="loading the 3D view" />}>
              <Scene
                state={state}
                machines={machines}
                meta={meta}
                view={view}
                reduced={reduced}
                hover={hover}
                onHover={setHover}
                onView={setView}
                onDemo={openDemo}
                touch={touch}
                lite={
                  touch
                } /* tablets and phones held sideways: the phone's lighter 3D, not the laptop's effects */
              />
            </Suspense>
          </SceneGuard>
        </main>
        <div className="right" aria-hidden={!right}>
          {right}
        </div>
      </div>
      {guideEl}
    </div>
  );
}

/** Big numbers only: how many machines are fine, near alarm, alerting; rupees at risk; the next stop. */
function TopBar({
  state,
  meta,
  phone,
  seeding,
  drawer,
  toggle,
  onGuide,
}: {
  state: NonNullable<ReturnType<typeof useLive>>;
  meta: NonNullable<ReturnType<typeof useMeta>>;
  phone: boolean;
  seeding: boolean;
  drawer: DrawerName;
  toggle: (d: DrawerName) => void;
  onGuide: () => void;
}) {
  const tw = state.machines.map(twinState);
  const ok = tw.filter((t) => t === "normal").length;
  const watch = tw.filter((t) => t === "watch").length;
  const alert = tw.filter((t) => t === "alert").length;
  const learning = tw.filter((t) => t === "learning").length;
  const offline = state.machines.filter(
    (m) => m.operating?.running === false || m.operating?.sensor === "lost",
  ).length;
  const rupees = state.machines.reduce((a, m) => a + m.rupees_at_risk, 0);
  const leg = topVisit(state.route, state.messages, state.machines);
  const legMachine = leg && state.machines.find((m) => m.id === leg.machine);
  const legFactory = leg && meta.factories.find((f) => f.id === leg.factory);
  const repair = state.machines.find((m) => m.maintenance?.visit); // a repair the owner said yes to goes first
  const visit = repair?.maintenance?.visit;
  const replay = state.replay;
  return (
    <header className="top">
      <div className="brand">
        <b className="brand-name">
          <svg className="brand-mark" viewBox="0 0 40 16" aria-hidden>
            <path d="M0 9h9l2.5-5 4 10 3.5-12 3 9 2-2h16" />
          </svg>
          Dhadkan
        </b>
        <span className="muted small mono">{state.clock ? fmtClock(state.clock) : "no readings"}</span>
      </div>
      {seeding ? (
        <div className="kpis">
          <div className="kpi wide">
            <span className="kpi-label">Recording 14 days of readings</span>
            <div className="bar">
              <span style={{ width: `${Math.round((replay.progress ?? 0) * 100)}%` }} />
            </div>
          </div>
        </div>
      ) : (
        <div className="kpis" aria-label="cluster at a glance">
          <div className="kpi">
            <span className="kpi-num mono">{ok}</span>
            <span className="kpi-label">
              <i className="kdot kdot-normal" />
              normal
            </span>
          </div>
          <div className="kpi">
            <span className={`kpi-num mono ${watch ? "amber" : "dim"}`}>{watch}</span>
            <span className="kpi-label">
              <i className="kdot kdot-watch" />
              watch
            </span>
          </div>
          <div className="kpi">
            <span className={`kpi-num mono ${alert ? "accent" : "dim"}`}>{alert}</span>
            <span className="kpi-label">
              <i className="kdot kdot-alert" />
              alert
            </span>
          </div>
          {learning > 0 && (
            <div className="kpi" title="Still learning what its normal sounds like: no alarms until it has">
              <span className="kpi-num mono muted">{learning}</span>
              <span className="kpi-label">
                <i className="kdot kdot-learning" />
                learning
              </span>
            </div>
          )}
          {offline > 0 && (
            <div className="kpi">
              <span className="kpi-num mono muted">{offline}</span>
              <span className="kpi-label">{phone ? "stopped" : "stopped / no signal"}</span>
            </div>
          )}
          {!phone && (
            <>
              <span className="kpi-sep" aria-hidden />
              <div className="kpi">
                <span className={`kpi-num mono ${rupees ? "accent" : ""}`}>{inr(rupees)}</span>
                <span className="kpi-label">at risk, next 2 days</span>
              </div>
              <span className="kpi-sep" aria-hidden />
              {visit && (
                <div className="kpi wide">
                  <span className="kpi-num small-num">{`${repair?.name} · ${visit.who ?? "nobody yet"}`}</span>
                  <span className="kpi-label">
                    {visit.who ? `mechanic booked · ${visit.when}` : "looking for a mechanic"}
                  </span>
                </div>
              )}
              <div className="kpi wide" hidden={!!visit}>
                <span className="kpi-num small-num">
                  {leg
                    ? `${legMachine?.name ?? leg.machine} · ${legFactory?.name.split(" ")[0] ?? leg.factory}`
                    : "No visit planned"}
                </span>
                <span className="kpi-label">{leg ? leg.words : "technician"}</span>
              </div>
            </>
          )}
        </div>
      )}
      <div className="controls">
        <button
          data-guide="phone"
          className={`btn yes ${drawer === "phone" ? "on" : ""}`}
          onClick={() => toggle("phone")}
          title="Check a machine's sound with a phone: QR code, upload, verdict on WhatsApp"
          aria-label="Record with phone"
        >
          {phone ? "Record" : "Record with phone"}
        </button>
        <button
          data-guide="ask"
          className={`btn ghost ${drawer === "ask" ? "on" : ""}`}
          onClick={() => toggle("ask")}
          title="Ask about any machine, cost or repair (A)"
        >
          Ask
        </button>
        <button
          data-guide="demo"
          className={`btn ghost ${drawer === "demo" ? "on" : ""}`}
          onClick={() => toggle("demo")}
          title="Replay a real bearing failure with a WhatsApp alert, or the 14-day story"
        >
          {phone ? "Demo" : "Demo mode"}
          {(state.demo.on || replay.on) &&
            (phone ? (
              <i className="running-dot" role="img" aria-label="running" />
            ) : (
              <span className="running mono">{replay.on && replay.t !== null ? fmtT(replay.t) : "on"}</span>
            ))}
        </button>
        <button
          data-guide="system"
          className={`btn ghost ${isSystem(drawer) ? "on" : ""}`}
          onClick={() => toggle(isSystem(drawer) ? drawer : "log")}
          title="Decision log (L), model scores (E), operator controls (O), help (?)"
        >
          System
        </button>
        <button
          className="btn ghost"
          data-guide="guide"
          onClick={onGuide}
          title="How to use this screen, step by step"
        >
          Guide
        </button>
      </div>
    </header>
  );
}

/** Consecutive days (incl. the last) the daily mean risk went up; 0 = not rising. Same rule as the agent. */
function daysRising(rows: { ts: string; risk: number }[]) {
  const byDay = new Map<string, number[]>();
  for (const r of rows) byDay.set(r.ts.slice(0, 10), [...(byDay.get(r.ts.slice(0, 10)) ?? []), r.risk]);
  const means = [...byDay.values()].map((v) => v.reduce((a, b) => a + b, 0) / v.length);
  let k = 0;
  while (k + 1 < means.length && means[means.length - 1 - k] > means[means.length - 2 - k]) k++;
  return k ? k + 1 : 0;
}
