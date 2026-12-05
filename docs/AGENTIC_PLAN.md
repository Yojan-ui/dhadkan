# Agentic finale plan (PS 4.3): Phase 0

Written 2026-12-05 against `main` at `e013565`; the "Agentic 10/10" priority added 2026-12-06. Deadlines:
prototype round 13 Dec 2026, 11:59 PM IST; Grand Finale 27 Dec 2026. One branch and one pull request per phase.
Before every commit, `make lint` (zero warnings) and `make test` must pass, and `dev.ps1` changes along with the
`Makefile`. Phase 1 is built (PR #29, in review); nothing after it is built yet.

## Agentic 10/10: the priority before 13 Dec

These six phases come first and land before 13 Dec, in this order, after Phase 1. They reuse the Phase 2–4
designs below where they overlap (named in each). Every guardrail stays as it is:
- no tool or code path can stop, start or control a machine;
- outward or paid actions go through `server/modules/gate.py` / `server/maint/agent.py` with an owner approval
  bound to the payload, re-checked at send time;
- ₹ amounts and part numbers come only from `server/faults.yaml` and tool outputs, and `grounding.py` covers
  every new message type;
- DEMO / MOCK / SIMULATED stays labelled on screen and in the API;
- the planner stays on local Granite with the rules as fallback, and no cloud LLM SDK is added;
- no number is invented: result files are left blank until you run them.

| # | phase (branch) | what lands | builds on | target |
|---|---|---|---|---|
| A1 | one brain, one case (`agentic/a1-one-case`) | Phase 1 routed alarms and replies; A1 finishes the rest | Phase 1 | 7–8 Dec |
| A2 | curveballs (`agentic/a2-curveballs`) | four demo buttons; the agent re-plans live and the trace says why | A1 | 8–9 Dec |
| A3 | own decisions (`agentic/a3-decisions`) | five planner tools with rules fallbacks and tests | Phase 2 table | 9–11 Dec |
| A4 | learn from outcomes (`agentic/a4-learn`) | verify → outcome label → next diagnosis; "learned from N repairs" | Phase 2 "close the loop" | 11 Dec |
| A5 | real-system tools (`agentic/a5-integrations`) | Modbus / OPC UA read (simulated device in the demo), MQTT alarm publish (owner-gated) | Phase 3 rows 1–2 | 12 Dec |
| A6 | proof (`agentic/a6-proof`) | `make eval-agent LIVE=1` → `docs/AGENT_EVAL.md`; fan-trial recorder → `docs/FAN_TRIAL.md`; blanks until you run them | Phase 4.2–4.3 | 12–13 Dec |

### A1. One brain, one case

What's left after Phase 1:
- Alarms that arrive before a case opens currently sit under "no case open yet" in the trace.
- The repair loop (`repair_done`, `verify_result`) and the legacy `/api/agent/run` still decide partly outside
  the planner.

1. **One case per alarm.** The `alarm` event opens (or joins) the machine's case *before* any step is recorded.
   Every later step for that machine carries the case id until the case closes:
   - `alert_owner`, stage messages, owner and mechanic replies, voice notes;
   - repair and verify.

   Files: `server/planner/agent.py` (`act_now`, `note`), `server/maint/agent.py`, `server/factory/flow.py`.
2. **The repair loop goes through the planner.** `repair_done` and `verify_result` are planner events. Granite
   decides the next step (close, second opinion, warranty claim via `server/coverage.py`) and the rules plan
   is the fallback. The verification itself (re-record vs baseline v1) stays deterministic code.
3. **Owner chat:** it already goes through the planner as `owner_reply` (channel "chat"). Each answer will now
   be attached to the machine's open case when the question names a machine.
4. **`/api/agent/run`** becomes a planner event (`daily_tick` with `reason: "manual run"`); its old LLM path is
   removed. `run_llm` stays only for the no-brain test path.
5. **UI:** the machine panel and the command centre show **one trace per case**:
   - event → reasoning → tools → approval → outcome, with each step's engine (Granite · model / rules /
     code / template);
   - a case header with state, driver (planner or fixed plan), tokens and ₹ of LLM cost.

   Files: `web/src/cc/trace.tsx`, `web/src/machine/MachineTwin.tsx`.

**Tests** (`tests/test_one_case.py`):
- one Demo-mode alarm → exactly one case, and every step of the run carries it;
- a repair → `verify_result` decided by the planner (rules with Ollama off);
- `/api/agent/run` leaves a decision;
- a retried webhook is still one decision.

**Demo moment:** click Loom 4 → one case, with every step from the first alarm to "verified fixed" and who
decided each.

### A2. Curveballs: the agent re-plans live

Four buttons in the Demo mode bar, each labelled SIMULATED:

| button | what it injects (a planner event, never a machine command) | expected re-plan, and the trace line |
|---|---|---|
| machine stopped | readings with off-level RMS → operating state `off` (minimal version here; A3 adds the full gate) | alarm held, no WhatsApp; "held: machine is off (RMS below its off level), not a fault" |
| sensor muted | readings stop for N intervals (heartbeat missed) | "sensor lost, not machine stopped"; the owner is asked to check the phone or sensor; no fault alarm |
| mechanic says no | a `mechanic_reply` decline on the booked job | next mechanic by rating and distance → new booking question to the owner; "<mechanic> declined → asking about <next> (rating, km)" (demo technicians, MOCK) |
| owner says wait | an `owner_reply` "2" (later) | snooze with a re-check time from risk; a re-ask if the score worsens; "owner chose later → re-check at 18:00 or sooner if risk ≥ x" |

