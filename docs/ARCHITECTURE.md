# Architecture

Five stages: **Listen → Understand → Tell → Fix → Prove**. Each one works without the next. The owner
makes every decision, and **no code path can stop a machine** (`tests/test_guardrails.py`).

```mermaid
flowchart LR
  subgraph Edge["Phone (edge/, offline)"]
    MIC["mic, 10 s readings"] --> FE["log-mel windows<br/>features.py"] --> AE["autoencoder .tflite<br/>runtime.py"]
    AE --> AD["learning period, drift-safe level,<br/>noisy-shed flag<br/>adapt.py"]
    AD --> OB["offline outbox<br/>outbox.py"]
  end
  subgraph Server["server/ (FastAPI + WebSocket, 2 Hz)"]
    OB --> SIM["readings<br/>sim.py, app.py"]
    SIM --> FC["days to fault level<br/>forecast.py (IMS-calibrated)"]
    SIM --> DX["diagnosis card<br/>diagnosis.py + faults.yaml"]
    VIB["vibration (optional)<br/>faulttype.py (CWRU)"] --> DX
    SIM -. "only when the fault<br/>is not named" .-> UN["Granite (local Ollama)<br/>understand.py"] --> DX
    DX --> OA["owner_alerts.py"]
    OA --> POL["quiet hours, power cuts,<br/>daily digest<br/>notify/policy.py"]
    POL --> NT["notify/service.py<br/>WhatsApp → SMS → queue"]
    NT --> WA["notify/whatsapp.py<br/>Meta Cloud API / Twilio"]
    WA -->|"reply 1 / button"| FIX["fix.py: mechanic job<br/>(needs logged approval)"]
    WA -->|"voice note"| FOLK["folk.py (Whisper)<br/>weak label"]
    FIX --> PROVE["prove.py: re-record,<br/>signed record, passport"]
    WA -->|"Namaste"| ONB["onboard.py<br/>presets.yaml"]
  end
  subgraph Web["web/ (React + Vite + r3f)"]
    D3["cluster screen (desktop, black)"]
    OW["owner screen (phone, white)"]
    ME["mechanic screen (phone, white)"]
  end
  Server --> Web
```

## Modules

| stage | module | does | needs |
|---|---|---|---|
| Listen | `edge/features.py`, `edge/model.py`, `edge/train.py` | log-mel windows, conv autoencoder trained on normal sound only, TFLite export, evaluation | DCASE 2020 / MIMII DUE |
| | `edge/runtime.py` | the `.tflite` as the phone runs it: score, per-band deviation, fingerprint | |
| | `edge/adapt.py` | learning period, alarm level, drift-safe adaptation, noisy-shed flag | |
| | `edge/listen_eval.py` | RMS-threshold baseline, edge cost (size, ms) | |
| | `edge/ims.py`, `edge/faulttype.py` | NASA IMS run-to-failure calibration; CWRU fault-type classifier | IMS, CWRU |
| Understand | `server/diagnosis.py`, `server/faults.yaml` | severity rules and the diagnosis card; every ₹, part and warranty value is cited here | |
| | `server/understand.py` | Granite second look (JSON schema output, text-only: the spectrogram goes as a note; cost log) | Ollama (optional) |
| | `server/folk.py` | owner's words / voice notes → weak label (local Whisper, lexicon, Granite for unknown words) | |
| Tell | `server/owner_alerts.py` | builds the alert from the card, media, sends; replies, voice notes, onboarding | |
| | `server/notify/policy.py` | quiet hours, power cuts, daily digest, templates, buttons | |
| | `server/notify/service.py` | alert log, outbox, WhatsApp → SMS fallback, escalation after 2 h, release of held alerts | |
| | `server/notify/whatsapp.py` | Meta Cloud API and Twilio providers, signed webhooks, media download | keys in `.env` |
| Fix | `server/fix.py` | mechanic job (refused without logged approval), parts forecast, dealer batch | |
| Prove | `server/prove.py` | repair verification, Ed25519-signed record (PDF), health passport, owner-only mechanic stats | `keys/` (auto-created) |
| Setup | `server/onboard.py`, `data/presets.yaml` | WhatsApp onboarding, presets, factory profile, baseline clips | |
| Demo | `server/sim.py`, `server/imsdemo.py`, `server/agent.py`, `server/route.py` | 3 simulated factories replaying real recordings; Demo mode (NASA IMS); route planning | |

