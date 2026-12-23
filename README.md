# Dhadkan

**Small Indian factories (powerlooms, flour mills, pump sets) run old machines until they break. Dhadkan
listens to each machine, notices when it starts to sound or shake differently from its own normal, tells the
owner on WhatsApp in their language, runs the repair once the owner says yes, and checks afterwards that the
machine is back to normal.**

Monitoring exists for big plants with costly sensors. Nothing serves a small shed with a phone, in the
owner's language, and nothing checks that the repair actually worked.

Built for Tech4Bharat 2026, problem statement 4.3 (Industrial Manufacturing, Agentic AI). Prototype: the
models are trained and tested on real machine recordings from Hitachi, NTT, NASA and Case Western Reserve
University ([list and links](#tested-on-real-recordings)). The factory on screen is a demo factory.

**Live site:** <https://dhadkan-3s6m.onrender.com>. It runs the same code as this repository's `main` branch:
Render rebuilds it on every merge. Free plan, so the first visit after a quiet spell takes about a minute to wake.

![The home screen during Demo mode: Loom 4 in the Alert group on the left, the loom glowing in the 3D factory, and its panel with the owner's visit request in Hindi, Haan / Nahi, and live sound](docs/screenshots/readme/demo-alarm.jpg)

*Demo mode on the home screen. Loom 4's motor bearing is a real bearing that failed on the NASA IMS test
rig (test 2, bearing 1), replayed as this loom in our demo factory. The other 11 machines are healthy
or still learning their normal, so they raise no alarms.*

## Contents

[Tested on real recordings](#tested-on-real-recordings) ·
[Latest results](#latest-results-22-dec-2026) ·
[Run it](#run-it-step-by-step) ·
[WhatsApp](#whatsapp-alerts-from-your-own-number) ·
[The factory screen](#the-factory-screen) ·
[Phone as the sensor](#no-hardware-the-owners-phone-is-the-sensor) ·
[The agent](#the-agent-one-case-from-alarm-to-verified-repair) ·
[Ask Dhadkan](#ask-dhadkan-a-chat-that-answers-from-evidence) ·
[How detection works](#how-detection-works) ·
[Warranty and insurance](#warranty-and-insurance-can-i-claim-this-repair) ·
[Results](#results) ·
[Limits](#what-doesnt-work-yet) ·
[Repo layout](#what-is-in-here) ·
[References](#references)

## Tested on real recordings

Every detection number in this README comes from recordings of real machines, published by the groups below. Where we
added noise or mixed machines together on a computer, the results table says so.

| real data | what was recorded | where we got it |
|---|---|---|
| **DCASE 2020 Task 2 / MIMII** (Hitachi, NTT) | 32,000+ ten-second clips of 28 real fans, pumps, sliders and valves, healthy and faulty, with background noise recorded in real factories | [Zenodo 3678171](https://zenodo.org/records/3678171), [3727685](https://zenodo.org/records/3727685), [3841772](https://zenodo.org/records/3841772) |
| **DCASE 2022 Task 2** (Hitachi) | 15 sets of recordings of real bearings, fans, gearboxes, sliders and valves under changing speed, load and background | [Zenodo 6355122](https://zenodo.org/records/6355122) |
| **MIMII DUE** (Hitachi) | 360 clips of real gearboxes, with noise from real factories | [Zenodo 4740355](https://zenodo.org/records/4740355) |
| **NASA IMS** (University of Cincinnati) | real bearings on a test rig, run day and night until they failed | [NASA data repository](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/) |
| **FEMTO-ST** and **XJTU-SY** | 32 more real bearings on test rigs, run until they failed | [NASA data repository](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/), [XJTU-SY](https://github.com/WangBiaoXJTU/xjtu-sy-bearing-datasets) |
| **Industrial air compressor** (Shaikh, Jawarkar, Ahmed) | 9.4 hours of one real compressor recorded where it works, healthy and in 14 unhealthy states; nothing mixed in, nothing damaged on purpose | [Zenodo 12685116](https://zenodo.org/records/12685116) |
| **CWRU** (Case Western Reserve University) | 48 vibration recordings of healthy and damaged motor bearings | [CWRU Bearing Data Center](https://engineering.case.edu/bearingdatacenter) |

The WhatsApp alert and reply loop was tested on a real phone. Prices and warranties in `server/faults.yaml` each
name their Indian source.

**What is demo.** The three factories on screen are a demo: their owners, mechanics, dealers, layout
(`data/sim/plant.json`) and running costs (`data/sim/costs.json`) are made up, and the screen labels them. A growing
fault on any machine except the Demo-mode loom is blended from real healthy and faulty clips. We have not recorded in
a working shed yet; that is the next step.

**How early does it warn?** Measured on 36 real bearings that were run until they failed (NASA IMS, FEMTO,
XJTU-SY; all vibration). With the strict rule the product uses, all 4 IMS failures were flagged 0.5 to 4.9
days before the end (median about 2 days), and the healthy bearings on the same shaft stayed quiet (0.2-3.7%
of readings). A looser rule warned 3 to 35 days early but alarmed on 33-83% of those healthy bearings' readings,
so we dropped it ([docs/BEARING_FALSE_ALARMS.md](docs/BEARING_FALSE_ALARMS.md)). On sound, tested once on 12
machines no model ever heard (DCASE 2020 evaluation IDs), the healthy/faulty ensemble scores AUC 82.7% and
catches 62% of faulty clips at 9% false alarms. There are no field recordings from a real shed yet, so this is
"alerts when a machine moves away from its own normal", not "predicts the day it breaks".

## Latest results (22 Dec 2026)

| what | measured | the catch |
|---|---|---|
| **Which machine is faulty?** 7 real machines' recordings played together as one shed, a phone on each, one real fault made louder | the right machine is named **99.8%** of the time; a healthy neighbour is also blamed **6.5%** of the time (was 30.2%); generator noise blamed on a machine **0%** (was 100%) | the machines are real recordings; we mixed them into one shed on a computer, with computer-made shed noise. Not tested in a working shed yet. The three sheds gave 2.8% to 11.7% wrong blame. Quiet faults are caught only 22% of the time ([docs/NOISE.md](docs/NOISE.md)) |
| **Horns, dropped parts, a neighbour starting** (6 dB louder than the machine) | false alarms **80% → 0%** of single readings with the burst filter | real machine recordings, computer-made horns and knocks; bursts only as loud as the machine still cause 21% ([docs/NOISE.md](docs/NOISE.md)) |
| **Healthy machines flagged** (12 machines no model was trained on, 400 machine-days each) | **0.4%** of healthy days, with the processing the live app uses today | it catches **49.5%** of faulty days, most of them on loudness changes under 1 dB. Before the burst filter was added on 21 Dec it was 0% and 67.5%. On 15 newer sets of real recordings it flagged **24%** of healthy days ([docs/COMPRESSOR.md](docs/COMPRESSOR.md)) ([docs/FALSE_ALARMS.md](docs/FALSE_ALARMS.md)) |
| **DCASE 2020 sound benchmark**, official rules, 4 machine types | our benchmark model scores **94.8 AUC** on machines it trained on and **79.0** on 12 machines it had never heard (averages of 3 training runs); official baseline 75.5, 2020 winner 95.5 | the 94.8 is only for machines whose own normal recordings were in the training, as the challenge allows; a new customer's machine is the 79.0 case. It is **not in the live app**, which uses a simpler loudness check ([docs/BENCHMARK.md](docs/BENCHMARK.md)) |
| **A real air compressor in its own factory**, 9.4 hours, same code as the live app | **not good enough yet**: caught **5 of 21** unhealthy recordings, and gave false alarms on 2 of 5 healthy ones | the live check listens for loudness, and this machine's faults change the tone, not the loudness. A tone check hears them better (AUC 91-93%), but it also alarmed on healthy machines when we tried it on 15 other sets of real recordings, so it is not in the app ([docs/COMPRESSOR.md](docs/COMPRESSOR.md)) |
| The agent on **IBM Granite, live** (local Ollama, one Mac, `make eval-agent LIVE=1`, run 6, 8 Dec) | **54 of 54** scenarios on the demo factory (demo data and clock): 42/42 decided by Granite, 12/12 misbehaviour checks caught by the guardrails, 9/9 re-plans, **0** approval-gate violations, median 36 s per turn | one run on one machine; language is checked by script (86% of 72 messages), not by a native speaker |
| **Voice notes, both ways** | alerts in a natural voice in **29 of 31** languages; owners can answer by voice, and Dhadkan books only after a yes | no native speaker has listened yet, and speech-to-text on real shed noise is not measured ([docs/VOICE_NOTES.md](docs/VOICE_NOTES.md), [docs/VOICE_REPLIES.md](docs/VOICE_REPLIES.md)) |

**Why the live app does not use the 94.8 model:** on machines it has never heard, at a real alarm level, the
loudness check caught more faulty clips (55% against 41%) with fewer false alarms (4.1% against 5.6%).

The live agent run is `docs/runs/planner_20261208T101449Z.json`.

## Run it, step by step

Tested on macOS and Linux. On Windows use PowerShell with `.\dev.ps1 <task>` in place of `make <task>`
(`.\dev.ps1 help` lists them). You need **git**, **Python 3.12**, **Node.js 20+** with npm, and **make**;
about 2 GB of disk and an internet connection for the first setup.

**1. Get the code**

```bash
git clone https://github.com/Yojan-ui/dhadkan.git
cd dhadkan
```

**2. Install (once, several minutes)**

```bash
make setup             # .venv with Python 3.12, the Python packages, then the web app (npm ci)
```

If your default `python3` is not 3.12: `make setup PYTHON=/path/to/python3.12`. With conda:
`conda create -y -n py312 python=3.12 && conda activate py312 && make setup PYTHON="$(which python)"`.

**3. Start it**

```bash
npm run demo           # builds the web app, starts the server on port 8600 with the NASA IMS replay, opens the browser
```

Open **http://127.0.0.1:8600** if the browser does not open by itself. Trained models and the NASA IMS replay
are in the repo, so Demo mode needs no download.

**4. Try Demo mode**

1. Press **Demo mode** in the top bar.
2. Type a WhatsApp number (any +91 number) and pick a language. Press **Start Demo mode**.
3. Loom 4's health score climbs as the real bearing wears out. When it passes the alarm, the CWRU classifier
   names the fault from the vibration (see Loom 4's **Repair** tab) and the alert goes to the number you typed
   (or shows as **dry run** with no WhatsApp set up).
4. Reply **1** on WhatsApp (or press **Haan** on the card) and the agent runs the repair: it books a demo
   mechanic, asks before buying the part, checks the repair and writes it in the machine's khata.
   The full walk-through is in [docs/DEMO_AGENT.md](docs/DEMO_AGENT.md).

**5. (Optional) the other machines' sounds**

```bash
make demo-data         # 198 MB of DCASE 2020 / MIMII clips from zenodo.org, replayed on the other machines
```

Without it, the other machines show "no reading yet" and only Demo mode plays. To skip the download, copy the 180
clips that ship with the repo: `mkdir -p data/raw && cp -r data/demo_clips/. data/raw/`. That is enough for the
screen, not for every test in step 7.

**6. (Optional) the local LLM**

The agent's planner runs on **IBM Granite through Ollama**, on your own computer: no API key, no cloud call.

```bash
ollama pull ibm/granite4.2:8b-q3_K_M
make llm-check         # is Granite answering? provider, model, latency, one real tool call
```

Without Ollama, the fixed plan (rules) runs every step instead, and the trace says so.

**7. Run the tests**

```bash
make test              # pytest and the web app tests
make lint              # ruff + black, eslint + prettier + tsc, zero warnings
```

The tests that use DCASE clips need `make demo-data`; without it they skip and say so.

**If something goes wrong**

| message | fix |
|---|---|
| `.venv/bin/python: No such file or directory` | run `make setup` first |
| `Python 3.12+ needed` | `make setup PYTHON=/path/to/python3.12` |
| `KeyError: 'pump/id_00'` | the clips for the other machines are missing: `make demo-data` |
| `address already in use` (port 8600) | stop the other copy, or `make demo-ims PORT=8700` |
| WhatsApp shows "dry run" | no provider set up; see [WhatsApp](#whatsapp-alerts-from-your-own-number) |
| Demo mode says the WhatsApp link is down | the `make wa-web` Terminal is closed or not linked; start it again |
| the phone shows "Waiting for this message" | relink: stop `make wa-web`, rename `tools/wa-web/auth` to `auth.old`, start it and scan the QR again |
| the link keeps dropping ("conflict", "replaced") | a second copy of `make wa-web` is running; close every copy but one |

## WhatsApp: alerts from your own number

The demo sends real WhatsApp through a **built-in link** (`tools/wa-web`): Dhadkan links to your number the way
WhatsApp Web does, so the alert arrives the moment it fires, in the owner's language, with numbered choices
(1 send mechanic, 2 later, 3 details). The reply comes back the same way and shows on the alert card.

1. In `.env` (copy `.env.example` first): `WHATSAPP_PROVIDER=web`. Optionally set `WA_WEB_TOKEN` to any
   long random text, and the owner's number in `DHADKAN_PHONE_A`.
2. In a second Terminal: `make wa-web`. Scan the QR it prints with WhatsApp (Settings > Linked devices >
   Link a device). The login is kept in `tools/wa-web/auth` (git-ignored), so you scan only once.
   **Keep this Terminal open** while you demo.
3. Start Dhadkan (`npm run demo`). Demo mode shows "linked, ready to send" when the link is up. The number
   typed in Demo mode gets the owner's alert and the owner's stage messages; alerts queued while the link was
   down go out as soon as it comes back.

Use a second phone for the owner: a message to your own linked number lands in "Message yourself" and makes
no sound. This is not Meta's official API, and WhatsApp can ban a number that sends automated messages, so the
link spaces messages 3 s apart, stops at 30 an hour (`WA_WEB_GAP_MS`, `WA_WEB_CAP`), and only listens to
numbers in `.env` and numbers Dhadkan has alerted. Keep it to your own factory's alerts.

Other providers are coded and tested with fakes, but have not sent a real message:

| provider | keys in `.env` | note |
|---|---|---|
| Meta WhatsApp Cloud API | `WA_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_APP_SECRET`, `WA_VERIFY_TOKEN` | needs business verification and approved templates (docs/WHATSAPP_TEMPLATES.md) |
| Twilio WhatsApp Sandbox | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WA_FROM`, `OWNER_PHONE` | the phone first sends the sandbox join code |
| Twilio SMS (fallback) | `TWILIO_SMS_FROM` | used when WhatsApp fails |

With no provider, every message is built, logged and shown as **dry run**. Reply webhooks check their
signature (`/webhooks/whatsapp` for Meta, `/webhooks/twilio`, `/webhooks/waweb` for the built-in link).

**Optional: a Lyzr Agent Studio agent writes the alerts.** It is off unless `LYZR_API_KEY` is set in `.env`.
Then `make lyzr-setup` creates the "Dhadkan Alert Writer" agent and saves `LYZR_AGENT_ID`. Dhadkan still
fetches every fact itself, and a message with a ₹ figure or number no tool returned is refused and falls back
to the `faults.yaml` template. `DHADKAN_WA_ENGINE=claude|lyzr|template` forces one engine.

**Languages.** Owner messages go out in 31: all 22 languages of the Eighth Schedule (Assamese, Bengali,
Bodo, Dogri, Gujarati, Hindi, Kannada, Kashmiri, Konkani, Maithili, Malayalam, Manipuri, Marathi, Nepali,
Odia, Punjabi, Sanskrit, Santali, Sindhi, Tamil, Telugu, Urdu), English and Hinglish, and seven more regional
languages (Bhojpuri, Rajasthani, Chhattisgarhi, Haryanvi, Tulu, Khasi, Mizo). Everything beyond Hindi,
Marathi, Gujarati, English and Hinglish lives in `server/regional_langs.yaml` as **draft translations waiting
for a native speaker's review**. Seven (Tamil to Odia) and Urdu are complete; Assamese and Nepali carry the
fault text too; the rest carry the alert frame (wording, buttons, reply words) and take the fault names from
the language their owners most often also read (Hindi, Marathi, Bengali, Urdu, Kannada or English).

**Voice notes, both ways.** Each alert can go with a voice note read by AI4Bharat's Indic Parler-TTS on the
laptop (29 of 31 languages; Khasi and Mizo text only; [docs/VOICE_NOTES.md](docs/VOICE_NOTES.md)). An owner who
does not read or type answers with a voice note ("haan, kal bulao"): IndicConformer turns it into text, simple
rules read what they want, and Dhadkan says back what it heard and books only after a yes. A voice note never
books a paid visit on its own ([docs/VOICE_REPLIES.md](docs/VOICE_REPLIES.md)).

What the owner receives (Hindi, from `server/faults.yaml`, not from a language model):

> बंद करने का सोचिए · लूम 1 – मोटर का बेयरिंग घिस रहा है। 2 दिन से आवाज़ बढ़ रही है। अभी ठीक हो सकता है:
> बेयरिंग 6205 (पुराने जैसा नंबर), ~₹315-680, 1-2 घंटा। 1.5 दिन से ज़्यादा चलाया तो मोटर जल सकती है
> (~₹2,000)। जवाब दें: 1 = मिस्त्री बुलाओ, 2 = बाद में, 3 = पूरी जानकारी। (अनुमानित दाम और वारंटी, डीलर से पक्का करें।)

*(English: "Consider stopping it · Loom 1 – The ball bearing in the motor is wearing out … Reply 1 = send
mechanic, 2 = later, 3 = details. (Typical prices and warranty, confirm with dealer.)" "Consider stopping
it" is advice: **Dhadkan never stops a machine**, and only a reply of **1** books the mechanic.)*

## The factory screen

The home screen ([web/src/scene/](web/src/scene/), [web/src/ui/](web/src/ui/)) has three parts: **Needs attention**
on the left, the 3D factory in the middle, and the machine's panel on the right when you click one.

![Three sheds with their machines; Loom 4 in alarm, with the mechanic's visit on the road below](docs/twin/floor.jpg)

- **Top bar.** How many machines are normal, on watch, on alert or still learning, the ₹ at risk in the next
  2 days, and the mechanic's next stop. Five buttons: **Record with phone**, **Ask**, **Demo mode**, **System** (log,
  scores, operator controls, help) and **Guide**.
- **Needs attention.** Machines grouped as Alert, Watch, Stopped or no signal, Normal and Learning. The last two
  stay folded.
- **The factory.** Three sheds with their machines running. Pulleys, belts and the loom's shuttle move at
  the type's **assumed** nameplate speed and stop when the backend says a machine stopped; each machine shakes
  with its live anomaly score. Around them is the **demo plant**: transformer, distribution panel,
  compressor, water tank, grain intake and dispatch, linked by power cables, air and water pipes and product
  lanes. The screen labels it "demo layout".
- **The machine's panel.** One sentence on how it is, three numbers (times its alarm level, time left, ₹ at risk),
  and the owner's Haan / Nahi card (the same path as a WhatsApp reply). Below that, four tabs: **Now** (live sound and
  what changed in it), **Repair** (diagnosis, fix now against wait in ₹, warranty and insurance), **History** (its
  past readings and trend) and **Details**.
- **Connections.** The power, air, water and product lines. Select a machine and the lines its stop would travel turn
  orange, the machines it would stop are tagged, and a card gives the ₹ of its breakdown plus idle wages
  downstream (from `costs.json`; [server/plant.py](server/plant.py), `GET /api/plant`).
- **Look inside** (or double-click a machine): the machine opened up, the part the diagnosis names coloured,
  a pull-apart slider, live sound, what a stop would cost, and the repair loop so far (heard → owner told →
  owner said 1 → mechanic job → verified by sound).
- **How it works.** An 8-step guided walk. It moves the camera and never sends anything.
- **On a phone or tablet:** any phone from 320 px wide, upright or sideways. The same five buttons (Record, Ask,
  Demo, System, Guide), a List / 3D switch, and in 3D the panel opens as a bottom sheet.

| Connections | Look inside | On a phone |
|---|---|---|
| ![Connections view of one shed: power, air, water and product lines](docs/twin/connections.jpg) | ![Look inside view of Loom 4, its motor bearings marked](docs/twin/inside.jpg) | <img src="docs/screenshots/readme/phone-list.png" alt="The phone layout: Loom 4 on alert, with the owner's Haan / Nahi card" width="240"> |

Other screens on the same server:

| URL | what it shows |
|---|---|
| `/?view=machine&m=A-G1` | one machine close up (the machine twin) |
| `/?view=cc` | command centre: all machines, agents, jobs, parts, the planner's trace |
| `/?view=owner&f=A&lang=hi` | the owner's phone screen in Hindi, with **Claim help** |
| `/?view=mechanic&f=A` | the mechanic's phone screen |
| `/?view=mill` | the flour-mill story, step by step (`make serve` first) |
| `/?view=record` | the live recorder: a phone or laptop mic feeds a real machine |
| `/record` | the owner's 10-second phone check (below); `/record/stickers` prints a QR per machine |

## No hardware: the owner's phone is the sensor

A shed with no sensor node can still use Dhadkan. Print a sticker per machine (`/record/stickers`), stick it
on the machine, and the owner scans it, puts the phone on the motor and taps **Check (10 seconds)**.

* The first 3 checks are that machine's normal, learned from that phone's microphone (browser echo
  cancellation, noise suppression and auto gain are off). After that each check is scored against it through
  the same detectors, health rule and planner as every other reading, and labelled **LIVE (phone)**.
* **One flagged check is never "sounds off".** The phone moves a little between checks and the shed's noise
  changes, so the owner is told "not sure yet: lift the phone, put it back on the same spot, check once more".
  Only when that second check is flagged too does Dhadkan say "sounds off". A change that is the same in every
  band (phone further away, louder shed) is named as such. While learning, the owner lifts and re-places the
  phone between checks, so small position changes are part of the normal ([docs/NOISE.md](docs/NOISE.md)).
* Before uploading, the page refuses a check where the phone moved, the sound clipped or nothing was heard.
  Checks made offline wait on the phone and are sent when it is back online.
* When the planner is unsure it asks for a fresh recording (`request_rerecord`); with `PUBLIC_BASE_URL` set
  the message carries the machine's check link, and the check's score lifts the hold on the visit question.
* Once a day (`DHADKAN_REMINDER_HOUR`, default 9) the owner gets one message listing the phone-checked
  machines that are flagged, with their links.
* **Accelerometer:** phone browsers report it at roughly 60 to 200 Hz (the page measures the real rate and
  stores it with each check). That is far too slow for bearing or gear tones, so it is only used to check the
  phone stayed still. **The score comes from the microphone.**
* A phone's microphone and motion sensor need HTTPS: run `.\dev.ps1 tunnel` (or `make tunnel`), open the
  https link it prints, and add `/record`. On the laptop itself `http://localhost:8600/record` works.
* **Measured on a real fan?** Not yet: `/record/trial` guides a test (3 learning checks, 5 healthy, 5 with a
  coin taped to one blade) and `.\dev.ps1 fan-trial` writes the counts to [docs/FAN_TRIAL.md](docs/FAN_TRIAL.md),
  which is blank until then. Plan and limits: [docs/PHONE_SENSOR_PLAN.md](docs/PHONE_SENSOR_PLAN.md).

## The agent: one case from alarm to verified repair

The first alarm on a machine opens its **case**. Every message after that carries the case's id: the owner's
alert, the owner's reply, chat about the machine, the mechanic's job, the repair and the check afterwards.

```
alarm ─► case opened ─► owner's WhatsApp alert (at once, from faults.yaml)
owner says yes (1, or by voice) ─► logged as the approval of the visit
   find mechanic ─► check parts ─► cost ─► book ─► job on the mechanic's WhatsApp (1 / 2 / 3)
   part needed ─► owner asked separately ("Reply 1 K7Q2"); only that reply orders it (demo dealer)
   mechanic: "raste mein" ─► photo ─► "ho gaya"
   verify by sound against the machine's first normal ─► signed repair record ─► line in the khata
mechanic goes quiet or says 2 ─► reminder, then the next mechanic; the owner is told
```

- **One planner** ([server/planner/](server/planner/)) handles every event: alarms, owner replies (WhatsApp,
  owner screen, command centre, chat), voice notes, mechanic replies and no-shows, parts out of stock, repair
  results, the network coming back and a daily tick. On each event, **Granite** (local, through Ollama) gets
  the case, the machine's history, the owner's preferences and the order book, and picks its tool calls
  (`machine_state`, `find_mechanics`, `propose_slots`, `check_parts`, `compare_options`, `triage`,
  `request_measurement`, `request_rerecord`, `ask_owner`, `book_job`, …). Without Ollama, or over its budget, the fixed plan runs instead.
- **Code decides what is allowed.** Every action goes through an approval gate and a hash-chained audit. Only
  the owner's own numbered reply approves anything that costs money. A reply with a ₹ amount, number or part
  number that no tool returned is rejected. No tool can stop, slow or switch a machine
  ([tests/test_guardrails.py](tests/test_guardrails.py)).
- **The trace** (event → reasoning → tool calls → approval → outcome, with the engine, tokens and ₹ of each
  step) is on the command centre's AI Agents page and on the machine's close-up view (`/?view=machine`).
- **Measured on Granite, live.** Run 6 of `make eval-agent LIVE=1` (IBM Granite 4.2 8B through Ollama, on a
  Mac) passed all 54 scenarios, played on the demo factory with demo readings: Granite decided 42 of 42, the guardrails caught 12 of 12 scripted misbehaviours,
  it re-planned 9 of 9 times, and no action got past the approval gate. Median turn 36 s, 95th percentile 85 s.
  Record: `docs/runs/planner_20261208T101449Z.json`, with the earlier live runs beside it.

![Planner trace for Loom 4's case: alarm, owner replied 1, part out of stock, mechanic replied, repair done, repair verified](docs/screenshots/agentic/a1-one-case.png)

*One case, start to end, with Ollama off: every step names its engine (template, code, rules).*

**Make it go wrong (Demo mode only).** Two buttons break a repair the owner has already said yes to: *mechanic says
no* and *part out of stock*. The repair plan under them shows what broke, every option left, what was ruled out and
why, the new choice with its reason, and who chose: **Granite** where it runs, the **fixed rules** where it does not
(the public website), or nobody when only one option is left. Granite picks from a list code made, code checks its
reasons against the same facts, and after 20 seconds the fixed rules choose. The owner's yes still covers another
mechanic at no more cost; another dealer needs a new yes. Mechanics, dealers and stock are demo data. Code:
[server/modules/replan.py](server/modules/replan.py).

**Curveballs (Demo mode only).** *More surprises* in the same panel: *machine stopped*, *sensor muted*, *owner says
wait* (and *resume*). Every button goes through the same path a real input takes
(`POST /api/demo/curveball/{kind}`, [server/curveballs.py](server/curveballs.py)). Code applies the re-plan first
and the trace says why (alarm held, owner asked to check the sensor, re-check later); the planner then takes its own
turn. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Demo mode curveballs and the re-planned trace](docs/screenshots/agentic/a2-curveballs.png)

Code: [server/modules/repair.py](server/modules/repair.py) (the repair loop, khata),
[server/maint/agent.py](server/maint/agent.py) (the case, the gate), [server/owner_agent.py](server/owner_agent.py)
(the owner's chat agent). `DHADKAN_REPAIR_LOOP=0` goes back to a plain job message.

Also built: owner onboarding on WhatsApp ("Namaste", [server/onboard.py](server/onboard.py)), quiet hours and
power-cut aware timing, a daily digest for watch-level alerts, signed (Ed25519) repair records and a machine
health passport, signed device readings (`make device-key`, per-device HMAC keys), and the ESP32 vibration
node sketch in `hardware/` (not yet tested on hardware).

## Ask Dhadkan: a chat that answers from evidence

![Ask Dhadkan beside the factory](docs/screenshots/ask/desktop.png)

Press **Ask** (or A), or type on a machine's panel or on WhatsApp: "Loom 4 laal kyun hai?", "can I run it till Friday?",
"லூம் 4 சரி செய்ய எவ்வளவு செலவாகும்?". Type it or say it, in any of the 31 languages; the answer comes back in that
language, in writing and read aloud. On WhatsApp a plain message or a voice note is enough, no number to press.

- Answers about a machine are worked out by code from its own readings. General answers come from 71 checked cards. Each
  answer opens to show what it rests on, and a figure that is not in that evidence stops the reply.
- When it is not sure what was asked, it says so and offers "Did you mean ...?" buttons.
- **Measured once on 115 new questions: 103 right, 9 "not sure" (8 with the right button shown), 3 wrong.** We wrote the
  questions ourselves; no owner has used it yet. That is for English, Hindi, Hinglish and Marathi.
- **In the other 27 languages, measured once on 164 new questions: 124 right, 36 "not sure" (32 with the right button
  shown), 4 wrong.** Their words and answers are drafts that no native speaker has read. A few answers come in the nearest
  language (Bhojpuri: Hindi).
- **Spoken as voice notes, 166 new questions in 28 languages: 134 right, 26 "not sure", 6 wrong.** A computer voice read
  them in a quiet test on a Mac; no real owner's voice has been tried. Sindhi voice notes are not understood yet.
- Listening and the natural voice need the models on the owner's computer (29 languages; Khasi and Mizo have no voice). The
  free website uses the browser's microphone and voice, and cannot hear WhatsApp voice notes without a speech key.
- It is read-only: it cannot book, order, approve or stop anything.
- It runs without a cloud AI: a small sentence transformer and a classifier, 45 MB, 0.1 s per question. Granite, where it
  runs, answers other questions from the notes, with a source for every sentence; that part is not tested live yet.

How it works, all five test sets and the limits: [docs/ASK.md](docs/ASK.md).

## How detection works

```mermaid
flowchart LR
  subgraph Factory["Factory (phone / edge, offline-first)"]
    MIC["Microphone<br/>10 s clip"] --> AE["Per-machine score<br/>vs its own normal<br/>(DCASE 2020 / MIMII)"]
    VIB["Vibration sensor<br/>(optional)"] --> FT["Fault-type classifier<br/>trained on CWRU labels"]
  end
  AE --> TREND["Trend → time to maintenance threshold (a range)<br/>calibrated on NASA IMS run-to-failure"]
  FT -->|"inner race / outer race / ball"| CARD
  OWNER["Owner's word<br/>'khat-khat', voice note"] --> CARD
  TREND --> SEV["Severity<br/>Watch · Repair soon · Stop now · Replace"]
  SEV --> CARD["Diagnosis card<br/>server/faults.yaml<br/>part, ₹, labour, warranty, cost of waiting"]
  CARD --> AGENT["Case + planner<br/>(Granite, local)"]
  AGENT --> WA["WhatsApp in the owner's language<br/>queued when offline"]
  WA -->|"reply 1"| AGENT
  AGENT -.->|"never"| STOP["✗ stop the machine"]
```

1. **Listen.** Each machine learns its own normal. Its score is measured against its own alarm level
   (1.0 = alarm). The models never see a fault in training. On the test data, the machine's own loudness
   (RMS) beat our autoencoder on most units, so loudness is the alarm detector for sound; the autoencoder is
   kept and reported. A second opinion, a healthy/faulty ensemble trained on other machines, gives the
   verdict the agent reads (AUC 82.7% on 12 unseen machines). An **operating-state gate** keeps a machine that
   is merely running slower or unloaded (6-20 dB quieter) from being scored against its loaded normal, and a
   machine that is off is never scored.
2. **Blame the right machine.** Every sensor also hears the machines next door. When one sensor hears a change,
   Dhadkan looks for the same change at every other sensor in the shed. A sound is strongest next to the machine
   that makes it, so **the loudest copy wins**. If every sensor changed together, it is the shed (a generator, open
   doors), and no machine is blamed ([edge/attribute.py](edge/attribute.py), [docs/NOISE.md](docs/NOISE.md)).
3. **Trend.** The recent trend is projected to the maintenance threshold, set from where real bearings
   reached failure on NASA IMS. The output is a severity band and a range of days, or no estimate when the
   trend is not significant. It is never a failure date.
4. **Name it.** With a vibration sensor, a random forest trained only on CWRU's labelled bearing faults says
   inner race, outer race or ball. Without one, the owner's word for the sound picks the fault. The card says
   which source named it.
5. **Diagnose.** `server/faults.yaml` covers seven faults (bearing wear, misalignment, imbalance, belt slip,
   cavitation, motor winding, looseness), each with a plain explanation, the part, a cited ₹ range, labour,
   misuse causes and what voids the warranty.
6. **Tell the owner and fix it.** The case opens, the owner gets the WhatsApp alert, and the agent takes over
   from the owner's 1. With no network, alerts queue and go out when it returns.

## Warranty and insurance: "can I claim this repair?"

Owners often pay for repairs their warranty or insurance would have covered, because the papers sit in a
drawer. Dhadkan keeps each machine's papers and checks them on every alert
([server/coverage.py](server/coverage.py)).

- **Upload once** in the machine panel (PDF, photo or text), or send a photo of the paper on WhatsApp.
- **Read:** offline, a rule reader handles text and text PDFs. With `ANTHROPIC_API_KEY` set and the owner's
  yes on WhatsApp, Claude reads photos and scanned PDFs into fields, each with an exact quote from the paper.
- **Decide in code**, not by a model: dates against validity, then the paper's own covers and exclusions
  (a specific exclusion beats a specific cover, which beats a general exclusion). Defect-only cover is "ask
  the company", and a repair below the policy's deductible is flagged.
- **Tell the owner** in one extra line of the alert, and **reply 4** (or **Claim help** on the owner screen)
  gives the steps and a short claim letter with the sound evidence.

The sample papers in [data/sample_docs/](data/sample_docs/) are made up and say so. "Likely claimable" is
advice; the line always tells the owner to confirm with the company.

<img src="docs/screenshots/readme/papers.png" alt="Warranty and insurance in the Repair tab: likely claimable, with the WhatsApp text in Hindi and the three sample papers" width="380">

## Rebuild the results

```bash
make data        # real data: DCASE 2020 Task 2, NASA IMS, CWRU, MIMII DUE gearbox
make train       # anomaly models, CWRU fault classifier, IMS calibration, docs/RESULTS.md
make results     # regenerate docs/RESULTS.md and the table below from docs/runs/
make eval-agent  # the planner's 54 scenarios on a scripted policy; LIVE=1 runs them on Granite
make false-alarms # how often a healthy machine would be flagged, and the faults caught (docs/FALSE_ALARMS.md)
make noise-test  # false alarms with shed noise and loud bursts mixed in (docs/NOISE.md)
make which-machine # which machine gets blamed when 7 real recordings play as one shed (docs/NOISE.md)
make compressor  # the live check on 9.4 hours of a real air compressor (docs/COMPRESSOR.md)
make bench       # the DCASE 2020 benchmark model, official scoring (docs/BENCHMARK.md; needs PyTorch)
make mill        # the flour-mill story headless
```

Trained models and evaluation records are committed, so you only need these to reproduce the numbers.

## Results

Full tables, failure cases and the DCASE baseline comparison are in [docs/RESULTS.md](docs/RESULTS.md).
The summary below is written by `python -m edge.results` from the records in `docs/runs/`.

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

How to read this honestly:

- **Sound alone is weak per machine.** The table's four sound rows are our autoencoder, which is below the DCASE
  baseline. The loudness check the live app uses is about level with it (mean AUC 76.0 against 75.5 on the
  evaluation machines). The benchmark model scores 94.8 on machines it has trained on and 79.0 on new ones
  ([docs/BENCHMARK.md](docs/BENCHMARK.md)). The second-opinion ensemble reaches 82.7% on unseen machines, and it
  learned from recorded faults, which the DCASE rules do not allow
  ([docs/DATA_MORE_RESULTS.md](docs/DATA_MORE_RESULTS.md)).
- **Early warning is a day or two, measured on vibration.** With the strict rule the 4 IMS failures were
  flagged 0.5-4.9 days before the end, and the never-failed bearings on the same shaft stayed quiet. Only
  vibration has run-to-failure data, so there is no measured lead time for sound.
- **Fault type works on vibration, not on phone audio**, and fails on a CWRU fault size it never saw.

## What doesn't work yet

- **No field data.** No recordings from a real shed and no owner or mechanic interviews yet.
  `scripts/score_recording.py` and docs/FIELD_NOTES.md are ready for the first visit.
- **The loud shed was mixed on a computer.** The machine sounds are real recordings; the shed around them, its noise
  and how well each phone is shielded from the next machine are our assumptions. The real test is three phones on three
  real machines, and it has not been done ([docs/NOISE.md](docs/NOISE.md)). With a phone far from its machine, a
  healthy neighbour is still blamed about 25% of the time.
- **On a compressor the live check is no better than guessing.** On 9.4 hours of a real one it caught 5 of 21 unhealthy
  recordings. We tried adding a tone check; it caught more but also alarmed on more healthy machines, so it is not in
  the app ([docs/COMPRESSOR.md](docs/COMPRESSOR.md)).
- **Very small loudness changes can set off the alarm.** On 15 newer sets of real recordings (DCASE 2022) it alarmed
  on 24% of healthy days, and on 39% when speed, load or background had changed. One fan was only 0.7 dB quieter.
- **Quiet faults are often missed.** The live loudness check caught 22% of the recorded faults over 3 readings in
  the 7-machine shed test when they were not made louder.
- **The contact sensor is designed, not built** (`hardware/esp32_contact/`).
- **The phone check has not been measured on a real machine.** docs/FAN_TRIAL.md is blank until the fan
  trial is run; its normal comes from only 3 checks, and the phone's accelerometer is too slow to score.
- **The repair loop has only run in Demo mode, with demo mechanics and dealers.** An order is recorded, never sent to a shop. In Demo mode the repair is "verified" against
  the healthy start of the same NASA IMS run, and the signed record says it was not a real repair.
- **Granite has one full live pass, on one Mac.** Run 6 passed 54 of 54, but some of its Gujarati, Marathi and
  Hinglish replies read badly. Since then, garbled replies are replaced by a checked template; the live run has not
  been repeated with that change. Granite's diagnosis (`server/understand.py`) is not evaluated on CWRU yet.
- **On sound, half the faulty days are missed.** On the 12 unseen machines the live app flags 0.4% of healthy days and
  catches 49.5% of faulty ones. If changes under 1 dB did not count, it would catch 20%. Lab recordings are steady to
  about 0.1 dB; a phone in a shed is not. A better detector, not a stricter rule, is what would lift both.
- **The strongest sound model is not in the live app.** It scores 94.8 on machines it trained on, but 79.0 on new
  ones, and at a real alarm level the simpler loudness check does better there. Getting both is open work.
- **WhatsApp has been used through the built-in link only**, on one Mac. It is unofficial; Meta and Twilio are
  coded and tested with fakes. Meta templates still need approval.
- **DCASE training subset.** Bandwidth limited training to the first 100 normal clips per machine ID (about a
  tenth of the official train split). Evaluation uses the full official test split.
- **Time to threshold is rough**: errors of a week or more on NASA IMS, and the 80% range holds the truth
  57-89% of the time (RESULTS.md 3b).
- **Prices** in `faults.yaml` are typical listed prices from cited Indian sources (accessed 2026-11-16), not
  quotes. Labour hours have no published source. Downtime cost and output per hour are assumptions a factory
  replaces with its own.
- **26 of the 31 languages are drafts** awaiting a native speaker; 16 of them borrow the fault names from
  a fallback language, and Manipuri and Santali need a Meitei Mayek / Ol Chiki font on the phone. Spoken alerts exist; only the languages
  in `docs/runs/tts_*.json` were evaluated, on a laptop.
- **The chat has not met a real owner.** Its test questions were written by us. Only its English was not translated; no
  native speaker has read the other 30 languages, and its Granite step has only run with stand-in replies ([docs/ASK.md](docs/ASK.md)).
- **No Android app.** The `.tflite` is exported and timed on a laptop CPU; phone speed and battery are not
  measured. The ESP32 node is written and signs its readings, but is untested on hardware, and its 1 kHz
  sampling cannot feed the CWRU classifier.
- **Stopped and no-signal states in the 3D factory are demo controls** (buttons in the panel's Details tab).
  Frame rate was measured on one Mac only.
- **Cloud calls that are opt-in:** with `ANTHROPIC_API_KEY` set, the alert writer (`server/wa_agent.py`) sends
  alert facts to Claude, and Claude reads photos of papers after the owner agrees. With `LYZR_API_KEY`, Lyzr
  writes the alerts. Without these keys nothing leaves the computer except WhatsApp messages.

## What is in here

```
data/     real.py (DCASE 2020, NASA IMS, CWRU), download.py (MIMII DUE), presets.yaml, sim/ (demo plant, costs, cluster)
edge/     features, autoencoder + TFLite, train.py, adapt.py, confirm.py (no false alarms), attribute.py (which
          machine), noise_mix.py (noise test), idclf.py (DCASE benchmark model), listen_eval.py (RMS baseline),
          faulttype.py (CWRU), ims.py (run-to-failure + demo pack), results.py
server/   app.py, faults.yaml + diagnosis.py, owner_alerts.py, notify/ (WhatsApp, SMS, queue), maint/ (cases, approval
          gate, fixed plan), planner/ (events, Granite planner, tools, grounding, Guardian, evaluate), modules/ (repair
          loop, khata), coverage.py (papers), plant.py, prove.py, onboard.py, factory/flow.py, wa_agent.py, ask/ (the chat)
web/      React + Vite + react-three-fiber: the factory screen (src/scene), machine panel, command centre, owner and
          mechanic phones, Demo mode, the live recorder
tools/    wa-web (the built-in WhatsApp link), demo_gif.py, sim_device.py, lyzr_agent.py
hardware/ esp32_vibration (untested on hardware)
docs/     RESULTS.md (generated), ASK.md, NOISE.md, FALSE_ALARMS.md, COMPRESSOR.md, BENCHMARK.md, ARCHITECTURE.md, DEMO_AGENT.md, DEMO_WHATSAPP.md, DEMO_LIVE.md, JUDGES.md,
          FIELD_NOTES.md, runs/ (every evaluation record cited anywhere)
tests/    pytest
```

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/JUDGES.md](docs/JUDGES.md) and
[SUBMISSION.md](SUBMISSION.md).

## Data credits

- DCASE 2020 Task 2 development dataset (MIMII and ToyADMOS subsets), Koizumi et al., Purohit et al.:
  https://zenodo.org/records/3678171 (CC BY-NC-SA 4.0, non-commercial). Baseline numbers from
  https://dcase.community/challenge2020/task-unsupervised-detection-of-anomalous-sounds
- MIMII DUE (DCASE 2021 Task 2 dev), Tanabe et al.: https://zenodo.org/records/4740355 (CC BY-SA 4.0)
- NASA IMS bearing dataset: J. Lee, H. Qiu, G. Yu, J. Lin, Rexnord Technical Services, IMS,
  University of Cincinnati; NASA Prognostics Data Repository.
- CWRU Bearing Data Center, Case Western Reserve University: https://engineering.case.edu/bearingdatacenter
- Price and warranty sources: listed per entry in `server/faults.yaml`.

The clips in `docs/media/` are unmodified channel-0 extracts from MIMII (CC BY-SA 4.0).

## References

1. H. Purohit, R. Tanabe, K. Ichige, T. Endo, Y. Nikaido, K. Suefusa, Y. Kawaguchi. *MIMII Dataset: Sound
   Dataset for Malfunctioning Industrial Machine Investigation and Inspection.* DCASE 2019 Workshop.
   [arXiv:1909.09347](https://arxiv.org/abs/1909.09347)
2. Y. Koizumi, Y. Kawaguchi, K. Imoto, et al. *Description and Discussion on DCASE2020 Challenge Task2:
   Unsupervised Anomalous Sound Detection for Machine Condition Monitoring.* DCASE 2020 Workshop.
   [arXiv:2006.05822](https://arxiv.org/abs/2006.05822)
3. W. A. Smith, R. B. Randall. *Rolling element bearing diagnostics using the Case Western Reserve University
   data: A benchmark study.* Mechanical Systems and Signal Processing 64-65, 2015.
4. H. Qiu, J. Lee, J. Lin, G. Yu. *Wavelet filter-based weak signature detection method and its application on
   rolling element bearing prognostics.* Journal of Sound and Vibration 289, 2006. (NASA IMS data)
5. P. Nectoux, R. Gouriveau, K. Medjaher, et al. *PRONOSTIA: An experimental platform for bearings accelerated
   degradation tests.* IEEE International Conference on Prognostics and Health Management, Denver, 2012.
   [HAL](https://hal.archives-ouvertes.fr/hal-00719503/) (FEMTO-ST bearings)
6. B. Wang, Y. Lei, N. Li, N. Li. *A Hybrid Prognostics Approach for Estimating Remaining Useful Life of Rolling
   Element Bearings.* IEEE Transactions on Reliability 69(1), 401-412, 2020 (online 2018).
   doi:10.1109/TR.2018.2882682 (XJTU-SY bearings)
7. F. T. Liu, K. M. Ting, Z.-H. Zhou. *Isolation Forest.* IEEE International Conference on Data Mining (ICDM),
   2008.
8. T. Javed, J. Nawale, E. George, et al. *IndicVoices: Towards building an Inclusive Multilingual Speech
   Dataset for Indian Languages.* Findings of ACL 2024, 10740-10782.
   [ACL Anthology](https://aclanthology.org/2024.findings-acl.639) (the data behind IndicConformer)
9. D. Lyth, S. King. *Natural language guidance of high-fidelity text-to-speech with synthetic annotations.*
   2024. [arXiv:2402.01912](https://arxiv.org/abs/2402.01912) (Parler-TTS)