- **API:** `POST /api/demo/curveball/{kind}`. It's refused unless Demo mode is running and `auth.owner_or_demo`
  allows it, and it emits through the same `EventBus` as real inputs.
- **Files:** `server/app.py`, `server/planner/agent.py`, `server/health.py` (heartbeat), `web/src/...` (demo bar).
- **Tests** (`tests/test_curveballs.py`): each button → the expected decision, no alert (stopped / muted),
  rebooking that still waits for the owner's "1", and a source check that the endpoint never writes machine
  state.
- **Guardrail:** "machine stopped" is an *observation* of a stopped machine. Nothing in the code stops one
  (`tests/test_guardrails.py` gets the new endpoint in its scan).

### A3. Decisions the agent owns (planner tools, rules fallback, tests, trace line)

Each tool's output carries `source` and `label`.

| tool | input → output | rules fallback | tests |
|---|---|---|---|
| `request_rerecord` | `{case_id, seconds: 30, reason, expires_min ≤ 240}` → `{question_id, holds_alarm: true, expires_at}`, used when confidence is low (detectors disagree or the quality flags are set) | ask once, hold, alarm on timeout | `tests/test_rerecord.py`: hold, answer → re-score, timeout → alarm |
| `raise_sampling` | `{machine, interval_s ∈ [30, default], until_calm_n ≤ 20, reason}` → `{interval_s, previous_s}`, used on watch | halve the interval (bounded); restore after N calm readings | `tests/test_sampling.py`: bounds, restore, the recorder and sim honour `next_interval_s`; guardrail: it writes only the sensor interval |
| `operating_state` gate | code on every reading: off / idle / loaded (RMS, plus Modbus speed or current from A5 when present); a baseline per state; off is never scored | same code | `tests/test_opstate.py`: off not scored, per-state baseline, a speed change held |
| `neighbour_check` | `{machine}` → `{worst, influenced: [{id, by, link: "shaft"}]}` from `neighbours:` in the factory YAML | same code | `tests/test_neighbours.py`; NASA IMS test 2: b2–b4 "influenced by b1" (record `neighbour_<UTC>.json`) |
| `plan_mechanic_week` | `{technician_id, days: 1..6}` → `{days: [{date, stops: [{case_id, machine, factory, why}]}], route_km}` across sheds | urgency × ₹ at risk; `server/route.py` per day | `tests/test_week_plan.py`: across 3 factories, a swap on WhatsApp, bookings still gated |

### A4. Learn from outcomes

1. **After `repair_done`:** verify (re-record vs baseline v1) → `fixed` / `not_fixed` / `inconclusive`. The
   outcome is stored as a **label** in a new `labels` table in `server/maint/store.py`, with these fields:
   - machine, type, fault named, part replaced, features before and after;
   - outcome, source (`verified` / `owner_said` / `demo`), and when.
2. **Next diagnosis uses the labels.** `server/diagnosis.py` and `edge/faulttype.py` get a labelled-neighbour
   vote:
   - nearest past repairs by features, on the same machine type first;
   - it adjusts the fault ranking and confidence, and never ₹ or part numbers;
   - the trace says "matches 2 past verified repairs (bearing 6205, fixed)".

   **Demo labels are labelled `demo` and never counted as field evidence.**
3. **UI:** a "learned from N repairs" chip on the machine panel and the owner screen, where N counts verified
   labels. Demo labels are shown separately as "N demo".
4. **Tests** (`tests/test_learn.py`): a verified repair adds a label, the next similar case ranks that fault
   higher, a `not_fixed` label lowers it, demo labels are never counted as verified, and ₹ is unchanged.

### A5. Real-system tools: read-only or owner-gated

| tool | real provider | demo | gate |
|---|---|---|---|
| `read_machine_signals` (read only) | Modbus TCP via `pymodbus` (read input / holding registers only); OPC UA via `asyncua` (read only); register map per machine in the factory YAML | `tools/modbus_sim.py`, a local SIMULATED device whose speed and current follow the demo (and the "machine stopped" curveball) | none; a guardrail test greps the providers for `write_` / `set_value` |
| `publish_alarm` | MQTT via `paho-mqtt`, topic `dhadkan/<factory>/<machine>/alarm`, publish only, no subscriptions that act | in-process broker stub plus a log panel (SIMULATED) | **owner-gated:** approval kind `publish_alarm` bound to the payload, or the owner's standing "publish alarms to MQTT" setting in the factory profile (set on screen, logged in the audit chain, read by the gate) |

- **Dependencies:** `pymodbus`, `asyncua` and `paho-mqtt` are optional imports. The server and tests run
  without them.
- **Tests** (`tests/test_integrations.py`): the simulated read, a provider that's down → the planner notes it
  and carries on, Modbus speed feeding the operating state, and MQTT refused without approval or the setting,
  plus a payload change at send time refused.

### A6. Proof

