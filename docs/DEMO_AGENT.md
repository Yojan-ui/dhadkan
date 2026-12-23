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
   dealer has run out ► the same part from another dealer, and a new question to the owner
```

Code: [server/modules/replan.py](../server/modules/replan.py) (choosing again when the plan breaks),
[server/modules/repair.py](../server/modules/repair.py) (the loop, parts question, khata, reminders),
[server/maint/agent.py](../server/maint/agent.py) (`adopt`, `PLAN_ALERT`, the gate),
[server/modules/text/repair.yaml](../server/modules/text/repair.yaml) (every owner message; languages without their own text use their fallback's).
Tests: [tests/test_repair_loop.py](../tests/test_repair_loop.py), [tests/test_replan.py](../tests/test_replan.py).

## On the Mac (built-in WhatsApp link, one phone for the owner)

You need a second WhatsApp number for the owner's side (a WhatsApp message to your own linked number makes no
notification). The mechanic needs no phone: it is a demo phone, answered from the Demo mode drawer.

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
5. Keep the Demo mode drawer open: the **Mechanic · DEMO PHONE** row appears there.
6. When the alert arrives on the owner's phone, reply **1**. Within a second:
   - the owner's phone gets "booked … today" and the parts question with a 4-letter code;
   - the mechanic's job shows in the drawer's Mechanic row.
7. Owner's phone: **1 CODE** (the code from the message) → "ordered … MOCK".
8. Drawer, Mechanic row: **1 · coming**, then **On the way** (the owner's phone gets "on the way"), then **Photo…**
   (any picture), then **Done** ("ho gaya: bearing badla").
9. The owner's phone: "after the repair: back to its original normal … saved in the khata". Send **khata**.

To show the reminder: don't answer as the mechanic for 3 minutes.

### Make it go wrong

After step 6 (the owner said 1), in the Demo mode drawer:

1. **Mechanic says no.** The plan shows "Ramesh says no", who else could come (Iqbal today, 9 km; Salim tomorrow,
   6.5 km), who was ruled out, the choice, its reason and who chose. The owner's phone gets the new name. The owner is
   not asked again: the visit costs no more.
2. Owner's phone: **1 CODE** to the parts question → "ordered (MOCK)".
3. **Part out of stock.** The order is cancelled, the plan shows which dealers are left and the choice. The owner's
   phone gets a new question with a new code, because the first yes was for the first dealer only.
4. Owner's phone: **1 NEWCODE** → ordered from the new dealer. Go on with step 8 above.

Press the buttons in this order for the fullest picture. With a visit today only one dealer has the part in time, so
the card says "nobody, only one option is left". With a visit tomorrow (Granite or a second no picked Salim) there are
two dealers to choose from.

Who chooses: IBM Granite when Ollama runs on this computer, the fixed rules otherwise. The card says which, and says so
when Granite was late (over `DHADKAN_REPLAN_WAIT_S`, 20 seconds) or gave a reason that is not true. Before a show,
`make llm-check` asks Granite both choices three times and prints the seconds each took.

The trail of every step (who decided what, when): `http://127.0.0.1:8600/api/repair-loop/cases`, then
`/api/repair-loop/cases/A-G1%231` (the `#` written as `%23`). The khata: `/api/repair-loop/khata`.

## Without any phone

```
DHADKAN_DRY_RUN=1 make demo-ims
```

Both are answered from the Demo mode drawer: the **Owner · DEMO PHONE** row shows what the owner can answer now, the
**Mechanic** row the mechanic's replies. Demo mode needs no number in a dry run.

## What is real and what is not

| real | DEMO / MOCK |
|---|---|
| the NASA IMS bearing failure and its alarm; the classifier naming the fault | mechanics (data/demo/technicians.json) |
| the owner's replies and the approvals they create (hash-chained audit) | the dealer and the order (data/sim/parts_mock.json): recorded, never sent |
| prices: faults.yaml typical ranges (cited, not quotes) | "after the repair" readings: the healthy start of the same IMS run |
| the signed record (Ed25519) | khata rows from Demo mode are labelled DEMO |

`DHADKAN_REPAIR_LOOP=0` turns the loop off: the owner's 1 then only texts the mechanic the job, as before.
