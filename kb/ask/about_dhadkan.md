---
title: About Dhadkan
faults: []
machines: [any]
sources:
  readme: {title: "Dhadkan README.md", url: "https://github.com/Yojan-ui/dhadkan/blob/main/README.md", accessed: "2026-12-22"}
---

## What Dhadkan does

Dhadkan listens to each machine in a small factory, notices when it starts to sound or shake differently from its own
normal, tells the owner on WhatsApp in their language, runs the repair once the owner says yes, and checks afterwards
that the machine is back to normal. It is built for powerlooms, flour mills and pump sets.

## It never stops a machine

Dhadkan never stops, slows or starts a machine. There is no code in it that can. "Consider stopping it" is advice;
the owner, or a person they trust on the floor, decides and does it.

## How it learns a machine's normal

Each machine is compared with its own normal, not with other machines. A newly installed machine only learns for
7 days and raises no alarm in that time. With the phone check, the first 3 checks are the machine's normal. The score
is measured against that machine's own alarm level: 1.0 means it has reached the alarm level.

## What the colours mean

Orange on black is a machine that needs attention. Machines are grouped as Alert, Watch, Stopped or no signal, Normal
and Learning. "12x its alarm level" means the score is 12 times the level at which this machine raises an alarm.

## Checking a machine with a phone

No hardware is needed. Press Record with phone, or scan the sticker on the machine, put the phone on the motor and
tap Check (10 seconds). The first 3 checks teach it the machine's normal. One flagged check is never called a
fault: the phone asks for a second check on the same spot, and only two flagged checks in a row say "sounds off".

## Sensors

Dhadkan works with a phone's microphone alone. A vibration sensor is optional: with one, it can also say which part of
the bearing is worn. The ESP32 vibration node in this project is written but has not been tested on hardware yet.

## How it names a fault

With a vibration sensor, a classifier trained on real labelled bearing faults names the bearing damage. Without one, the
owner's word for the sound ("khat-khat", "seeti") picks the most likely fault. When neither is there, Dhadkan says the
sound has changed and the fault is not named yet, and asks for a mechanic to look.

## Which faults and machines it covers

It has repair cards for seven faults: bearing wear, misalignment, imbalance, belt slip, cavitation, motor winding and
looseness. The factories on the screen have pumps, blowers, looms and a flour mill.

## The numbered replies

The owner answers in their own words, typed or as a voice note: a question, a yes to the mechanic, or not now. The
numbers are only shortcuts on an alert: 1 sends the mechanic, 2 means later, 3 gives the full details, and 4 helps with a
warranty or insurance claim. A question never books anything, and nothing is booked or bought without the owner's yes.

## Money and approvals

Only the owner's own reply approves anything that costs money. The visit and the spare part are asked separately, and
every approval is logged. The mechanics, dealers and part orders in this version are demo ones: an order is recorded and
never sent to a shop.

## Where the prices come from

Prices of parts and rewinding are typical listed prices from cited Indian sources, not quotes. Labour hours, downtime
cost and output per hour are assumptions that a factory replaces with its own numbers. Confirm the price with the dealer.

## After the repair

After a repair Dhadkan listens again and compares the machine with its own first normal. If it is back to normal, it
writes a signed repair record and a line in the machine's khata.

## Without internet

The listening, the scoring and the agent run on the factory's own computer. With no network, alerts wait in a queue and
go out when the network returns. WhatsApp itself needs internet.

## Languages and voice

Owner messages go out in 31 languages: all 22 scheduled languages of India, English, Hinglish and seven regional ones.
Most of these are drafts that no native speaker has checked yet. Alerts have a voice note in 29 languages; Khasi and
Mizo have none. An owner can type or speak a question in any of the 31 languages, on this screen and on WhatsApp, and the
answer comes in that language. A few general answers are not translated into the smaller languages yet; those come in the
nearest language that has them, and say so.

## Privacy of the recordings

The raw sound stays on the computer that runs Dhadkan: the factory's own, or on the public site that site's server. What
is shared between factories is a fingerprint, a short list of
numbers from which the sound cannot be played back.

## Warranty and insurance papers

Upload a machine's warranty card or policy once in its Repair tab, as a PDF, a photo or text. Dhadkan checks the dates
and what is covered on every alert, and says if the repair looks claimable. The answer is advice: confirm it with the
company. The papers in the demo are made-up samples.

## What it does not measure

Dhadkan measures sound, and vibration where a sensor is fitted. It does not measure temperature, speed (rpm), voltage,
current, electricity use or production, and it does not know a machine's age, maker or colour.

## Starting to use it

Send "Namaste" to Dhadkan on WhatsApp. It asks short questions about the factory and its machines, then asks for a
30-second recording of each machine. That recording starts the machine's learning period.

## Which AI it uses

The agent's planner is IBM Granite, running on the factory's own computer through Ollama. Without it, for example on the
public site, fixed rules run every step instead. Sensor checks decide whether a machine sounds wrong; the language
model never does.

## How this chat avoids wrong answers

This chat answers from three things only: the machine's live readings, the repair guides and the project's own notes.
Numbers about a machine are worked out by code, not written by a language model. When Granite writes an answer, every
sentence must point to the note it came from, and a second check removes any sentence the note does not support. If
nothing supports an answer, it says it does not know.

## Who built it

Dhadkan was built for Tech4Bharat 2026, problem statement 4.3, industrial manufacturing. This version is a prototype.

## The price of Dhadkan

No price has been set for Dhadkan yet. It works with a phone the owner already has.
