# The repair agent, end to end (Demo mode + your WhatsApp)

What a judge sees: a real bearing failure (NASA IMS) is caught, the owner gets a WhatsApp alert in their language,
replies **1**, and from then on Dhadkan runs the repair by itself: it books the mechanic, asks before buying the
part, chases a mechanic who goes quiet, checks the repair worked, signs the record and writes it in the machine's
khata. The owner only ever answers with numbers. Dhadkan never stops a machine.

```
alert ──owner "1"──► case opened, the "1" logged as the approval of the visit (server/maint/agent.adopt)
   recall ► find mechanic ► check parts ► cost ► book ──► job on the mechanic's WhatsApp (1 / 2 / 3)
   ask_parts ──► owner: "part 6205 from <dealer> (mock), ₹…  Reply 1 K7Q2"  (only that reply orders; MOCK dealer)
   mechanic: 1 ► "raste mein 20 min" (owner told) ► photo of the old part ► "ho gaya: …"
   verify ► signed repair record ► khata line ► owner: "back to its original normal. Saved in the khata"
   quiet mechanic: one reminder at half the reply window; no answer at all ► next mechanic, owner told
   mechanic says 2 ► next mechanic, owner told (their yes still covers a visit that costs no more)
```

Code: [server/modules/repair.py](../server/modules/repair.py) (the loop, parts question, khata, reminders),
[server/maint/agent.py](../server/maint/agent.py) (`adopt`, `PLAN_ALERT`, the gate),
[server/modules/text/repair.yaml](../server/modules/text/repair.yaml) (every owner message, 12 languages).
Tests: [tests/test_repair_loop.py](../tests/test_repair_loop.py).

## On the Mac (built-in WhatsApp link, one phone for the owner)

You need a second WhatsApp number for the owner's side (a WhatsApp message to your own linked number makes no
notification). The mechanic needs no phone: it is a demo phone on the screen.

1. In `/Users/yashas/dhadkan/.env` (keep what is there), add:

   ```
   WHATSAPP_PROVIDER=web
   DHADKAN_DEMO_MECHANIC=1
   DHADKAN_MECHANIC_REPLY_HOURS=0.1
   ```

   `0.1` hours means the mechanic is reminded after 3 minutes and replaced after 6. Leave `DHADKAN_MECHANIC_A`
   empty, or the job goes to that real number.

2. Terminal 1: `make wa-web` (scan the QR once if asked).
3. Terminal 2: `make demo-ims` (or `npm run demo`).
4. Browser tab 1: http://127.0.0.1:8600/?view=cluster → **Demo mode** → the owner's number (+91 …) and a language.
5. Browser tab 2: http://127.0.0.1:8600/?view=phones → factory **A**. The mechanic's phone is on the right.
6. When the alert arrives on the owner's phone, reply **1**. Within a second:
   - the owner's phone gets "booked … today" and the parts question with a 4-letter code;
   - the mechanic's screen phone gets the job.
7. Owner's phone: **1 CODE** (the code from the message) → "ordered … MOCK".
8. Mechanic (screen): **1**, then **raste mein 20 min** (the owner's phone gets "on the way"), then the photo button
   (any picture), then **ho gaya: bearing badla**.
9. The owner's phone: "after the repair: back to its original normal … saved in the khata". Send **khata**.

To show the re-plan instead: at step 8 tap **2** on the mechanic's phone: the next mechanic gets the job and the owner
is told. To show the reminder: don't answer as the mechanic for 3 minutes.

The trail of every step (who decided what, when): `http://127.0.0.1:8600/api/repair-loop/cases`, then
`/api/repair-loop/cases/A-G1%231` (the `#` written as `%23`). The khata: `/api/repair-loop/khata`.

## Without any phone

```
DHADKAN_DRY_RUN=1 make demo-ims
```

Both sides are on `?view=phones`; play the owner there too (Demo mode needs no number in a dry run).

## What is real and what is not

| real | DEMO / MOCK / SIMULATED |
|---|---|
| the NASA IMS bearing failure and its alarm; the classifier naming the fault | mechanics (data/demo/technicians.json) |
| the owner's replies and the approvals they create (hash-chained audit) | the dealer and the order (data/sim/parts_mock.json): recorded, never sent |
| prices: faults.yaml typical ranges (cited, not quotes) | "after the repair" readings: the healthy start of the same IMS run |
| the signed record (Ed25519) | khata rows from Demo mode are labelled DEMO |

`DHADKAN_REPAIR_LOOP=0` turns the loop off: the owner's 1 then only texts the mechanic the job, as before.

## A 90-second judge script (the factory floor)

Run it on a dry-run server (`DHADKAN_DRY_RUN=1 make demo-ims`, open `/?view=floor`), or with your own
WhatsApp linked if a judge wants the real message. Nothing on the floor can stop or control a machine.

| time | do | say |
|---|---|---|
| 0:00 | Whole factory view | "Three small factories. The sound and vibration are real recordings; the buildings and how they are linked are a simulated layout, and the screen says so." |
| 0:10 | press 1 (shed A) | "A clip-on sensor on each machine; the gateway by the gate keeps an outbox, so a broken internet loses nothing." |
| 0:20 | D, or *Demo mode* → Start | "This replays a real bearing failure, NASA IMS test 2, on Loom 4. Each machine learned its own normal first: the ring fills toward its own alarm, not a generic limit." |
| 0:35 | when Loom 4 turns orange: click it, *Inside* | "The classifier names it: motor bearing wear, drive end. That bearing glows. The live strip is the score crossing its own alarm line." |
| 0:50 | *Back to floor*, *What if it stops?* (on Blower 1 or Flour mill 1) | "If this stops, the next machine runs out of work. ₹ alone and with what it stops, from costs.json, labelled as an estimate on a simulated layout." |
| 1:05 | show the phone (or `?view=phones`) | "The owner got one WhatsApp in Hindi. Reply 1." |
| 1:15 | back in *Inside* Loom 4 | "The loop: mechanic booked, part reserved at a MOCK dealer, repaired, verified by a new recording, khata entry. Each simulated step says so." |
| 1:25 | Whole factory view | "Caught early it is a planned repair, not a breakdown: the ₹ and hours saved are on the panel." |

No time to drive it? Press `?` then *How it works* (or W): the same story in eight steps, and Skip puts
everything back.

