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
    SIM --> FC["time to maintenance threshold (range)<br/>forecast.py (IMS-calibrated)"]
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
| `server/ingest.py`, `hardware/`, `tools/sim_device.py` | device readings labelled live / upload / simulated, idempotent per device sequence number, HMAC-signed (`server/devicekeys.py`) |

Guardrails added in this pass (tested): `book_job` and `order_part` refuse without an approved
approval of the right kind for the same case, checked when created and again when sent; questions
expire when a case closes; a stop is only ever a question to the owner, whose answer is logged.

## The 3D digital twin (web/src/scene/, 2026-11-16)

Every 3D machine is keyed by the backend's machine id (`/api/state` → `machines[].id`) and drawn from
these fields only:

| visual | backend field | rule |
|---|---|---|
| ring colour | `status`, `operating` | green normal, amber watch, orange alert (alarm or registry match), dashed grey stopped / no signal / no reading, sand learning (`theme.twinState`) |
| ring fill | `risk3` | share of its own alarm level, on watch and alert |
| pulleys, fans, impellers, belts, mill feeder | `operating.running` | turn at the type's assumed nameplate rpm; a confirmed stop (`running: false`) spins them down over ~2 s; a lost sensor (`running: null`) keeps the last known state and the label says "no signal · last HH:MM" |
| shake | live frame `risk` | only while running; no live frame for a stopped or silent machine |
| dial on each control station | live frame `risk` | the needle follows the live score; the red part starts at the alarm level |
| sensor LED | `operating.sensor`, `latest.tick` | steady green; dim when nothing new (stopped); dark when lost |
| gateway LED (per bay) | `link.up` | green; steady amber while the link is down and readings wait in the outbox |
| conveyor | `operating.running` of the bay's machines | runs while any machine in the bay runs |
| labels | `name`, `twinWords` | risk as "0.89× alarm", never a health %; "simulated" when a demo control set the state |

Stopped vs lost sensor: both produce no new reading (`server/sim.py` skips them), and the live 2 Hz frame
stream drops them (`Live._analyse`), so no old reading is ever streamed as live. `POST
/api/machine/{id}/operating` is the SIMULATED control behind the panel's *Simulate* buttons; every state it
sets is flagged `simulated` until restored. There is no temperature sensor in Dhadkan, so none is shown.

Camera: left drag rotates, right drag pans, the wheel zooms (OrbitControls with damping); click flies to a
machine, double click flies closer, *Whole factory view* (or Esc) returns. A slow sway runs only after 8 s
without input, and the factory never spins. Nothing on the floor blinks, by the owner's request.

Motion (`scene/rig.ts`): every piece is an instance that is placed once and carries what it does (slides, turns,
swings, opens with the airflow, follows the score). Each frame the page sends a few numbers per machine and the
vertex shader moves every piece, so more detail costs the page nothing extra. To add a moving part, give it a
`mo` in `scene/layout.ts`; the close-up (`machine/MachineModel.tsx`) uses the same parts and `pose()`. Rates are
in hundredths, so every angle lands on a whole turn when it wraps. Rules that keep the picture still: the canvas
is never resized or re-scaled live, no shader is built at the moment of an alert (`Warm` in `scene/Keep.tsx`),
no detail thinner than a pixel, and a canvas the browser takes away is built again (`Guard`, same file).
Measured in a headless
browser at 1512x860, three runs of each build in turns: 2.0 to 2.7 ms of page work per frame (2.6 to 3.5 ms before
the rig), 5 KB sent to the graphics card per frame (52 KB before), 260 draw calls, 0.96 M triangles over all passes.

Speed on a real graphics card (Apple M4, 1512x982 at 2x, headless Chrome, 22 Dec 2026): the whole factory view ran at
53 frames a second and now holds 60, no frame over 17 ms. Three things did it: the contact shadows no longer redraw
the see-through pieces (`plainShadows`), the effects' output buffer is not edge-smoothed a second time (`plainOutput`),
and nothing over the 3D uses a CSS blur. On 120 Hz and faster screens `Pace` draws every second beat, because an
uneven 95 frames a second looks worse than an even 60. `?debug` shows the frame rate on a real screen.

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