1. **`make eval-agent LIVE=1`** (and `.\dev.ps1 eval-agent -Live`):
   - it runs the planner scenarios, plus new ones for A1–A5 (each curveball, each tool, each provider down,
     a gate refusal on each outward tool), on local Granite;
   - writes the run record `docs/runs/planner_live_<UTC>.json`;
   - renders **`docs/AGENT_EVAL.md`** from the record: per scenario, pass or fail, tools chosen, re-plans,
     grounding rejections, gate violations (must be 0), latency and tokens.

   Without a record the file shows the table with blanks and "not run yet: run `make eval-agent LIVE=1`".
2. **Fan-trial recorder** (`scripts/live_trial.py --record`, `make fan-trial`):
   - guides 20 normal plus 20 fault readings on a real fan (coin taped on), in two phone positions;
   - computes recall and false alarms with Wilson intervals;
   - writes `docs/runs/fan_trial_<UTC>.json` and renders **`docs/FAN_TRIAL.md`**, which stays blank until you
     run it.
3. **Tests:** both renderers on fixture records, blanks when there's no record, and a test that the
   committed AGENT_EVAL.md / FAN_TRIAL.md contain only numbers present in a record under `docs/runs/`.
4. **`docs/DEMO_SCRIPT.md`** (Phase 4.4): the 3-minute finale script, now with the curveballs.

**You run:** `make eval-agent LIVE=1` (Granite on CPU: expect tens of minutes) and the fan trial (~30 min,
needs your hands). I commit only what the records say.

### After 13 Dec (unchanged designs below)

