# Dhadkan

**Small Indian factories (powerlooms, flour mills, pumps) run old machines until they break. Dhadkan uses a
phone to hear failures coming, tells the owner on WhatsApp in their language, gets the right repair done only
after the owner says yes, and checks by sound that the repair worked.**

Built for Tech4Bharat problem statement 4.3 (machine failure prediction for small factories). Submission
notes: [SUBMISSION.md](SUBMISSION.md) · for judges: [docs/JUDGES.md](docs/JUDGES.md).

![Demo mode: a real NASA bearing failure replays as Loom 1's motor, the fault grows, the WhatsApp alert goes out](docs/media/demo.gif)

*60 seconds of Demo mode. The fault that grows is a real bearing failing on the NASA IMS test rig, not a
simulation. Regenerate with `python -m tools.demo_gif`.*

## What it does

1. **Listens.** Each machine learns its own normal sound; a phone (or a vibration sensor) scores every reading
   against it.
2. **Diagnoses.** A rising score becomes a severity band (Watch · Repair soon · Stop now · Replace) and a time to
   the maintenance threshold, always as a range. The fault, part, typical ₹ and warranty come from
   [server/faults.yaml](server/faults.yaml), never from a language model.
3. **Tells the owner** on WhatsApp in their language: 1 = send mechanic, 2 = later, 3 = details, 4 = claim help.
4. **Acts only on a yes.** The owner's "1" books the mechanic; a part is ordered only on its own "1". No code path
   can stop or control a machine: "consider stopping it" is only advice.
5. **Re-plans** when the world changes: the mechanic says no, the owner says wait, the machine is switched off,
   the sensor goes quiet.
6. **Verifies** the repair against the machine's original normal and signs the record (Ed25519, PDF).

## Quick start

macOS and Linux need **git**, **Python 3.12**, **Node.js 20+** and **make** (about 2 GB of disk). On native
Windows use `.\dev.ps1 <task>` instead of `make <task>` (`.\dev.ps1 help` lists them).

```bash
git clone https://github.com/Yojan-ui/dhadkan.git && cd dhadkan
make setup        # .venv (Python 3.12) + Python packages + the web app; other Python: make setup PYTHON=/path/to/python3.12
make demo-data    # the real machine recordings the factory screen replays (about 200 MB, DCASE 2020 / MIMII)
make demo         # builds the web app, starts the server on :8600, opens the browser
```

Trained models, the NASA IMS replay and every evaluation record are committed, so no training is needed.
Without any keys everything runs and every WhatsApp message is shown as **dry run**. Set `DHADKAN_DRY_RUN=1`
in `.env` to rehearse even when keys are present.

On the factory screen press **Demo mode (NASA IMS)**: Loom 1 replays a bearing that really failed, its score
climbs, the diagnosis card opens and the owner's alert goes out. Reply **1** to book the mechanic. In the
Demo mode panel, the **curveball** buttons throw surprises at the agent (see below).

### The agent's brain: local Granite (optional)

The planner runs on **IBM Granite through [Ollama](https://ollama.com)** on your own computer
(`ollama pull ibm/granite4.2:8b-q3_K_M`; `make llm-check` checks it). Without Ollama it uses the fixed rules
plan, and the trace says so. No cloud LLM is used by the planner.

### WhatsApp

| how | keys in `.env` | status |
|---|---|---|
| dry run (default) | none | every message built, logged and shown, nothing sent |
| **your own number, built-in link** (`tools/wa-web`) | `WHATSAPP_PROVIDER=web`, `WA_WEB_TOKEN`, `DHADKAN_PHONE_A` | **used for the demo**; unofficial, see below |
| Meta WhatsApp Cloud API | `WA_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_APP_SECRET`, `WA_VERIFY_TOKEN` | coded and tested with fakes, no real send yet |
| Twilio WhatsApp / SMS | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_SMS_FROM` | coded and tested with fakes, no real send yet |

Built-in link: put the keys in `.env`, then `cd tools/wa-web && npm install && npm start` and scan the QR with
WhatsApp (Settings → Linked devices). The login stays in `tools/wa-web/auth` (git-ignored, never commit it).
It is not Meta's official API and WhatsApp can ban a number that sends automated messages: it spaces messages
3 s apart, stops at 30 an hour, and only numbers in `.env` or numbers Dhadkan alerted reach the server. Alert a
second phone for a demo (your own number lands in "Message yourself" and does not ring).

Replies come back on signed webhooks (`/webhooks/whatsapp`, `/webhooks/twilio`, `/webhooks/waweb`); a badly
signed reply is rejected.

### Screens

| URL (on :8600) | what it shows |
|---|---|
| `/` | factory screen: 3D digital twin of three sheds, Needs attention, machine panel, Demo mode |
| `/?view=cc` | command centre: machines, telemetry, **AI Agents** (the planner trace), jobs, parts, analytics |
| `/?view=machine&m=A-G1` | one machine close up: the part the diagnosis points at, spectrum, trend, its case |
| `/?view=phones` | the owner's and the mechanic's WhatsApp, side by side |
| `/?view=owner&f=A&lang=hi` · `/?view=mechanic&f=A` | the owner's and the mechanic's phone screens |
| `/?view=record` | the live recorder: a phone's mic feeds a real machine (needs HTTPS: `make tunnel`) |
| `/?view=mill` | the flour-mill story, step by step |

## The agent: one brain, one case

```mermaid
flowchart LR
  EV["events: alarm, owner reply, voice note,<br/>mechanic reply, repair done, verify, curveballs"] --> PL["planner (server/planner)<br/>code-first effects, then<br/>Granite or the rules plan"]
  PL --> TOOLS["tools: find mechanic, propose slots,<br/>check parts, compare options, ask owner, book"]
  TOOLS --> GATE["approval gate + audit chain<br/>(server/maint)"]
  GATE -->|owner said 1| ACT["book / order / notify"]
  GATE -.->|never| STOP["✗ control a machine"]
  PL --> TRACE["one trace per case:<br/>event → reasoning → tools → approval → outcome"]
```

- **One planner for everything.** Every alarm, owner reply (WhatsApp, screen, chat), voice note, mechanic reply,
  repair result and daily tick is a typed event, stored once ([server/planner/](server/planner/)). Code applies
  what is certain first (an approval, a re-plan, a hold); then Granite chooses tool calls with the case, the
  machine's memory, the owner's preferences and the order book in front of it, or the rules plan does.
- **One case from the first alarm to the verified repair.** The alarm opens the machine's case before anything
  is sent; the owner's alert, stage messages, replies, chat about the machine, the mechanic, the repair and the
  verification all land on it. The command centre's *AI Agents* page and the machine panel show it, each step
  naming its engine: `Granite · model`, `rules (fixed plan)`, `code (fixed step)` or `template (faults.yaml)`.
- **Curveballs** (Demo mode panel, labelled SIMULATED): *Machine stopped*, *Sensor muted*, *Mechanic says no*,
  *Owner says wait*, *Resume*. Each goes in through the path a real one takes, and the trace says why the plan
  changed ("held: machine is off, not a fault", "T1 declined the visit → finding another mechanic", "owner chose
  later → asks again in 12 h, sooner if it gets worse").
- **Code decides what is allowed.** Only the owner's own numbered reply approves anything; paid actions are
  checked when created and again when sent, bound to the same payload; a reply with a ₹ amount, number or part
  number that no tool returned is rejected and the rules reply goes instead
  ([server/planner/grounding.py](server/planner/grounding.py)). Tests: [tests/test_guardrails.py](tests/test_guardrails.py).
- **The repair, end to end.** After the owner's "1" the agent finds and books a mechanic, sends the job to the
  mechanic's WhatsApp (accept, on the way, photo + "ho gaya"), asks separately before ordering a part (from a MOCK
  dealer), verifies the repair by sound, signs the record and writes the machine's **khata**.

## How detection works

```mermaid
flowchart LR
  MIC["phone mic, 10 s"] --> AE["autoencoder trained on<br/>normal sound only"]
  VIB["vibration sensor<br/>(optional)"] --> FT["fault type<br/>(trained on CWRU)"]
  AE -->|"score vs this machine's<br/>own alarm level"| TREND["trend → time to maintenance<br/>threshold, as a range<br/>(calibrated on NASA IMS)"]
  OWNER["owner's word,<br/>voice note"] --> CARD
  FT --> CARD
  TREND --> CARD["diagnosis card<br/>faults.yaml: part, ₹, labour,<br/>warranty, cost of waiting"]
  CARD --> WA["WhatsApp in the<br/>owner's language"]
```

1. **Listen.** One autoencoder per machine type learns normal sound and never sees a fault in training. Each
   machine gets its own learning period and baseline; recalibration needs the owner's approval.
2. **Trend.** The recent trend is projected to a maintenance threshold set from where real NASA IMS bearings
   failed. The answer is a range of days, or "no reliable estimate yet"; never a failure date.
3. **Name the fault.** With vibration, a classifier trained only on CWRU's labelled faults says inner race, outer
   race or ball; without it, the owner's word for the sound ("khat-khat", "seeti") picks it. The card says which.
4. **Diagnose.** Seven faults in `faults.yaml` (bearing wear, misalignment, imbalance, belt slip, cavitation,
   motor winding, looseness), each with the part, a cited ₹ range, labour, technician type, misuse and warranty.
5. **Tell.** The alert carries a before/now clip and a spectrogram, respects quiet hours and power cuts, escalates
   an unanswered Stop-now to the supervisor after 2 h, and queues (with SMS fallback) when offline.

**Warranty and insurance.** Upload a machine's warranty card, policy or invoice (or send a photo on WhatsApp).
Plain code, not a model, compares dates and the paper's own covers and exclusions; the alert then says whether
the repair is likely claimable, whom to call and "don't let anyone open it first". Reply 4 sends the claim steps
and a claim letter ([server/coverage.py](server/coverage.py); sample papers in
[data/sample_docs/](data/sample_docs/) are made up and say so).

**Languages.** 12 owner languages: English, Hindi, Marathi, Gujarati and Roman Hindi, plus Tamil, Telugu,
Kannada, Malayalam, Bengali, Punjabi and Odia, whose texts are drafts awaiting a native speaker's review
([server/regional_langs.yaml](server/regional_langs.yaml)).

## Devices and security

- **Signed readings.** `/api/ingest/register` and `/api/ingest/reading` refuse anything without a valid
  HMAC-SHA256 signature (401, nothing stored). Make a key with `make device-key NAME=esp-1` and add the printed
  line to `DHADKAN_DEVICE_KEYS` in `.env`. `tools/sim_device.py` and the ESP32 sketch
  ([hardware/](hardware/), untested on hardware) sign with it; the browser recorder gets a 12 h session key
  for one machine.
- **Login.** Approving, starting a demo or the recorder, and reading papers need a role
  ([server/auth.py](server/auth.py)). Set `DHADKAN_OWNER_TOKEN` (and `DHADKAN_TECH_TOKEN`,
  `DHADKAN_VIEWER_TOKEN`) before a real factory or a tunnel. With none set, a browser on this computer is the
  owner and a tunnel visitor is read only.
- **Secrets** live only in `.env` (git-ignored; template in [.env.example](.env.example)).

## Results

Full tables, failure cases and the DCASE baseline comparison are in [docs/RESULTS.md](docs/RESULTS.md).
The summary below is written by `python -m edge.results` from the records in `docs/runs/`.

<!-- results:start -->
| what | measured | compared with |
|---|---|---|
| fan: fault vs normal sound (DCASE 2020 official test split) | AUC 55.3% · pAUC 51.2% | DCASE baseline 65.83% · 52.45% |
| pump: fault vs normal sound (DCASE 2020 official test split) | AUC 63.7% · pAUC 56.3% | DCASE baseline 72.89% · 59.99% |
| slider: fault vs normal sound (DCASE 2020 official test split) | AUC 78.3% · pAUC 62.3% | DCASE baseline 84.76% · 66.53% |
| valve: fault vs normal sound (DCASE 2020 official test split) | AUC 54.1% · pAUC 50.6% | DCASE baseline 66.28% · 50.98% |
| loudness (RMS) threshold vs our autoencoder, same test clips | RMS has the higher AUC on 15 of 19 units | failure case |
| gearbox (MIMII DUE, source domain) | AUC 65.9% · pAUC 50.4% | – |
| fault type, CWRU bearing load never seen in training | accuracy 93.0% (mean of 4 loads) | 4 classes |
| fault type, CWRU fault size never seen (0.028 in) | accuracy 48.0% | failure case |
| NASA IMS 1st_test/b3 (inner race) | alarm 25.97 days before the end; 56/113 calibrated day ranges held the real remaining time | classifier said ball |
| NASA IMS 1st_test/b4 (ball) | alarm 25.97 days before the end; 142/163 calibrated day ranges held the real remaining time | classifier said ball |
| NASA IMS 2nd_test/b1 (outer race) | alarm 3.13 days before the end; 68/106 calibrated day ranges held the real remaining time | classifier said outer race |
| NASA IMS 3rd_test/b3 (outer race) | alarm 35.27 days before the end; 135/158 calibrated day ranges held the real remaining time | classifier said inner race |
| NASA IMS 2nd_test/b2 (did not fail) | 33.1% of readings at alarm | false alarms |
| NASA IMS 2nd_test/b3 (did not fail) | 82.7% of readings at alarm | false alarms |
| NASA IMS 2nd_test/b4 (did not fail) | 45.4% of readings at alarm | false alarms |

*Generated by `python -m edge.results`; details and sources in docs/RESULTS.md.*
<!-- results:end -->

## What doesn't work yet

- **No field data yet.** No recordings from a real shed and no owner interviews; every factory, owner, phone
  number, mechanic, dealer and order in the demo is invented and labelled DEMO / MOCK / SIMULATED.
  [scripts/score_recording.py](scripts/score_recording.py) and [docs/FIELD_NOTES.md](docs/FIELD_NOTES.md) are
  ready for the first visit.
- **Sound-only detection is weak.** Below the DCASE baseline on most units, near chance for fan and valve, and a
  plain loudness threshold beats our autoencoder on most units (table above). Loudness also moves with phone
  placement, shed noise and changes of speed or load.
- **Fault naming needs vibration.** The fault-type classifier works on vibration (CWRU, IMS), not phone audio,
  and fails on a CWRU fault size it never saw. From sound alone, the owner's word names the fault.
- **Time to threshold is rough.** It rests on four NASA IMS failures; errors are a week or more and the 80%
  range holds the truth 57–89% of the time (RESULTS.md 3b). A planning range, never a failure date.
- **The planner is not yet evaluated on Granite.** Its scenario evaluation (RESULTS.md 8, 0 gate violations) uses
  a scripted mock policy, so it measures the planner's code, not Granite's judgement. `make eval-agent LIVE=1`
  is the live run; its numbers will be published only from a run record.
- **WhatsApp has been used through the built-in link only** (unofficial, one Mac). Meta templates still need
  approval ([docs/WHATSAPP_TEMPLATES.md](docs/WHATSAPP_TEMPLATES.md)).
- **Optional cloud helpers exist outside the planner.** With a key set in `.env`, Claude can read photos of
  papers and Lyzr or Claude can word the stage messages (`DHADKAN_WA_ENGINE`); both are off by default, and the
  trace labels them "(cloud, opt-in)".
- **No Android app; the ESP32 node is untested.** The `.tflite` is timed on a laptop CPU only.
- **Prices are typical listed prices** from cited Indian sources (accessed 2026-11-16), not quotes; labour hours
  have no published source; downtime cost and output per hour (`data/sim/costs.json`) are assumptions a factory
  replaces with its own.
- **DCASE training used a subset**: the first 100 normal clips per machine ID (about a tenth of the official
  training split). Evaluation uses the full official test split.

## Commands

| make (macOS / Linux) | Windows | what |
|---|---|---|
| `make setup` | `.\dev.ps1 setup` | Python venv + packages + web app |
| `make demo-data` | `.\dev.ps1 demo-data` | the clips the factory screen replays |
| `make demo` | `.\dev.ps1 demo` | server + web app on :8600 |
| `make test` | `.\dev.ps1 test` | pytest and the web tests |
| `make lint` | `.\dev.ps1 lint` | ruff, black, eslint, prettier, tsc; zero warnings |
| `make eval-agent` (`LIVE=1`) | `.\dev.ps1 eval-agent` | the planner's scenarios (mock policy, or Granite) |
| `make data` · `make train` · `make results` | same | download the real datasets, retrain, regenerate RESULTS.md |
| `make device-key NAME=esp-1` | `.\dev.ps1 device-key esp-1` | a signing key for a sensing device |
| `make tunnel` | `.\dev.ps1 tunnel` | HTTPS + QR code so a phone's mic can record |

## What is in here

```
edge/      features, autoencoder + TFLite, per-machine baselines, fault type (CWRU), run-to-failure (NASA IMS), results
server/    API (app.py), faults.yaml + diagnosis, planner/ (events, Granite planner, tools, grounding),
           maint/ (cases, approval gate, fixed plan, audit), notify/ (WhatsApp, SMS, quiet hours, queue),
           curveballs.py, devicekeys.py, coverage.py (warranty), prove.py (verify + signed record), modules/
web/       React + Vite + react-three-fiber: factory twin, command centre, machine twin, phone screens, recorder
hardware/  ESP32 vibration node (untested)    tools/  sim_device.py, wa-web (built-in WhatsApp link)
docs/      ARCHITECTURE.md, RESULTS.md (generated), JUDGES.md, AGENTIC_PLAN.md, runs/ (every evaluation record)
tests/     pytest
```

## Data credits

- DCASE 2020 Task 2 development dataset (MIMII and ToyADMOS subsets), Koizumi et al., Purohit et al.:
  https://zenodo.org/records/3678171 (CC BY-SA 4.0). Baseline numbers from
  https://dcase.community/challenge2020/task-unsupervised-detection-of-anomalous-sounds
- MIMII DUE (DCASE 2021 Task 2 dev), Tanabe et al.: https://zenodo.org/records/4740355 (CC BY-SA 4.0)
- NASA IMS bearing dataset: J. Lee, H. Qiu, G. Yu, J. Lin, Rexnord Technical Services, IMS, University of
  Cincinnati; NASA Prognostics Data Repository.
- CWRU Bearing Data Center, Case Western Reserve University: https://engineering.case.edu/bearingdatacenter
- Price and warranty sources: listed per entry in `server/faults.yaml`.

The clips in `docs/media/` are unmodified channel-0 extracts from MIMII (CC BY-SA 4.0).