- The home page is the factory screen; its 3D view is `web/src/scene/` (the isometric HUD screen that was
  in `web/src/iso/` is gone; `iso/` keeps only the shared nav and palette). `scene/Plant.tsx` draws the
  simulated plant from `/api/plant` (`server/plant.py`, `data/sim/plant.json`): utilities, links and the
  cascade estimate; `scene/Inside.tsx` and `scene/Tour.tsx` are Look inside and How it works.
  `server/twin.py` (`/api/twin`, kept for API clients; no screen reads it now) computes what the panels show from the live readings: status counts,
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
  PL -->|yes| LLM["planner/agent.py + llm.py<br/>context: case, memory, preferences,<br/>order book, open cases<br/>Granite model by event<br/>turns, tokens, ₹ per case bounded"]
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
| `server/planner/events.py` | 13 typed events; stored in the maintenance store (`events`) under an idempotency key, so a retried webhook or a restart is handled once; `drain()` resumes events left running by a crash |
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

### One brain (Phase 1, December 2026)

Every alarm, owner reply, voice note and mechanic reply is a planner event, with one trace
(`/api/agent/trace`, the command centre's Trace panel) that names the engine of every step:

| path | how it reaches the planner | engine in the trace |
|---|---|---|
| Demo-mode alarm, replay digest | `owner_agent.on_alarm(..., alert=True)`: one `alarm` event; the planner's `alert_owner` executor (`Brain._alert_owner`, the fixed-plan alert writer `Live.run_agent("rules")`) tells the owner at once, outside the planner lock, then the planner's own turn on the same event | `code`, then `Granite · <model>` or `rules (fixed plan)` |
| stage WhatsApp messages (`factory/flow.py`) | sent by the stage flow, then recorded with `Planner.note` as a handled `alarm` / `health_change` decision | `template`, or `claude (cloud, opt-in)` / `lyzr (cloud, opt-in)` when that writer is configured |
| owner / mechanic replies and voice notes the stage flow answers | recorded with `Planner.note` (handled, so the planner never applies them twice) | `code` |
| the screen's approval button (`/api/reply`) | `Live.reply` records an `owner_reply` decision (`record_approval`) | `code` |
| WhatsApp webhooks | `owner_reply` / `owner_voice_note` / `mechanic_reply` events, as before | `code`, then Granite or rules |

`Planner.note` stores the event under its idempotency key and marks it handled, so a retried webhook is one
decision.

**One case per alarm (A1).**
- The first alarm opens the machine's case (`MaintenanceAgent.open_for_alarm`, plan `recall → await_owner_answer`,
  driver `alert`) before anything is recorded or sent. Every later decision for that machine carries the case id:
  stage messages, the owner's alert, replies, chat about the machine, the repair, the verification.
- The owner's "1" adopts that same case (`adopt` marks `await_owner_answer` done and adds the repair plan), so
  one case runs from the first alarm to "verified fixed".
- Without Ollama, a WhatsApp message's follow-on events (`repair_done`, `verify_result`) are decided right after
  the message (`Brain.settle`), not at the next tick; Demo mode holds its clock during a repair. With Ollama, the
  planner's worker picks them up.
- The screen's "run the agent" button (`POST /api/agent`) is one planner event (`daily_tick`, source `screen`):
  the alert writer as executor (`code`), then the planner's turn (Granite when the Granite button is pressed and
  Ollama answers, the rules otherwise). `Live.run_agent` has no LLM path any more.

### Curveballs: re-planning live (A2)

