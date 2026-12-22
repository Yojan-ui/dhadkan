# Dhadkan: Tech4Bharat submission

Problem statement 4.3: machine failure prediction for small factories.

## What to submit

- **Repository:** https://github.com/Yojan-ui/dhadkan (branch `main`)
- **Pitch deck:** `Dhadkan_Tech4Bharat.pptx` (the Tech4Bharat deck, 12 slides)
- **Screenshot:** `docs/screenshots/readme/demo-alarm.jpg` (Demo mode, Loom 4 at its alarm, Hindi card)
- **Architecture diagram:** README → Architecture
- **Demo video / GIF:** `docs/media/demo.gif` is from an older screen; re-record with `python -m tools.demo_gif` before submitting

## One-line pitch

Dhadkan learns what each machine is like when healthy, notices when it moves away from that normal, tells
the owner on WhatsApp in their own language, books the repair only after the owner says yes, and checks
that the repair worked.

## How to run

```bash
npm run setup     # first time only: Python venv + web app
cp .env.example .env   # optional: WhatsApp (built-in link: WA_WEB_TOKEN, OWNER_PHONE), DHADKAN_DEVICE_KEYS
npm run demo      # backend + web app; the NASA IMS bearing failure replays as Loom 4
```

Set `DHADKAN_DRY_RUN=1` in `.env` to rehearse without sending real WhatsApp messages.

## Features

- Real run-to-failure data: the NASA IMS bearing failure replays as a loom motor, the fault grows live.
- Measured, not promised: on 36 real run-to-failure bearings the strict alarm flagged all 4 NASA failures
  0.5-4.9 days before the end while the healthy bearings on the same shaft stayed quiet (0.2-3.7% of
  readings); on 12 machines no model ever heard, the healthy/faulty ensemble scores AUC 82.7% (62% caught at
  9% false alarms). No field recordings yet. Numbers: `docs/DATA_MORE_RESULTS.md`, `docs/BEARING_FALSE_ALARMS.md`.
- Blames the right machine: when one sensor hears a change, every other sensor in the shed is checked for the same
  change and the loudest copy wins. With 7 real machine recordings mixed on a computer into one shed, a loud fault was put on the
  right machine 99.8% of the time, and a healthy neighbour was also blamed 6.5% of the time (was 30.2%). Not
  tested in a real shed yet (`docs/NOISE.md`).
- Operating-state gate: a machine that is off, or running slower or unloaded, is not scored against its
  loaded normal, so a speed change is not an alarm.
- Signed device readings: each sensor signs what it posts; unsigned or replayed posts are refused.
- Digital twin and command centre dashboards (main factory screen, plus `?view=cc`, `?view=owner`, `?view=mechanic`).
- Diagnosis from sound: fault name, severity band, time to the maintenance threshold (with its range), part number
  and cost in rupees from `server/faults.yaml`.
- One planner (`server/planner`) for every alarm, owner reply, voice note and mechanic reply: local IBM Granite
  through Ollama, the fixed rules plan when Ollama is not answering; one trace names the engine of every step.
- WhatsApp alerts in 31 owner languages, all 22 of the Eighth Schedule (26 of them drafts awaiting native review); owner replies 1 / 2 / 3.
  The demo sends through the built-in WhatsApp Web link (`tools/wa-web`); Meta Cloud API and Twilio are coded.
- Anything that costs money waits for the owner's "1 = Haan". No tool can stop a machine.
- Command centre maintenance agent on WhatsApp: booking question with a ref, rate-capped, only `.env` numbers.
- 1,550 automated tests: 1,532 Python + 18 web (`make test`, 22 Dec 2026; in the cloud, 19 Python tests skip without the downloaded recordings).

## Demo steps (about 3 minutes)

1. Run `npm run demo` and open the web app it prints.
2. Show the factory floor: all machines teal (healthy).
3. Watch Loom 4 turn amber, then red as the real bearing fault grows.
4. Show the agent's steps: diagnosis, part, cost in rupees, ask owner.
5. Show the WhatsApp alert arriving on the owner's phone in Hindi.
6. Reply `1` on WhatsApp: the mechanic is booked; the Messages timeline in the command centre updates.
7. Close on the verify step: the sound after repair is compared with the healthy baseline.
