# Dhadkan for judges (statement 4.3)

**Problem.** Small Indian factories (powerlooms, flour mills, pumps) run old machines until they
break. A typical powerloom unit is small: 3,85,596 units ran 24,86,418 looms in the 2013 baseline
survey ([source](https://www.technicaltextiles.in/?p=29103)), about six per unit. Dhadkan listens to
each machine, notices when it moves away from its own normal, tells the owner on WhatsApp in their
language, gets the right repair done, and proves it worked. **Only the owner decides; no code path can stop a machine.**

**Run it (fresh clone):** `make setup && make demo-data && npm run demo`: the Digital Twin opens, the
real NASA bearing failure plays as Loom 4, and the agent acts at the alarm. Phone
screens: `?view=owner&f=A&lang=hi` and `?view=mechanic&f=A`. If the internet fails, see
[DEMO_SCRIPT.md](DEMO_SCRIPT.md). How the parts fit together: [ARCHITECTURE.md](ARCHITECTURE.md).

## PS 4.3 requirements: where to look

| PS 4.3 requirement | how | evidence |
|---|---|---|
| Learn from weeks of normal, unlabelled operation | each machine learns its own normal (learning period, then baseline v1 from that machine's readings only); versions; drift-safe adaptation; owner-approved recalibration | [edge/baseline.py](../edge/baseline.py), [tests/test_baseline.py](../tests/test_baseline.py) |
| Detect deviations before a breakdown | six unsupervised detectors compared; the one chosen on selection units is reported on held-out units (AUC, pAUC, precision, recall, F1, false-alarm rate); one clean test on 12 machines no model heard (DCASE 2020 eval IDs): ensemble AUC 82.7%, 62% caught at 9% false alarms; 36 run-to-failure bearings: all 4 IMS failures flagged 0.5-4.9 days before the end, healthy neighbours on the same shaft 0.2-3.7% | [edge/compare.py](../edge/compare.py), [edge/classify.py](../edge/classify.py), [edge/bearings.py](../edge/bearings.py), [RESULTS.md 1c](RESULTS.md), [DATA_MORE_RESULTS.md](DATA_MORE_RESULTS.md), [BEARING_FALSE_ALARMS.md](BEARING_FALSE_ALARMS.md) |
| Ageing machines that change speed or load | operating-state gate: off is never scored; a running reading 6-20 dB quieter than its learned normal (slower, unloaded) is never scored against the loaded normal; a speed learned during the learning days gets its own normal | [edge/baseline.py](../edge/baseline.py), [tests/test_rerecord.py](../tests/test_rerecord.py) |
| Anyone could post fake readings | each device signs its readings (HMAC key per device, timestamp, machine bound); unsigned, stale or misdirected posts get 401 and store nothing | [server/devicekeys.py](../server/devicekeys.py), [tests/test_ingest_auth.py](../tests/test_ingest_auth.py) |
| ... with honest uncertainty | health engine: status, urgency, confidence with reasons; time to *maintenance threshold* with a range, "not enough data" after gaps/restarts | [server/health.py](../server/health.py), [edge/rul.py](../edge/rul.py), [RESULTS.md 3b](RESULTS.md) |
| Work offline | scoring, health and the agent run locally; outward actions queue and are sent once; audit log syncs idempotently; conflicting decisions asked again | [server/maint/sync.py](../server/maint/sync.py), [RESULTS.md 5-6](RESULTS.md) |
| Affordable hardware | phone mic; ESP32 + MPU6050 node (untested sketch); device ingest with live/upload/simulated labels; per-reading cost | [hardware/](../hardware/), [server/ingest.py](../server/ingest.py), [RESULTS.md 7](RESULTS.md) |
| Help plan maintenance (agentic) | a persistent case per anomaly: recall history, find a technician, check parts, cite costs, ask, book, verify against the original baseline; recovers from network, provider, technician and crash failures | [server/maint/agent.py](../server/maint/agent.py), [RESULTS.md 6](RESULTS.md) (200 fault-injection runs) |
| Production-stop decisions stay with the owner | no tool can stop a machine; paid actions refuse to run without an approved approval (checked again at send time) | [tests/test_maint_agent.py](../tests/test_maint_agent.py), [tests/test_guardrails.py](../tests/test_guardrails.py) |
| Simulated or recorded signals | the flour-mill story replays real MIMII DUE recordings; everything simulated is labelled on screen | [server/flourmill.py](../server/flourmill.py), `?view=mill` |

**The Digital Twin (main screen) and the owner's agent:**

| what | where | screenshot |
|---|---|---|
| Factory digital twin: machines running, shaking with the live score; simulated plant (power, air, water, product links), workers, forklift | [web/src/scene/](../web/src/scene/), [data/sim/plant.json](../data/sim/plant.json) | [floor](twin/floor.png) |
| Connections: what one stop takes with it, ₹ from costs.json | [server/plant.py](../server/plant.py), [tests/test_plant.py](../tests/test_plant.py) | [cascade](twin/connections.png) |
| Look inside a machine; How it works walkthrough | [web/src/scene/Inside.tsx](../web/src/scene/Inside.tsx), [web/src/scene/Tour.tsx](../web/src/scene/Tour.tsx) | [inside](twin/inside.png), [walkthrough](twin/walkthrough.png) |
| One planner for every alarm, owner reply, voice note and mechanic reply: local IBM Granite (Ollama), the fixed rules plan when Ollama is not answering; one trace names each step's engine; acts on an alarm by itself; money waits for "1 = Haan" | [server/planner/](../server/planner/), [server/owner_agent.py](../server/owner_agent.py), [tests/test_one_brain.py](../tests/test_one_brain.py), [tests/test_owner_agent.py](../tests/test_owner_agent.py) | [agent chat](screenshots/digital-twin/4-agent.png) |
| Chat by text or voice in hi, mr, gu, ta, kn, te, en, Hinglish; replies in kind; ₹ lakh/crore, IST | `/api/agent/chat`, `/api/agent/voice` | |
| Warranty / insurance: owner uploads each machine's papers (or sends a photo on WhatsApp); Claude reads them when a cloud key is set (optional, off by default; offline rules for text); code decides if the fault is claimable; the alert says so in the owner's language with whom to call, the deadline and "don't open it"; reply 4 = claim steps + claim letter | [server/coverage.py](../server/coverage.py), [server/docs_api.py](../server/docs_api.py), [tests/test_coverage.py](../tests/test_coverage.py), [data/sample_docs/](../data/sample_docs/) | [papers panel](screenshots/digital-twin/5-papers.png) |

The planner runs on local Granite when Ollama is up, and on the rules plan otherwise; the trace says which.
It has not been evaluated on Granite for the full record (RESULTS.md says so). The planner has no cloud LLM
path (`tests/test_guardrails.py`).

**The command centre (`?view=cc`):** Settings → Demo scenario → *Start fault* on C-F2, then *DEMO · play
readings*. Watch the agents board (AI Agents), approve on the recommendation, report the repair on the
machine, and read the verification on Maintenance Jobs. Tests: tests/test_command_centre.py.

**The 6-minute path:** `make serve`, open `?view=mill`, press *Play to the next decision*, cut and
restore the network, approve the visit, play to the end. Headless: `make mill`. The audit of the
repository before these changes is in [AUDIT.md](AUDIT.md).

## How each requirement is met

The official statement text is not in this repo. These are the requirements as we were briefed
(build spec sections 1–10).

| requirement | where | status |
|---|---|---|
| Listen: normal-only autoencoder, AUC/pAUC per machine on the official split | [edge/train.py](../edge/train.py), [edge/scoring.py](../edge/scoring.py) | done; weak for fan/valve (below) |
| RMS-threshold baseline; TFLite size and ms/window; battery | [edge/listen_eval.py](../edge/listen_eval.py) | done; **RMS wins on most units**; battery not measured (no app) |
| Learning period ("din 4/7"), drift-safe adaptation, noisy-shed flag | [edge/baseline.py](../edge/baseline.py) (per machine, versioned), [edge/adapt.py](../edge/adapt.py) | done, tested |
| NASA IMS time to the maintenance threshold (with range) + replay; CWRU fault type | [edge/ims.py](../edge/ims.py), [edge/faulttype.py](../edge/faulttype.py) | done; 4 failures only |
| Understand: Granite second look (local Ollama), rules fallback | [server/understand.py](../server/understand.py) | built and tested with a fake client; Granite run not evaluated yet |
| Granite vs rules on 30+ labelled faults | [scripts/eval_understand.py](../scripts/eval_understand.py) | ready (48 CWRU cases); **not run yet** (slow on CPU) |
| Voice notes → Whisper → weak label on the alert | [server/owner_alerts.py](../server/owner_alerts.py) `on_voice`, [server/folk.py](../server/folk.py) | done, tested |
| faults.yaml: 7 faults, severity, repairable, fix + ₹ + labour + technician, misuse, warranty, sources | [server/faults.yaml](../server/faults.yaml), [server/diagnosis.py](../server/diagnosis.py) | done; labour hours and bearing warranty unsourced (null) |
| Tell: built-in WhatsApp Web link for the demo; Meta Cloud API + Twilio coded; per-severity templates, buttons; 31 owner languages (en, hi, mr, gu, Roman Hindi + 26 drafts in native review, all 22 of the Eighth Schedule); clip + spectrogram | [server/notify/](../server/notify/), [tools/wa-web/](../tools/wa-web/), [WHATSAPP_TEMPLATES.md](WHATSAPP_TEMPLATES.md) | real sends through the built-in link only (one Mac); Meta / Twilio not used for a real send |
| Approval gate, no stop tool, escalation 2 h, quiet hours, power cuts, daily digest, offline queue + SMS | [server/fix.py](../server/fix.py), [server/notify/policy.py](../server/notify/policy.py), [server/notify/service.py](../server/notify/service.py) | done, tested |
| Fix: mechanic job on "Mechanic bulao", dealer stock, weekly parts forecast (Message Batches) | [server/fix.py](../server/fix.py) | done; stock is mock data |
| Prove: re-record verification, signed repair record (PDF), mechanic success rate (owner only), passport, labels | [server/prove.py](../server/prove.py) | done, tested (tamper, privacy) |
| Setup: presets, factory profile, WhatsApp onboarding, 30 s baseline per machine | [server/onboard.py](../server/onboard.py), [data/presets.yaml](../data/presets.yaml) | done, tested |
| Screens: owner (white, big Devanagari), mechanic, 3D cluster | [web/src/screens/](../web/src/screens/), [web/src/scene/](../web/src/scene/) | done |
| Proof docs: RESULTS (incl. failures), field scoring script, field notes template | [RESULTS.md](RESULTS.md), [scripts/score_recording.py](../scripts/score_recording.py), [FIELD_NOTES.md](FIELD_NOTES.md) | done; no field recordings yet |
| Tests: guardrail, approval gate, queue, payloads + webhooks, escalation, quiet hours, i18n, schema, verification, tamper, privacy | [tests/](../tests/) | all pass (`make test`) |

## Real results

<!-- results:start -->
| what | measured | compared with |
|---|---|---|
| fan: fault vs normal sound (DCASE 2020 official test split) | AUC 58.0% · pAUC 51.9% | DCASE baseline 65.83% · 52.45% |
| pump: fault vs normal sound (DCASE 2020 official test split) | AUC 67.8% · pAUC 60.2% | DCASE baseline 72.89% · 59.99% |
| slider: fault vs normal sound (DCASE 2020 official test split) | AUC 84.7% · pAUC 69.4% | DCASE baseline 84.76% · 66.53% |
| valve: fault vs normal sound (DCASE 2020 official test split) | AUC 65.3% · pAUC 51.4% | DCASE baseline 66.28% · 50.98% |
| loudness (RMS) threshold vs our autoencoder, same test clips | RMS has the higher AUC on 14 of 19 units | failure case |
| gearbox (MIMII DUE, source domain) | AUC 66.2% · pAUC 50.6% | – |
| fault type, CWRU bearing load never seen in training | accuracy 93.0% (mean of 4 loads) | 4 classes |
| fault type, CWRU fault size never seen (0.028 in) | accuracy 48.0% | failure case |
| NASA IMS 1st_test/b3 (inner race) | alarm 0.47 days before the end; 0/6 calibrated day ranges held the real remaining time | classifier said ball |
| NASA IMS 1st_test/b4 (ball) | alarm 4.87 days before the end; 68/80 calibrated day ranges held the real remaining time | classifier said ball |
| NASA IMS 2nd_test/b1 (outer race) | alarm 1.96 days before the end; 3/42 calibrated day ranges held the real remaining time | classifier said outer race |
| NASA IMS 3rd_test/b3 (outer race) | alarm 2.42 days before the end; 13/13 calibrated day ranges held the real remaining time | classifier said inner race |
| NASA IMS 2nd_test/b2 (did not fail) | 0.2% of readings at alarm | false alarms |
| NASA IMS 2nd_test/b3 (did not fail) | 0.2% of readings at alarm | false alarms |
| NASA IMS 2nd_test/b4 (did not fail) | 3.7% of readings at alarm | false alarms |

*Generated by `python -m edge.results`; details and sources in docs/RESULTS.md.*
<!-- results:end -->

## Limitations (read these before scoring)

- **Sound-only detection is weak**, and a plain loudness threshold beats our autoencoder on most units.
  In the scripted MIMII replay, the "faulty" blower is never warned about. Demo mode's real bearing is
  the replay where the score climbs to failure.
- **Fault naming needs vibration**, and transfer from CWRU to IMS is partial: inner race at the first
  alarm, then outer race.
- **Early warning is a day or two, on vibration.** The strict alarm rule (chosen on 10 calibration bearings,
  reported on 26 others) flags IMS failures 0.5-4.9 days before the end; a looser rule warned weeks early but
  false-alarmed on healthy bearings, so we dropped it. Sound has no run-to-failure data, so no sound lead time.
- **Time to the maintenance threshold** rests on four real failures, and the ranges span a factor of 10–30.
- **The operating-state gate reads loudness only** (no speed or current sensor): a fault that makes a machine
  6 dB quieter is not scored, and a faster, louder setting is not gated.
- **Not done:** an Android app, a Meta / Twilio WhatsApp send, a full Granite evaluation of the planner, spoken alerts,
  field recordings, owner interviews. Prices are listed prices, downtime cost is an assumption, and
  every factory and owner in the demo is invented.