`POST /api/demo/curveball/{kind}` (owner; Demo mode's machine; `server/curveballs.py`) sends a SIMULATED surprise
through the same path a real one takes. The planner applies it in code first and writes a `code` step that says why
(`Planner._explain`), then takes its own turn (Granite or the rules):

| kind | input | re-plan, and the trace line |
|---|---|---|
| `machine_stopped` | `health_change` with `operating_state: off`; the replay's readings pause | `hold_alarm`: "held: machine is off (RMS below its off level), not a fault; no fault alarm, no WhatsApp" |
| `sensor_muted` | `health_change` with `sensor: lost` (6 missed readings); readings pause | `ask_check_sensor`: "sensor lost ... (not the machine stopping)"; one WhatsApp asks the owner to check the phone or sensor |
| `mechanic_no` | the demo mechanic's "2" through the WhatsApp path, also after a "1" | `replan_technician`: "<id> declined the visit -> finding another mechanic", then `choose_mechanic` (below) |
| `part_out_of_stock` | `part_out_of_stock` with the part and the MOCK dealer the owner was asked about | `replan_part`: "<dealer> has run out of <part>: the MOCK order is cancelled (or the question is taken back) -> looking for it elsewhere", then `choose_part` (below) |
| `owner_wait` | the owner's "2" through the alert reply path | `schedule_recheck`: the case waits (`await_recheck`, 12 h on the factory clock, 2 h when urgent, sooner if it gets worse), then the alert writer asks again and the owner's "1" books as usual |
| `resume` | `health_change` with readings from a running machine | `release_hold` |

The owner's and the mechanic's replies are posed only on the dry-run provider or a demo `+0` number (the rule of
`/api/wa/simulate`). "Machine stopped" observes a stopped machine; `tests/test_guardrails.py` scans `curveballs.py`
for any machine-state write.

**Choosing again inside an approved repair** (`server/modules/replan.py`, the planner's `loop` hook). After a no, a
no-show or an empty shelf, code lists what is still possible and why the rest is not (declined, wrong skill, has run
out, would arrive after the visit). Then:

- two or more options and Granite is on: one short question (`llm.pick`: no tools, JSON schema, 120 tokens) beside
  the planner's worker, and the worker's next model call waits for it. Granite returns an option and one or two
  reasons from a fixed list. Code keeps only the reasons that are true and set the option apart. An answer that is
  late (`DHADKAN_REPLAN_WAIT_S`, 20), not on the list or without a true reason is not used, and the card says so;
- otherwise the fixed rules: the earliest, then who fixed this machine before, then the nearest;
- one option left: nobody chooses, and nobody is said to have chosen.

The booking yes covers another mechanic at no more cost. A part is approved for one part from one dealer, so another
dealer is a new question with its own approval, and an order at the first dealer is marked cancelled. Every re-plan
is a row in `mod_repair_replans`; `GET /api/repair-loop/plan?machine=` words it for the Demo mode drawer and the
machine's Repair tab (no phone numbers, no reply codes). Events of an approved repair that code already carried out
(the owner's yes, the mechanic's "coming") no longer cost a model turn.

### Decisions the planner owns: machine state and a fresh recording (A3)

- **`machine_state(machine_id)`** (read, code): off / idle / loaded from the loudness of the last readings against
  the machine's learned normal (`edge/baseline.operating_state`; idle = 6–20 dB quieter, off = more than 20 dB,
  assumptions in `ASSUMPTIONS`). Off readings were already never scored; idle readings are still scored against a
  normal learned loaded, so an alarm on them is weaker evidence. It is on every health assessment
  (`health["operating_state"]`) and among the reads code runs first on an alarm (`observe_first`).
- **`request_rerecord(case_id, reason, when)`** (write): when Granite is unsure (low confidence, or the machine was
  idle), it asks the owner for a fresh recording, `now` or `when_loaded`, in their language. Until that recording
  is scored or `RERECORD_H` (4 h, assumption) pass, `ask_owner` refuses any `approve_booking` option on that case
  (code, not the model). The owner's own "1" to the first alert still books: the owner decides.
- **Rules fallback:** without Granite, an alarm whose readings say idle asks once for a loaded recording through
  the same tool (`Planner._rules_rerecord`); low confidence alone stays the fixed plan's measurement step.
- Tests: `tests/test_rerecord.py`; scenarios `alarm_on_idle_machine`, `rerecord_holds_the_visit_question` (a model
  that asks about a visit anyway is refused), `rerecord_expires`.

### Signed device readings

`/api/ingest/register` and `/api/ingest/reading` refuse a post without a valid HMAC-SHA256 signature (401,
nothing stored): `server/devicekeys.py`, keys in `DHADKAN_DEVICE_KEYS` (`make device-key NAME=...`). The
browser recorder gets a 12 h session key bound to one machine from `/api/ingest/live/start`; with owner
tokens configured only the owner can start the recorder. Tests: `tests/test_ingest_auth.py`.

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

### Learning from outcomes (A4, small version)

Every verified repair (re-recorded and compared with baseline v1: fixed / partly / failed) becomes a **label** in
the maintenance store (`labels`: machine, type, fault named, part, outcome, source, the sound change before the
repair). `server/learn.vote` re-ranks the next diagnosis on the same machine type: fixed +1, partly +0.5, failed −1,
this machine ×1, same type ×0.6, scaled by how closely the sound changes match (assumptions). The planner's
`diagnose_fault` result carries it ("learned: matches 2 past repairs: bearing_wear fixed"), so it is in the trace.
It never sets rupees, part numbers or approvals.

**Source:** `verified` only when the readings after the repair came from a real recorder (`live`); Demo mode and the
simulated cluster leave `demo` labels, counted apart and never presented as field evidence. The machine panel shows
a small neutral tag, "learned from N repairs · M demo", only once there is one (`GET /api/machine/{id}/learned`).
Tests: `tests/test_learn.py`; scenario `learned_from_a_verified_repair`.