## Per-machine learning and the maintenance agent (PS 4.3 pass, 2026-11-16)

```mermaid
flowchart LR
  subgraph Node["Factory node (phone / shed PC): works offline"]
    DEV["phone mic / ESP32 vibration /<br/>upload / simulated<br/>server/ingest.py"] --> SUM["reading summary + quality<br/>edge/summary.py"]
    SUM --> BL["this machine's baseline<br/>learning, versions, drift guard<br/>edge/baseline.py"]
    BL --> DET["detector chosen on selection units<br/>edge/detectors.py, edge/compare.py"]
    DET --> HE["health: status, urgency, confidence,<br/>time to threshold<br/>server/health.py, edge/rul.py"]
    HE --> AG["maintenance agent<br/>case, plan, approvals, audit<br/>server/maint/agent.py"]
    AG --> TL["technicians, parts, cited costs<br/>server/maint/tools.py"]
    AG --> Q["action queue (sent once)"]
  end
  Q -->|"when online"| CL["cloud: audit replica,<br/>owner replies (WhatsApp)<br/>server/maint/sync.py"]
  CL -->|"decisions"| AG
  AG --> UI["?view=mill<br/>web/src/screens/Mill.tsx"]
```

| module | does |
|---|---|
| `edge/summary.py` | one reading → 254 numbers (loudness, mel band statistics, MFCC) + quality (clipped, dropout, too short); never audio |
| `edge/detectors.py` | RMS, spectral shape, transient, MFCC-Mahalanobis, Isolation Forest, calibrated autoencoder; each fitted on one machine's normal readings, out-of-fold calibrated; explanation of what changed |
| `edge/compare.py` | chooses the detector on selection units, reports on held-out units |
| `edge/baseline.py` | per machine: learning period, baseline versions, readings never learned (high, during a case, after a restart, off, unusable), small drift adapts only if clear anomalies stay flagged, large drift needs the owner |
| `edge/rul.py` | time to the maintenance threshold with a calibrated range; explicit insufficient-data, no-trend and at-threshold states; IMS leave-one-out evaluation |
| `server/health.py` | readings → status, urgency (monitor, measure again, inspect, maintenance, urgent owner attention), confidence with named reasons, plain-word evidence, next check |
| `server/maint/store.py` | the agent's memory: machines, cases, steps, idempotent actions, approvals, repairs, hash-chained audit |
| `server/maint/agent.py` | one case per anomaly; steps persisted (restart resumes); gated paid actions; recovery from network, provider, technician and crash failures; verification against baseline v1 |
| `server/maint/sync.py` | idempotent push of the audit chain (tampering refused), pull of the owner's WhatsApp decisions, first-decision-wins conflicts asked again |
| `server/maint/evaluate.py` | 200 randomised fault-injection runs of the workflow |
| `server/flourmill.py`, `server/mill_api.py` | the end-to-end story on recorded readings; `/api/mill/*` |
| `server/ingest.py`, `hardware/`, `tools/sim_device.py` | device readings labelled live / upload / simulated, idempotent per device sequence number |

Guardrails added in this pass (tested): `book_job` and `order_part` refuse without an approved
approval of the right kind for the same case, checked when created and again when sent; questions
expire when a case closes; a stop is only ever a question to the owner, whose answer is logged.

## The 3D digital twin (web/src/scene/, 2026-11-16)

Every 3D machine is keyed by the backend's machine id (`/api/state` → `machines[].id`) and drawn from
these fields only:

| visual | backend field | rule |
|---|---|---|
| ring colour | `status`, `operating` | green normal, amber watch, orange alert (alarm or registry match), dashed grey stopped / no signal / no reading, blue-grey learning (`theme.twinState`) |
| ring fill | `risk3` | share of its own alarm level, on watch and alert |
| ring pulse | state | faint breathing (normal), gentle wave (watch), stronger wave every 1.6 s (alert), none (offline) |
| pulleys, fans, impellers, belts, mill feeder | `operating.running` | turn at the type's assumed nameplate rpm; a confirmed stop (`running: false`) spins them down over ~2 s; a lost sensor (`running: null`) keeps the last known state and the label says "no signal · last HH:MM" |
| shake | live frame `risk` | only while running; no live frame for a stopped or silent machine |
| sound ripples | live frame `energy` | only from live readings |
| sensor LED | `operating.sensor`, `latest.tick` | green with a flash on each new reading; dim when nothing new (stopped); dark when lost |
| gateway LED (per bay) | `link.up` | green; amber blinking while the link is down and readings wait in the outbox |
| conveyor | `operating.running` of the bay's machines | runs while any machine in the bay runs |
| labels | `name`, `twinWords` | risk as "0.89× alarm", never a health %; "simulated" when a demo control set the state |

