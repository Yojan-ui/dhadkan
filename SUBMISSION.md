# Dhadkan: Tech4Bharat submission

Problem statement 4.3: machine failure prediction for small factories.

## What to submit

- **Repository:** https://github.com/Yojan-ui/dhadkan (branch `main`)
- **Pitch deck:** the `sih-deck` deck
- **Screenshot:** `docs/screenshots/submission/factory-screen.jpg`
- **Architecture diagrams:** README → "The agent: one brain, one case" and "How detection works"; more in docs/ARCHITECTURE.md
- **Demo video / GIF:** `docs/media/demo.gif` (60 seconds of demo mode)

## One-line pitch

Dhadkan uses a phone to hear machine failures coming, tells the owner on WhatsApp in their own
language, gets the right repair booked only after the owner says yes, and checks that the repair worked.

## How to run

```bash
npm run setup     # first time only: Python venv + web app
cp .env.example .env   # optional: WhatsApp (built-in link: WA_WEB_TOKEN, OWNER_PHONE), DHADKAN_DEVICE_KEYS
npm run demo      # backend + web app; the NASA IMS bearing failure replays as Loom 1
```

Set `DHADKAN_DRY_RUN=1` in `.env` to rehearse without sending real WhatsApp messages.

## Features

- Real run-to-failure data: the NASA IMS bearing failure replays as a loom motor, the fault grows live.
- Digital twin and command centre dashboards (main factory screen, plus `?view=cc`, `?view=owner`, `?view=mechanic`).
- Diagnosis from sound: fault name, severity band, time to the maintenance threshold (with its range), part number
  and cost in rupees from `server/faults.yaml`.
- One planner (`server/planner`) for every alarm, owner reply, voice note and mechanic reply: local IBM Granite
  through Ollama, the fixed rules plan when Ollama is not answering; one trace names the engine of every step.
- WhatsApp alerts in 12 owner languages (7 of them drafts awaiting native review); owner replies 1 / 2 / 3.
  The demo sends through the built-in WhatsApp Web link (`tools/wa-web`); Meta Cloud API and Twilio are coded.
- Anything that costs money waits for the owner's "1 = Haan". No tool can stop a machine.
- Command centre maintenance agent on WhatsApp: booking question with a ref, rate-capped, only `.env` numbers.
- 886 automated tests: 876 Python + 10 web (`make test`, 5 Dec 2026).

## Demo steps (about 3 minutes)

1. Run `npm run demo` and open the web app it prints.
2. Show the factory floor: all machines teal (healthy).
3. Watch Loom 1 turn amber, then red as the real bearing fault grows.
4. Show the agent's steps: diagnosis, part, cost in rupees, ask owner.
5. Show the WhatsApp alert arriving on the owner's phone in Hindi.
6. Reply `1` on WhatsApp: the mechanic is booked; the Messages timeline in the command centre updates.
7. Close on the verify step: the sound after repair is compared with the healthy baseline.