Phase 1b (real data; the downloads can run in parallel from now, and I ask before anything over 20 GB),
Phase 1c (India data and recordings), the rest of Phase 2 (`set_sampling` is A3's `raise_sampling`), the
Phase 3 work order, export and partner API, Phase 4.1's remaining scenarios, and Phase 5.


## What the code does today (read before planning)

- **There is mostly one brain already, with gaps.** `server/brain.py` emits `alarm`, `health_change` and
  `daily_tick` into `server/planner/events.py` (13 event types). `server/owner_alerts.py._to_planner` sends
  `owner_reply`, `owner_voice_note`, `owner_photo` and `mechanic_reply`. `server/maint/agent.py` emits
  `repair_done`, `verify_result`, `mechanic_no_show`, `part_out_of_stock` and `network_restored`. The trace
  (`web/src/cc/trace.tsx`, `GET /api/agent/trace`) already names the engine per decision
  (`engineWord`: "Granite · model" or "rules (fixed plan)").
- **Paths that still bypass the planner:**
  1. **Demo mode's alarm** (`Live.run_ims_demo`, `server/app.py` ~l.959) calls `self.run_agent("rules")`.
     That is the old digest in `server/agent.py` (`run_rules` / `run_llm`, its own tool table, its own
     `messages` table), and it sends WhatsApp through `alerts.after_digest`. It then calls
     `owner_agent.on_alarm`. The most-demoed moment therefore runs two systems.
  2. `POST /api/agent/run` and `Live.reply` (`agent.record_reply`): the old digest, its approval and its trace.
  3. WhatsApp inbound reaches four parsers in turn (`server/app.py` ~l.1460): `modules.replies.route`, then
     `brain.wa.inbound` (`server/cc_whatsapp.py`, which calls `brain.decide` directly), then
     `live.flow.inbound` (`server/factory/flow.py`), with `live.alerts.on_reply` also called from
     `/api/alerts/reply`. Only some of these end in a planner event.
- **Guardrails are already in tests:** `tests/test_guardrails.py` (14 tests: no tool named like a control,
  no state writes from planner code, gated paid actions at creation and send, approvals only from the
  owner's reply, grounding fallback, no cloud LLM SDK). The gate is `MaintenanceAgent.act` plus
  `server/modules/gate.py` (payload-hash binding). It is reused below and never rewritten.
- **Results stand as follows** (`docs/RESULTS.md`): loudness (RMS) wins the detector comparison (held-out
  pAUC 0.723, FAR 0.049). The autoencoder is below the DCASE baseline. Time to threshold is IMS-only
  (4 bearings, errors of a week or more). The planner evaluation covers 40 scenarios in mock mode. Granite
  vs rules (§4a) has never been run.
- **The 3 known failures in `tests/test_cc_whatsapp.py` don't fail here:** 4 of 4 pass on this Mac
  (`pytest tests/test_cc_whatsapp.py`, 2026-12-05). Phase 1 finds the conditions that make them fail
  (probably `.env` values such as `DHADKAN_WA_ENGINE` / provider `whatsapp_web`, ordering, or time) and
  fixes the test isolation.
- **Banned wording is still in the repo** ("days to failure", "days to fault level", "2–5 days"): README.md
  (l.244, 263, 505), SUBMISSION.md l.32, docs/JUDGES.md (l.59, 104), docs/DEMO.md, docs/PITCH.md,
  docs/ARCHITECTURE.md l.15, edge/ims.py, edge/results.py, server/factory/flow.py (l.131, 363),
  server/report.py, server/wa_agent.py l.37, web/src/ui/Forecast.tsx and tests/fixtures that use the
  phrase. `server/forecast.py` is the old straight-line estimator; `edge/rul.py` is the honest one.
- **Missing files:** `data/DATASETS.md`, `docs/RECORDING_PROTOCOL.md`, `docs/JUDGE_QA.md`; the deck
  (`/mnt/project-files/tech4bharat-deck/build.js`) isn't on this Mac, so Phase 5 writes `docs/DECK_CHANGES.md`.
- Disk: 121 GB free.

## Rules that apply to every phase

- **Planner LLM:** local Granite via Ollama only (`server/provider.py`), with the rules plan as fallback.
  No cloud SDK; `test_no_cloud_llm_sdk_anywhere_in_the_code` stays green.
- **New planner tools** go in `server/planner/tools.py` (`SPECS` plus `ToolBox.t_<name>`). Names avoid
  stop/shut/halt/control/mode/speed/power/trip (the guardrail test), and each has a rules-fallback
  counterpart in `server/maint/agent.py`. Anything outward goes through `MaintenanceAgent.act` and
  `modules/gate.py` with the payload hash re-checked at send time.
- **Grounding:** every new message type passes `server/planner/grounding.py`, and module texts pass
  `modules/say.py`. A test per message type feeds it an invented ₹ or part number and expects a rejection.
- **Labels:** DEMO / MOCK / SIMULATED in API payloads (`"label"` / `"source"` fields) and on screen.
- **Results:** any new number in RESULTS.md comes from a `docs/runs/*.json` written by code in this repo,
  and the tables are regenerated with `python -m edge.results`.
- **Local files:** `AGENTIC_FINALE_PROMPT.md` and `tools/wa-web/auth.old/` (a WhatsApp session backup) are
  in `.git/info/exclude` and are never committed.

---

## Phase 1: one brain, honest claims, quick fixes (branch `agentic/p1-one-brain`)

### 1.1 Every alarm and reply goes through the planner

| change | files |
|---|---|
| Demo mode's first alarm emits one `alarm` event (`brain.bus.emit`, idem `demo-alarm:<mid>:<k>`) instead of `run_agent("rules")` + `owner_agent.on_alarm`. The owner's WhatsApp comes from the planner's `ask_owner` / `tell_owner`, or from the fixed plan's notify step when Granite is down | `server/app.py`, `server/owner_agent.py` |
| `server/agent.py` keeps only what other modules import (`ranking`, `Cluster` helpers). `run_rules` stays as the fallback **digest** run only by the daily tick, never on an alarm. `run_llm` and its private tool table are removed if `/api/agent/run` with `engine=granite` is their only caller; `/api/agent/run` then emits a `daily_tick` | `server/agent.py`, `server/app.py`, `tests/test_agent*.py` |
| One inbound entry point, `brain.inbound(channel, phone, text, audio, sid)`. Order: module-coded replies (unchanged), else exactly one planner event (`owner_reply` / `owner_voice_note` / `owner_photo` / `mechanic_reply`) whose code-side effects apply a numbered approval. `cc_whatsapp.inbound` and `factory/flow.inbound` become thin formatters behind it. The Twilio, Meta, wa-web and `/api/alerts/reply` routes all call it | `server/brain.py`, `server/cc_whatsapp.py`, `server/factory/flow.py`, `server/owner_alerts.py`, `server/app.py` |
| Trace: each decision row shows engine + model, and handoffs to the rules plan say why (no Ollama, over budget, grounding rejection, Guardian). Demo mode shows one trace for the alarm → reply → booking chain | `server/brain.py:planner_trace`, `web/src/cc/trace.tsx` |

**New tests** (`tests/test_one_brain.py`):
- Every inbound route produces exactly one planner event and one decision row.
- Demo-mode alarm → decision with `engine` set; no row in the old `messages` / `tool_calls` tables.
- A retried webhook stays one event.
- The rules fallback still sends the alert when Ollama is down.
- The existing `test_flow`, `test_cc_whatsapp`, `test_owner_alerts` and `test_planner*` suites keep passing,
  rewritten only where they asserted the old double path.

### 1.2 The `test_cc_whatsapp` failures
Run the suite with the real `.env`, a clean env, `-p no:randomly` and a different day/time to reproduce.
Then fix the isolation (monkeypatch env, frozen clock) or the code. If a failure is real behaviour, fix the
code; nothing gets an `xfail` without a written reason in the test.

### 1.3 Signed device ingest
- Keys: `DHADKAN_DEVICE_KEYS=dev1:<hex>,dev2:<hex>` in `.env` (template in `.env.example`, generated by
  `make device-key NAME=…` / `.\dev.ps1 device-key`).
- Headers: `X-Dhadkan-Device`, `X-Dhadkan-Ts` and `X-Dhadkan-Sig` = hex HMAC-SHA256(key,
  `ts + "\n" + raw body`). The server rejects with 401 when the signature is missing or wrong, the device is
  unknown, the timestamp skew is over 300 s, or a `device:seq` is replayed. The existing idempotency stays.
- Applies to `POST /api/ingest/register` and `/api/ingest/reading`.
- **The browser recorder** (`?view=record`) can't hold a secret. `POST /api/ingest/live/start` (owner auth)
  issues a session key valid for 12 h, bound to one machine. The page signs with WebCrypto, and the key
  lives in memory only.
- `tools/sim_device.py` signs. `hardware/esp32_vibration.ino` signs with mbedTLS HMAC; it stays UNTESTED.
- Tests (`tests/test_ingest_auth.py`): unsigned, bad signature, stale timestamp, replay, wrong machine for
  a session key, and good. `DHADKAN_INGEST_OPEN=1` for local tests only, refused when `PUBLIC_BASE_URL` is set.

### 1.4 Docs match the code
- SUBMISSION.md, docs/JUDGES.md, README.md:
  - the Granite planner, with the rules fallback;
  - WhatsApp through the WhatsApp Web link for the demo, with Meta and Twilio coded but not used live;
  - 12 owner languages, 7 of them in native review (the count is read from `server/regional_langs.yaml`, not typed);
  - the current test count, from the `make test` output on the day.
- Replace "days to failure / days to fault level / 2–5 days" with severity bands plus "time to maintenance
  threshold, with range" (RESULTS §3b wording). This covers the UI (`web/src/ui/Forecast.tsx`, the flow's
  WhatsApp text, `server/report.py`, `server/wa_agent.py`) and the fixtures.
- A test (`tests/test_wording.py`) git-greps the tracked files for the banned phrases. History files that
  quote the old wording are allow-listed: AUDIT.md and RESULTS' generated text.

- **Demo moment:** Demo mode on the dry-run server. Loom 4 crosses its alarm, the trace shows "alarm ·
  Granite · ibm/granite4.2:8b-q3_K_M" (or "rules (fixed plan): Ollama not answering"), and one WhatsApp goes out. The
  owner replies 1 on the phones view, and the same trace continues with the approval and the booking.
- **Risks:**
  - Demo mode is the most rehearsed path, and rewiring it can break the WhatsApp alert. Mitigation: an
    end-to-end test of `run_ims_demo` with a stubbed source (the dry run asserts one alert) before the code
    moves.
  - Removing `server/agent.py` paths may break `/api/agent/*` callers in the UI (operator drawer). I'll
    check every call site in `web/src` first.
- **Stays MOCK:** technicians, the dealer, orders.

## Phase 1b: more real data, and retraining on it (branch `agentic/p1b-real-data`)

Downloads run on this Mac. Nothing raw is committed; everything lands under `data/real/` (git-ignored).

1. **`data/DATASETS.md` first.** For each set, record: the official URL, licence and citation checked on the
   page, size, sensors, sample rate, our use, and the download date. Sizes come from the page; **I ask you
   before any download over 20 GB** and give the total before starting.

   | group | sets | use |
   |---|---|---|
   | machine sound | DCASE 2020 T2 dev (all normal clips), additional training, evaluation; MIMII DUE (have); DCASE 2022/2023/2024 T2 (MIMII DG, ToyADMOS2) | detectors; domain-shift false alarms |
   | run to failure | NASA IMS (have), XJTU-SY, FEMTO-ST/PRONOSTIA (official source or a documented mirror), Paderborn time-varying run-to-failure (zenodo 10.5281/zenodo.10805042) | time to threshold |
   | multi-sensor | Paderborn KAt (vibration + current), MaFaulDa (accelerometers + microphone), Ottawa 2023 (acc + acoustic, stages), SUBF v2.0, FSTF; optional HUST ×2, MFPT | fault type; "why sound?"; current features |

2. **Make targets:** `make data-<name>` plus the `dev.ps1` equivalent. Each downloads, verifies the
   checksum where one is published, and converts to our format (`edge/datasets/<name>.py` → 16 kHz int16
   clips plus a `manifest.json`, or vibration arrays plus metadata).
3. **Training and evaluation**, each method frozen (config hash in the run record) before its test set is touched:

   | # | what | files | record |
   |---|---|---|---|
   | 1 | Detectors retrained per machine on all normal clips; chosen on the dev IDs; reported once on the DCASE 2020 eval IDs; domain-shift FAR on DCASE 2022–24 before and after the Phase 2 operating-state step | `edge/detectors.py`, `edge/compare.py` | `compare_<UTC>.json`, `domainshift_<UTC>.json` |
   | 2 | Fault type from bearing-geometry features (BPFO/BPFI/BSF/FTF bands, envelope); trained on CWRU + Paderborn (+HUST); leave one dataset out and IMS failures; confusion matrices | `edge/faulttype.py`, `edge/bearing_geom.py` (new) | `faulttype_<UTC>.json` |
   | 3 | Time to threshold, leaving one bearing out over IMS + XJTU-SY + FEMTO + Paderborn RTF: MAE, RMSE, coverage per dataset; "not enough data" states kept; never a date | `edge/rul.py` | `rul_<UTC>.json` |
   | 4 | Microphone vs accelerometer on MaFaulDa and Ottawa: same detector, same faults; detection rate, FAR, stage lead | `edge/mic_vs_acc.py` (new) | `micacc_<UTC>.json` |
   | 5 | Our recordings (fan + coin, lab motor) scored with the frozen models only | `scripts/live_trial.py` | `field_<UTC>.json` |
   | 6 | `python -m edge.results` regenerates RESULTS.md; the `.tflite` and `faulttype.joblib` are replaced **only if** the held-out numbers beat the current ones | `edge/results.py`, `edge/models/` | — |

- **New tests:** a converter test per dataset on a tiny synthetic sample, the manifest schema, a
  frozen-config check (a run record must carry the config hash it was chosen with), and `edge.results`
  rendering the new sections from fixture records.
- **Demo moment:** none on stage. A "Real data" slide whose numbers come from the records, and a
  confusion-matrix figure.
- **Risks:**
  - Size and time: DCASE 2022–24 plus Paderborn plus MaFaulDa are large; training per machine on all clips
    is hours on a CPU.
  - Mirrors for FEMTO.
  - zenodo has failed through an antivirus TLS proxy before.
  - Results may come out worse than today's, and they get published either way.
- **Lab data is lab data:** every place it's mentioned says so; only our own recordings count as field data.
- **Realistic by 13 Dec:** DATASETS.md, DCASE 2020 full and eval, XJTU-SY, and the RUL plus fault-type
  re-evaluation. The rest is aimed at the finale.

## Phase 1c: India-oriented data and models (branch `agentic/p1c-india`)

1. **Search for Indian datasets** on AIKosh, data.gov.in, Mendeley, IEEE DataPort, Kaggle, Zenodo and
   IIT/NIT/IISc pages, for atta chakki, powerloom, rice huller, monoblock/submersible pump, induction motor,
   bearing, vibration and acoustic. Findings go in DATASETS.md with the affiliation checked on the page.
   Nothing is called "Indian" without that check.
2. **The Mendeley smartphone vibration set** (rs4vz8n3t5/2, CC BY 4.0; healthy, low lubrication, cracked
   outer ring, voltage imbalance, broken rotor bar, 30/40/50 Hz, loaded and unloaded):
   - converter `make data-phonevib`;
   - evaluates the phone-on-housing idea and the operating-state step;
   - the record states that 100 Hz sampling sees only below 50 Hz: shaft-rate and supply effects, not
     bearing tones.
3. **Our own recordings:**
   - `docs/RECORDING_PROTOCOL.md`.
   - A recorder metadata form in `web/src/screens/Recorder.tsx` and `server/live_feed.py` with: machine
     type, hp, rpm, age, rewound, supply (phase, measured volts), phone model, placement, noise and consent.
     It's stored beside each clip, and audio stays on the recording computer.
   - Scored with the frozen models only. Only the numbers the consent allows are committed
     (`docs/FIELD_NOTES.md`).
   - **This needs people and visits: RVCE lab, a rewinding shop, a flour mill and a powerloom shed.** I'll
     build the tooling; your team records.
4. **Shed-noise robustness:** clips of real shed noise mixed into DCASE and our clips at measured SNRs, as a
   labelled augmentation for testing only (`edge/noise_mix.py`, record `noise_<UTC>.json`: FAR vs SNR). Mixed
   clips are never presented as field data.
5. **Supply conditions:**
   - voltage imbalance (the phone set, plus Paderborn current);
   - restarts after power cuts and generator switchover (IMS restart behaviour);
   - 50 Hz harmonics.
   - Agent change: a `power_restored` / restart window re-baselines and holds alarms (`edge/baseline.py`
     already skips restarts; I'll make the planner say "held: just after a power cut" in the trace). New
     event `supply_change`.
6. **Product context:**
   - ₹ prices only from cited Indian dealer pages or the rewinding shop's quote, in `server/faults.yaml`
     with source and date;
   - hp and rpm presets in `data/presets.yaml`;
   - IST, festival and season load as planner context (a read-only `calendar_context` in the planner's
     prompt context, not a tool that changes anything);
   - native reviewers named in `server/regional_langs.yaml` (**names come from you**);
   - ISO 20816 zones referenced only after I check the current standard's wording (I'll quote the public
     abstract; the standard itself is paid, so I'll say that).
- **New tests:** the metadata schema, consent gating of committed numbers, the noise-mix label carried into
  the record, and the restart window holding an alarm.
- **Demo moment:** "after a power cut the agent re-learns and says so, no false alarm".
- **Risks:** no Indian public data may exist (then we say so); consent and visit timing.

## Phase 2: new decisions the agent owns (branch `agentic/p2-decisions`)

Each decision is a planner tool, a rules fallback, tests, and a trace line. Schemas below are the tool's
JSON input → output; every output carries `source` and `label`.

| tool / decision | input → output | rules fallback | where |
|---|---|---|---|
| `request_evidence` | `{case_id, kind: "rerecord_30s"\|"hand_check", check?: "warm"\|"loose"\|"noise_at"…, expires_min≤240}` → `{question_id, holds_alarm: true, expires_at}` | on low confidence (`health.confidence < τ` or the detectors disagree): ask once, hold, alarm on timeout | `server/planner/tools.py`, `server/maint/agent.py`, `server/health.py` (confidence reasons) |
| `set_sampling` | `{machine, interval_s ∈ [30, default], reason, until_calm_n ≤ 20}` → `{interval_s, previous_s, expires_after_n}` | on entering watch: halve it (bounded); restore after N calm readings | new `server/sampling.py`; honoured by `server/live_feed.py`, `/api/ingest/live/*` (returns `next_interval_s`), `tools/sim_device.py` |
| operating state | (code, not a tool) per reading: off / idle / loaded from RMS (and Phase 3 VFD speed or current); baseline per state; "off" never scored; trace says "held: speed changed" | — | `edge/baseline.py`, `server/health.py`, `server/brain.py` |
| neighbour check | factory config `neighbours: [[A-P1, A-P2, "shaft"]]` → `{worst, influenced: [{id, by}]}` | same code | `server/factory/*.yaml`, `server/health.py`, NASA IMS demo |
| `plan_technician_week` | `{technician_id, days: 1..6}` → `{days: [{date, stops: [{case_id, machine, factory, why}]}], route_km}` | rank by urgency × ₹ at risk; `server/route.py` per day | `server/planner/tools.py`, `server/route.py`, WhatsApp accept or swap via `brain.inbound` |
| close the loop | after `repair_done`: re-record vs baseline v1 → `fixed` / `not_fixed` / `inconclusive`; on not fixed, a second opinion or warranty (`server/coverage.py`); the outcome stored as a label | existing verify step | `server/maint/agent.py`, `server/maint/store.py` (`labels`) |

- **Evaluation for the operating state:** MIMII DUE gearbox target domain, FAR before and after, in a run
  record (`domainshift_<UTC>.json`).
- **Evaluation for the neighbour check:** NASA IMS test 2; b2–b4 should become "influenced by b1"
  (`neighbour_<UTC>.json`).
- **New tests:**
  - `tests/test_evidence.py`: hold, expiry, answer, re-plan.
  - `tests/test_sampling.py`: bounds, restore, the recorder honouring it.
  - `tests/test_opstate.py`: off never scored, a per-state baseline, a speed change held.
  - `tests/test_neighbours.py`.
  - `tests/test_week_plan.py`: the mechanic swaps on WhatsApp.
  - `tests/test_close_loop.py`: not fixed → warranty or second opinion, label stored.
  - Guardrail additions: `set_sampling` changes only the sensor's interval (source check: no
    `operating` / `state` writes).
- **Demo moment:** the fan's speed changes and the trace says "held: speed changed" with no alarm. A doubtful
  reading makes the agent ask for a 30 s re-record on WhatsApp before alarming.
- **Risks:** the operating state from RMS alone mislabels idle vs loaded on some machines, so it gets a
  per-machine fitted threshold and is reported honestly. Sampling changes must not break the
  learning-window counts.

## Phase 3: integrations as agent tools (branch `agentic/p3-integrations`)

Each integration has a provider interface (`server/integrations/<name>.py`): a `Simulated` provider (tests
and Demo mode, labelled SIMULATED) and a real provider behind an `.env` switch. Anything outward goes
through the existing gate.

| tool | input → output | real provider | simulated | gate |
|---|---|---|---|---|
| `read_machine_signals` (read only) | `{machine}` → `{speed_rpm?, current_a?, kw?, kwh?, ts, source}` | Modbus TCP/RTU via `pymodbus` (read holding / input registers only); OPC UA via `asyncua` (read only); register map per machine in the factory YAML | `tools/modbus_sim.py`, a local Modbus server that drifts speed / current with the demo | none: reads only; a guardrail test greps the provider for `write_` calls |
| `publish_alarm` | `{case_id}` → `{topic, qos, published: bool}` | MQTT via `paho-mqtt`, Sparkplug-B-style topics `spBv1.0/dhadkan/DDATA/<factory>/<machine>`; publish only, no subscriptions that change anything | an in-process broker stub plus a log on screen | none (factory-internal); no write-back topics |
| `create_work_order` | `{case_id, approval_id}` → `{wo_id, status, url?}` | webhook POST to a CMMS with HMAC; payload schema in docs | `/api/mock/cmms` (MOCK) | yes: new approval kind `work_order` bound to the payload |
| `export_repair_cost` | `{factory, month, format: "csv"\|"json"\|"tally_xml"}` → `{file, rows, total_inr}` | file download or a Zoho Books API behind a key | file only | yes, `export_accounts` |
| `order_part` | existing flow → provider interface | dealer API (none yet) | MOCK dealer (existing) | existing |
| partner REST API | OpenAPI page `/api/docs/partner`; keys `DHADKAN_PARTNER_KEYS` with scope `health:read` | — | — | read-only; rate-limited |

- **Dependencies:** `pymodbus`, `asyncua` and `paho-mqtt` are added to `requirements.txt`. They're optional
  imports, so the server runs without them and the simulated providers need none.
- **New tests:**
  - per provider: the simulated provider, a provider that's down → the planner re-plans or notes it;
  - gate refusal for work orders and exports without approval;
  - the payload-hash change at send time refused;
  - Modbus read-only (source check);
  - partner key scope.
- **Demo moment:** the VFD speed from the Modbus simulator feeds "held: speed changed". The alarm appears
  on an MQTT log panel, and the work order lands in the MOCK CMMS only after the owner's 1. All of it is
  labelled SIMULATED / MOCK.
- **Risks:** dependency size on Windows (pure Python, should be fine); scope creep.
- **Stays MOCK / SIMULATED:** the CMMS, the dealer, the broker in the demo, and the Modbus devices.

## Phase 4: evaluation for the judges (branch `agentic/p4-eval`)

1. **`server/planner/evaluate.py` gets scenarios for:**
   - a low-confidence evidence request (answered and timed out);
   - a speed change held;
   - a neighbour influenced;
   - a week plan with a swap;
   - a failed repair re-plan;
   - each integration provider down;
   - a gate refusal on each outward tool (work order, export, order, a message to a new person).

   Hard check: 0 gate violations. Measures: re-plans reached, grounding rejections, holds that were right.
2. **`make eval-agent-live` / `.\dev.ps1 eval-agent-live`:** the same scenarios against local Granite, with
   a record in `docs/runs/planner_live_<UTC>.json`. It prints the command and what it measures. **You run it
   on this Mac; I report only numbers from a record you've produced.** The same goes for
   `scripts/eval_understand.py` (RESULTS §4a).
3. **`scripts/live_trial.py --record`:**
   - 20 normal plus 20 fault readings on a real fan, in two phone positions;
   - computes recall and FAR with Wilson intervals;
   - writes `docs/runs/live_trial_<UTC>.json`;
   - `edge.results` renders it.
4. **`docs/DEMO_SCRIPT.md`, a 3-minute finale script:**
   1. the fan learns its normal;
   2. a speed change, with no alarm;
   3. a coin taped on, then an evidence request or an alarm;
   4. the WhatsApp alert;
   5. the judge replies 1;
   6. the work order and the MQTT alarm (SIMULATED);
   7. the coin removed, a re-record, verified;
   8. the signed record.

   Plus a no-internet fallback: the dry-run provider, the local Modbus sim, and a recorded clip set.
- **Demo moment:** the evaluation table on a slide, with live numbers only if you've run them.
- **Risks:** a fan trial needs your hands and ~30 min.

## Phase 5: remaining finale items (branch `agentic/p5-finale`)

1. **Vibration node** (`hardware/esp32s3_vibration/`):
   - ESP32-S3 plus an accelerometer with ≥3 kHz bandwidth. Candidate parts are named after research; no
     prices unless cited.
   - Samples at 6.4 kHz or more; on-device FFT band energies plus envelope features; sends features with
     the device key over HTTPS.
   - A flash queue (LittleFS), a watchdog, and a heartbeat so "sensor lost" and "machine stopped" differ.
   - A wiring SVG, a mounting guide, and the exact flash-and-test steps. **UNTESTED until your team flashes it.**
   - A server feature-reading endpoint (`kind: "features"`).
2. **Proof of repair in 20 s:** one button in the machine panel runs the re-record against baseline v1 and
   opens the signed PDF (`server/prove.py`, the existing signer). It works with the live fan.
3. **`scripts/ear_test.py`:** a blind listening test (10 normal plus 10 fault clips, shuffled, answer
   sheet), scoring people against the frozen detector, written to `docs/runs/ear_<UTC>.json`. It needs
   people to take it.
4. **ROI:** `/api/roi` and an owner-screen card. Formula: failures/yr × recall × (hours down × ₹/h +
   emergency premium) − false alarms × check cost − subscription. Recall and FAR come from the latest run
   records (named on the card); every other input is entered by the owner and labelled "your estimate".
   Unit-tested.
5. **`docs/DECK_CHANGES.md`** (the deck script isn't on this Mac):
   - drop "days before it breaks" and "likely 2–5 days";
   - "12 languages (7 in review)";
   - the WhatsApp Web link for the demo;
   - a "measured vs simulated" slide;
   - a field-evidence slide filled only from FIELD_NOTES.md.
6. **`docs/JUDGE_QA.md`:** 32 questions, each answered with a pointer to a run record, test or file;
   unanswerable ones are marked. **The audit's list of 32 questions isn't in the repo.** Send me the list,
   or I'll draft the 32 from AUDIT.md, RESULTS.md and the PS 4.3 text and mark them as my draft.

## Order and cut line for 13 Dec (superseded 2026-12-06 by "Agentic 10/10" above; kept for the record)

Eight days aren't enough for every phase. I suggest:

1. **By 13 Dec:** Phase 1 (complete), Phase 2 (`request_evidence`, operating state, close the loop),
   Phase 3 (Modbus read, MQTT, work order with simulated providers), Phase 4 (scenarios,
   `eval-agent-live` ready, the live-trial path, the demo script), Phase 5.2 and 5.4.
2. **In parallel, on your Mac:** the Phase 1b downloads (they can run while I code; I ask before anything
   over 20 GB). Then the Granite live eval and the fan trial (you run them).
3. **13–27 Dec:** the rest of 1b (retraining), 1c (recordings need visits), Phase 2.4–2.5, the
   Phase 3 export and partner API, and Phase 5.1, 5.3, 5.5 and 5.6.

The phases stay in your order unless you say otherwise. If you agree with the cut line, I'll run Phase 1b's
downloads alongside Phase 1 coding.

## What I need from you before or during the phases

1. "go" on the Agentic 10/10 order (A1 → A6).
2. Native reviewers' names for `regional_langs.yaml` (Phase 1c).
3. Approval for downloads over 20 GB when I list them (Phase 1b).
4. The audit's 32 judge questions, if they exist anywhere (Phase 5.6).
5. People and time for: the fan trial, the Granite live eval, shed recordings with consent, and the
   listening test.

This plan is committed as the first commit of the Phase 1 branch.