Stopped vs lost sensor: both produce no new reading (`server/sim.py` skips them), and the live 2 Hz frame
stream drops them (`Live._analyse`), so no old reading is ever streamed as live. `POST
/api/machine/{id}/operating` is the SIMULATED control behind the panel's *Simulate* buttons; every state it
sets is flagged `simulated` until restored. There is no temperature sensor in Dhadkan, so none is shown.

Camera: left drag rotates, right drag pans, the wheel zooms (OrbitControls with damping); click flies to a
machine, double click flies closer, *Whole factory view* (or Esc) returns. A slow sway runs only after 8 s
without input, and the factory never spins. Rendering: one instanced mesh per part type (76 draw calls,
~73k triangles for 3 bays and 12 machines, before the factory floor below); `PerformanceMonitor` drops
bloom, ambient occlusion and the workers, then the pixel ratio, if the frame rate falls. Measured 54-57 fps on this Mac with and without a 4x CPU throttle
(`?debug`); not measured on a low-end laptop.

### The factory floor twin (twin/factory-floor, 2026-12-05)

The floor (`?view=floor`, also `?view=cluster`) is now a cut-away factory. What is real and what is not:

| shown | source | real? |
|---|---|---|
| shed buildings, process lines, machine positions, utilities (grid pole, transformer, DBs, compressor and receiver, water tank, sump, hopper, dispatch) and every power / air / water / material link | `data/sim/plant.json`, served at `/api/plant` and in `/api/meta.plant` (`server/plant.py`) | SIMULATED layout: the UI says "simulated layout"; unsensored equipment says "not monitored" on hover and never has a status ring |
| ring colour and fill, shake, ripples, sensor LEDs, "no reading" | `/api/state` and the 2 Hz frame stream, as before | real readings |
| turning speed | `meta.nominal_rpm` × a fixed visual factor; spins down on `operating.running === false` | ASSUMED nameplate speed |
| shake | eased frame `risk`: almost none below 0.85× alarm, clear past 1.0×; none under reduced motion | real score |
| heat glow on a part | `fault_name` / `known_fault` → zone (`layout.faultZone`: bearing → motor end, loose belt → belt, imbalance → rotor, clog → inlet) | from the diagnosis |
| X-ray callout | `/api/diagnosis/{mid}` (fault name, who named it, the part) | from faults.yaml and the classifier |
| repair-loop tracker | alert log, owner's reply, `machine.maintenance`, `/api/repair-loop/cases/{id}` | mechanic DEMO, dealer MOCK, verification DEMO replayed readings, khata labelled |
| "this machine ₹X · with what it stops ₹Y" | `server/costs.py: cascade()` over `data/sim/costs.json`, per machine in `whatif` and as `rupees_at_risk_with_stops` in `/api/state` | estimate · simulated layout · assumptions in costs.json (tested in `tests/test_costs.py`) |
| workers, the forklift, goods on conveyors, lamps | none | scenery; nothing moves under reduced motion; workers walk to an alarm only in Demo mode |
| power cuts | `power_cuts` in cluster.json on the factory clock | ASSUMPTION: the shed dims, machines and conveyors spin down |

The cascade only follows material links (a machine that runs out of work); `same_model` stays in Contagion.
Graph traversal is shared by `server/plant.py` and `web/src/scene/plant.ts` (tested in `web/tests/twin.test.ts`).

Scene files: `Building.tsx` (frame, trusses, corrugated roof whose skylit slopes fade when the camera looks
down, shutter, bilingual name board, office, walkways, hazard lines, lamps and floor pools), `Utilities.tsx`,
`Links.tsx` (one merged tube geometry, a dash shader that flows only while the source runs, a cascade ripple
per link), `Life.tsx`, `Conveyors.tsx`, `Machines.tsx` + `MachineFx.tsx` (fault glow, water in the pipes),
`XRay.tsx` + `XRayHud.tsx` (fresnel casing, shaft, bearings, rotor; callout; live strip and repair loop).
UI: `ui/PlantBlock.tsx`, `ui/LiveStrip.tsx`, `ui/RepairLoop.tsx` + `ui/loop.ts`, `ui/Tour.tsx` + `ui/tourSteps.ts`.

Controls: *Connections* (or C) draws the links through walls and dims those not touching the selected
machine; *What if it stops?* in the panel (or selecting a watch / alert machine) ripples amber along what
would stop, with a "would stop" tag per machine. *Inside* in the panel (or double click) opens the X-ray;
Esc or *Back to floor* comes out. *How it works* in the help drawer (or W) is an eight-step walkthrough that
never sends a message, never starts Demo mode by itself (starting it clears the live floor; the card offers
a button only with the dry-run provider), and on Skip restores the view, Connections, cascade and drawer.

Performance: instanced meshes and one material per kind; per-frame work in `useFrame`, no per-frame React
state; Bloom only above luminance 1 (status lights, the alarm glow, lamps); `PerformanceMonitor` drops
bloom, AO and the workers first, then the pixel ratio. The 3D chunk stays lazy; phones (< 768 px) never load
it. Screenshots: `make twin-shots` (against a `DHADKAN_DRY_RUN=1` server) into `docs/twin/`.

## Command centre and agents (2026-11-16)

```mermaid
flowchart LR
  SIM["simulated cluster<br/>server/sim.py<br/>(recorded clips, 12 machines)"] -->|"on_step: audio per machine"| OBS
  subgraph Brain["server/brain.py: runs on the factory node, offline"]
    OBS["Observation<br/>summary + quality + own normal"] --> MEM["Memory<br/>baselines, history"]
    OBS --> INT["Intelligence<br/>health, evidence"] --> PRE["Prediction<br/>time to threshold"]
    PRE --> ORC["Orchestrator<br/>case per anomaly"]
    ORC --> PLN["Planning<br/>window, downtime, priority"]
    ORC --> TEC["Technician & Procurement<br/>people, stock, cited costs"]
    ORC --> EXE["Execution<br/>ask, book once, queue offline"]
    ORC --> VER["Verification<br/>vs baseline v1"]
  end
  EXE -->|"approval needed"| OWN["owner (role: owner)<br/>/api/cc/decide"]
  EXE -->|"link up"| CLD["cloud replica<br/>audit + WhatsApp replies"]
  Brain --> API["/api/cc/* + WebSocket version"] --> UI["web/src/cc/: command centre<br/>+ 3D twin (web/src/scene/)"]
```

- **Agents are code with responsibilities, not messages.** `server/agents.py` names them, maps every
  orchestrator step to the agent that owns it (`STEP_AGENT`), and records each run (task, status, observation,
  tools, one-line reasoning from the step's own result, result, retries) in `agent_runs` beside the cases, and
  in the hash-chained audit log. Observation, intelligence and prediction record one run per reading cycle.
- **Persistence:** `data/brain_edge.db` (readings and baselines), `data/brain_maint.db` (cases, steps,
  idempotent actions, approvals, repairs, agent runs, op log, audit), `data/brain_cloud.db` (replica). A
  restart resumes open cases where they stopped (`tests/test_command_centre.py`). On first start against an
  existing cluster the memory agent learns each machine's normal from its recorded history.
- **Safety:** no tool stops a machine; bookings and purchases need an approved approval for the same case,
  checked when created and when sent; `/api/cc/decide` needs the owner role (`server/auth.py`; demo mode when
  no tokens are configured, and the UI says "demo login").
- **Offline:** everything above runs locally; only the cloud replica and outward messages need the link
  (the top-bar switch simulates a cut). Messages queue and go out once.
- **Local vs cloud:** local: readings, baselines, health, agents, cases, approvals. Cloud: the audit copy and
  the owner's WhatsApp replies. No step needs an LLM.
- **UI:** `web/src/cc/` (data contract `data.ts`, panels, pages, machine detail); the 3D twin is
  `web/src/scene/` with machine states mapped from the agents' health (`withHealth`). The earlier cluster screen
  is `?view=cluster`.

## Data and state

- **Committed:** trained `.tflite` models and per-machine thresholds (`edge/models/`), the IMS demo pack, every evaluation
  record cited anywhere (`docs/runs/`), the knowledge base, presets and simulation configs (all assumptions labelled).
- **Downloaded, git-ignored:** datasets (`data/raw/`, `make data` or `make demo-data`).
- **Local state, git-ignored:** SQLite `data/node.db` (readings, messages, alerts, repair records), registry, outbox,
  `data/alerts/` (alert media), `data/factories/` (onboarded profiles and baseline clips), `data/labels/` (verified
  repairs), `data/llm/` (LLM call log), `runs/field/` (field scores), `keys/` (signing key), `.env` (API keys).
- **Never stored or shared:** raw audio outside the factory's own computer. The registry holds 64-number fingerprints,
  and the passport holds numbers only.

## Guardrails (enforced in code, tested)

1. No tool, endpoint or reply can stop or control a machine.
2. No outward action without the owner's logged approval: the mechanic's job is refused without `messages.approved = 1`.
3. Only reply `1` (or button 1) books; everything else is logged.
4. Prices, parts and warranty come from `faults.yaml` with sources, marked "typical, confirm with dealer". Granite never
   writes a number on the card.
5. Keys only in `.env`; the recorder and rehearsals can force a dry run (`DHADKAN_DRY_RUN=1`).

## Digital Twin main screen and the owner's agent (added)

- `web/src/iso/`: the isometric main screen (React Three Fiber, orthographic camera) and its HUD panels.
  `server/twin.py` (`/api/twin`) computes what the panels show from the live readings: status counts,
  anomaly score per shift, risk ranking, focus trend, ₹ at risk, health share and the agent checklist.
- `server/owner_agent.py`: the owner's conversational agent (observe → diagnose → plan → ask owner → act →
  verify) rules pass, language detection and ₹ / IST formatting. Since 2026-11-19 its chat and alarms are
  events into the planner below; `run_llm` remains for callers without the planner.

## The event-driven planner (server/planner/, 2026-11-19)

Before this pass there were two agent systems that did not talk to each other: the maintenance agent
(`server/maint/agent.py`) ran a fixed step list, and the owner's agent (`server/owner_agent.py`) had one LLM
loop whose tools took only a machine id, whose prompt dictated the tool order, with no memory, and whose
alarm handling faked a chat message. Now there is one planner, and the fixed plan is its safety net.

```mermaid
flowchart LR
  subgraph Sources["what happens"]
    BR["brain.on_tick<br/>alarm, health_change, daily_tick"]
    WA["WhatsApp webhooks<br/>owner_reply, owner_voice_note,<br/>mechanic_reply"]
    UI["owner chat, owner screen,<br/>command centre decide"]
    MA["maint/agent<br/>repair_done, verify_result,<br/>mechanic_no_show, part_out_of_stock,<br/>network_restored"]
  end
  Sources --> EV["planner/events.py<br/>typed events, stored once<br/>(idempotency key, maint store)"]
  EV --> CODE["code first:<br/>numbered reply -> decision,<br/>measurement re-score,<br/>re-plan technician, warranty"]
  CODE --> PL{"Ollama answering,<br/>under budget?"}
  PL -->|yes| LLM["planner/agent.py + llm.py<br/>context: case, memory, preferences,<br/>order book, open cases<br/>Haiku / Sonnet / Fable by event<br/>turns, tokens, ₹ per case bounded"]
  PL -->|no| RULES["fixed plan<br/>maint/agent PLAN_FIX<br/>(handoff)"]
  LLM -->|"tool calls"| TB["planner/tools.py<br/>schema, factory scope,<br/>grounding of outgoing text"]
  TB --> GATE["MaintenanceAgent.act<br/>approval gate (created + sent),<br/>autonomy policy, idempotency,<br/>offline queue"]
  RULES --> GATE
  GATE --> OUT["notify / book_job / order_part<br/>(no stop: a stop is a question)"]
  LLM -->|"final reply"| GR["planner/grounding.py<br/>₹, numbers, part numbers<br/>must be in tool results"]
  GR -->|"rejected"| RULES
  GATE --> AU["hash-chained audit<br/>+ decisions table<br/>(event, reasoning, tools, tokens, ₹)"]
  LLM --> AU
  AU --> TR["trace: command centre AI Agents,<br/>twin agent dock"]
```

| module | does |
|---|---|
| `server/planner/events.py` | 11 typed events; stored in the maintenance store (`events`) under an idempotency key, so a retried webhook or a restart is handled once; `drain()` resumes events left running by a crash |
| `server/planner/agent.py` | per event: code-side effects first (an owner's numbered reply on a reply channel becomes a decision on the approval that option names; a recording or hand check re-scores the case; preferences are noted; a no-show or decline re-plans), then Granite with the full context (knowledge chunks, partner offers), then the grounding check and the Guardian; every turn is a row in `decisions` |
| `server/planner/llm.py` | model routing from `.env` (`DHADKAN_MODEL_ROUTINE/PLAN/DIAGNOSE`), the client from `server/provider.py` (Granite on Ollama), ₹ cost from usage (₹0 for a local model unless priced), the bounded loop |
| `server/planner/tools.py` | the decision tools (find_mechanics, propose_slots, check_parts, compare_options, triage, request_measurement, recall / remember, ask_owner, tell_owner, book_job, order_part); data sources labelled on every result |
| `server/planner/grounding.py` | numbers (Indian-script digits read as digits, 1,56,960 = 156960, percent and lakh forms), ₹ amounts and part numbers in a reply must appear in that run's tool results or the code-built context |
| `server/planner/evaluate.py` | 36 scenarios against a scripted mock policy (default, no network) or Granite (`--live`); `docs/runs/planner_<UTC>.json`, RESULTS.md 8 |

What stays deterministic, on purpose: verification against baseline v1, the approval gate and its send-time
re-check, the idempotent action queue, the audit chain, the warranty claim, and the fixed plan that takes a
case over when the planner cannot (no key, offline, over the ₹ cap, a model refusal, an LLM error). A case
handed to the fixed plan stays there. Without a key nothing changes from before this pass: cases get the
fixed plan and the owner's chat gets the rules reply, and each event is still logged as a decision.

Guardrails added (tests in `tests/test_guardrails.py`, `tests/test_planner_core.py`, `tests/test_planner_replan.py`):
the planner has no tool that controls a machine and its code never touches machine state; only the owner's own
numbered reply decides an approval (no tool can); `book_job` is refused unless the owner approved *that*
technician on *that* day (or the autonomy policy allows it), on top of the gate; a chat message is never read
as a numbered answer; outgoing text and the final reply are grounded; the owner's autonomy policy is read from
the factory profile in the gate, never from a prompt, and never approves a purchase or a stop.

## Granite, knowledge base, Guardian, A2A

The LLM layer, RAG, the Guardian and agent interop are described in [GRANITE.md](GRANITE.md).

## Add-on modules (server/modules)

A module plugs in through `base.Module` (tables `mod_<name>_*`, planner tools, events, owner words, outward actions,
routes, screens) and is checked by `registry.Registry` before anything of it is installed: no name may collide, no tool
or action may be named like a machine control, and every outward action needs its own approval kind. A module that
fails is reported at `/api/modules` and skipped.

| file | does |
|---|---|
| `registry.py` | loads, checks and wires modules; `DHADKAN_MODULES_OFF=a,b` switches some off |
| `gate.py` | asks the owner through the maintenance agent's approvals, bound to the exact payload (hash), checked when created and when sent. `order_part` is bound the same way |
| `replies.py`, `codes.py` | which question a reply answers. Module questions carry a code ("1 K7Q2"); a bare number reaches one only when nothing else waits for that phone; every other parser ignores a coded reply |
| `consent.py` | permissions per factory, purpose, recipient and field: denied by default, they end by themselves, "permissions" and "revoke <code>", every use in the audit (ids and hashes only) |
| `say.py`, `text/*.yaml` | owner text in every owner language, and the check every module message passes: dates, rupee amounts, amounts in words, options, numbers, part numbers |
| `papers.py` | warranty and insurance papers, wrapped |

The planner is not changed by a module's own events; listeners run after it and cannot fail an event. An action kind
nobody can send is refused instead of being marked done.
