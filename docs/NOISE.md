# Factory noise: how Dhadkan copes with a 75-120 dB shed

A jury will ask this: if the shed is louder than the machine, how can a phone hear one machine? Here is what
Dhadkan does, what we measured, and what is still open.

## Two kinds of noise

| noise | example | why it matters | what Dhadkan does |
|---|---|---|---|
| **Steady** | other looms, motors and fans running all day | it buries small changes in the machine you care about | each machine learns its normal **in its own shed**, so steady noise is part of that normal. Nothing to subtract. |
| **Bursts** | a neighbour's machine starting, a horn, a dropped part, a generator kicking in | not in the learned normal, so it can look like a fault | the **burst filter** leaves those seconds out before scoring (`edge/summary.burst_mask`) |
| **Shed-wide change** | the generator runs during a power cut, doors open, a whole line starts | every machine gets louder at once | the **shed-wide check**: if this machine and most other machines in the shed got louder at the same time, Dhadkan says "measure again", not "fault" (`edge/adapt.shed_wide`) |
| **Flat rise** | louder everywhere in the spectrum by the same amount | looks like noise, not a fault (a fault changes some bands) | the **noisy-shed flag** (`edge/adapt.noisy_shed`), also "measure again" |

Then the false-alarm layer from [FALSE_ALARMS.md](FALSE_ALARMS.md) still applies: 2 different detectors must
agree, 2 of the last 3 readings must be bad, and idle running is never scored against loaded running.

## The burst filter

In each reading, a frame counts as burst when, for at least 0.2 s, it is either 4 dB louder overall than the
reading's quieter frames (its 20th percentile), or 10 dB louder in 3 or more frequency bands (a horn or
whistle). Those frames, plus one on each side, are left out. The machine's own knocks (a bearing impact lasts
a few milliseconds) are far shorter than 0.2 s and stay in. If more than half of a reading is burst, the
reading is not used and the owner is asked to measure again. Valves and sliders make intermittent sound by
design, so they are never filtered. Vibration from a contact sensor is never filtered either (see below).

On the clean demo recordings the filter touches 9% of readings and removes about 2% of their frames.

## What we measured

`python -m edge.noise_mix` (`make noise-test`, Windows `.\dev.ps1 noise-test`). Record:
`docs/runs/noise_20261221T063431Z.json`. Chart: [media/noise_chart.svg](media/noise_chart.svg).

* **Machines:** real DCASE 2020 / MIMII DUE recordings shipped in `data/demo_clips` (fan and pump IDs 00 and
  02, gearbox sections 00-02). 7 machines, 64 normal and 180 faulty test readings of 5 s each.
* **Shed noise: SYNTHETIC.** Pink noise, 50 Hz mains hum and a neighbour loom's beat (about 3 knocks a
  second), at a fixed level per machine. Bursts are synthetic too: a machine starting (1-2 s), a horn
  (0.5-1.5 s), a dropped part (0.3 s).
* **Single readings.** The 2-of-3 rule is not applied here, so real alarms are rarer than these numbers.
* **Detector:** the one the app uses (`edge/compare.py`'s choice: loudness).

| test | false alarms (normal readings flagged) | AUC (faulty vs normal) |
|---|---|---|
| no added noise | 0% | 72.5% |
| steady shed noise, machine 10 dB louder than the shed | 0% | 74.6% |
| steady, shed as loud as the machine | 0% | 70.5% |
| steady, shed 10 dB louder than the machine | 3.1% | 68.0% |

| burst louder than the machine by | false alarms, filter OFF | false alarms, filter ON |
|---|---|---|
| 0 dB | 33% | 21% |
| +6 dB | 80% | **0%** |
| +12 dB | 100% | **0%** |
| +20 dB | 100% | **0%** |

How to read it:
* **Steady noise does not cause false alarms**, because it is learned. It costs sensitivity: AUC drops from
  about 75% to 68% as the shed gets 10 dB louder than the machine.
* **Loud bursts were the real danger**: without the filter, any burst 6 dB above the machine flagged 80-100% of
  healthy readings. With it, 0%.
* **A burst only as loud as the machine still gets through** 21% of the time (mostly a neighbour's machine
  starting). It is a one-off, so the 2-of-3 rule should drop most of these; not measured here.
* The filter cut-offs (4 dB, 10 dB) were picked on this same synthetic test, from 4 settings. A real shed
  recording is the honest check (below).

## Which machine is it? Never blame the machine next door

Every machine has its own sensor (the owner's phone on the machine's sticker, or a contact sensor). In a loud
shed each sensor also hears its neighbours. So Dhadkan never decides from one sensor alone
(`edge/attribute.py`, used by the live app in `server/brain.py`):

1. At every sensor in the shed, take the **change**: the reading now minus that sensor's own learned normal,
   per frequency band, in power. A band counts as changed only if it moved 1.5 dB **and** 3 times more than it
   wobbled while learning.
2. When machine A is flagged, check every other sensor B: **is A's change a weaker copy of B's change?** Same
   bands, same shape, fitted as `change_A = g x change_B`.
3. A sound is always strongest next to the machine that makes it. So:
   * a good copy that is **6 dB or more weaker at A** = A is hearing B. The alarm moves to B, but only if B's own
     sensor says the sound starts there.
   * good copies **about as strong at half the sensors or more** = the shed (generator, open doors, a line
     starting). No machine is named; measure again.
   * a good copy about as strong at one or two sensors = the source may be between them; measure again.
   * nobody else changed like this = the sound starts at A. A keeps the alarm.

It can only move or remove an alarm, never raise one. The rule needs no shed map. How well it works depends on
**isolation**: how much quieter the nearest neighbour is at a sensor than the sensor's own machine.
`attribute.isolation` measures it on site from one machine switching on or off.

### What we measured

`python -m edge.attribute` (`make which-machine`, Windows `.\dev.ps1 which-machine`). Record:
`docs/runs/attribute_20261221T154412Z.json`. Chart: [media/attribute_chart.svg](media/attribute_chart.svg).

* **Shed: SIMULATED.** 7 real machines (the DCASE 2020 / MIMII DUE demo clips: 2 fans, 2 pumps, 3 gearboxes)
  on a 2 x 4 grid, 3 m apart. Each sensor hears its own machine plus every neighbour, faded with distance,
  plus SYNTHETIC diffuse shed noise as loud as the machine. Machines differ in loudness by up to ±4 dB, phones
  in gain by up to ±2 dB.
* **Faults: REAL recordings.** One machine plays a recorded fault, the others normal readings. 180 cases.
  "Louder fault" plays the same fault 6 dB louder (a worn part rattling), the case where neighbours hear it.
* **Shed event: SYNTHETIC** generator drone and rumble, 6 dB over the machines, about equal at every sensor.
* 3 readings in a row per case, scored with the live app's **2-of-3 rule**. Detector: the app's (loudness).

Louder fault next door, 2-of-3 rule:

| isolation | how you get it | faulty machine named (before → after) | a HEALTHY machine also named (before → after) |
|---|---|---|---|
| 6 dB | phone far from its machine, very echoey shed | 100% → 47% | 100% → 23% |
| 10 dB | phone on the machine, echoey shed | 100% → 86% | 98% → 42% |
| 15 dB | phone on the machine (our working assumption) | 100% → 97% | 46% → **9%** |
| 25 dB | contact sensor on the bearing housing | 100% → 98% | 4% → 2% |

Shed event (generator), any machine named: **100% → 0%** at every isolation. Healthy shed, 2-of-3: 0% at 6-15 dB,
3% at 25 dB, before and after.

How to read it:
* With a phone on the machine, attribution cuts wrong-machine blame about 5 times and keeps 97% of right calls.
* Below about 10 dB isolation, no rule can tell neighbours apart from sound alone: it says "measure again"
  instead of guessing, so the faulty machine is named less often. The answer there is a contact sensor.
* The quiet recorded faults (not made louder) are only caught 22-26% of the time on one 5 s reading by the
  loudness detector, before or after; attribution turns a few of those into "measure again" (15 dB: 22% → 16%).
  That is the detector's limit, not the shed's (see BENCHMARK.md for the stronger model not yet in the app).
* The cut-offs (6 dB, fit 0.5, 3x wobble) were chosen while building this on the same simulation (3 versions
  tried). The shed is simulated. A real shed with 2+ phones is the honest check (below).

## What is still open

0. **Which machine, in a real shed.** Put phones on 3 machines, switch one machine off and on (gives
   isolation), then tap or load one machine. Not done yet.
1. **Real shed noise.** Record 30 minutes of a real loom shed or flour mill on a phone (phone still, not
   touching anything) and run `python -m edge.noise_mix --noise shed.wav`. This replaces the synthetic noise
   with real noise and gives the chart to show a jury.
2. **A contact sensor instead of a microphone.** A sensor pressed onto the bearing housing feels that one
   machine. Airborne shed noise barely couples into metal. `hardware/esp32_contact/` is a 16 kHz piezo or
   analog-accelerometer node that feeds the same pipeline. **It has not been built or tested on hardware.**
3. **The machine's own frequencies.** Bearing defects ring at frequencies set by shaft speed and bearing size.
   A neighbour at a different speed doesn't make them. Not built: we need each machine's speed and bearing
   number first.
4. **A current clamp** on the motor cable hears no sound at all. Not built.
5. **The phone microphone's own limit.** Phone microphones distort near 120 dB. A distorted reading is caught
   as "clipped" and not used, so the owner is asked to measure again. This isn't a fix: in the loudest sheds the
   phone has to sit on the machine, or the contact sensor is needed.

## The phone check: noise and a phone that is never in exactly the same place

A phone check is 10 seconds, cut into five 2 s readings. Each reading goes through the burst filter, and the
check's score is the **median** of the five, so one noisy stretch can't decide it. Then:

1. **Learning across positions.** The first 3 checks learn the machine's normal. Between them, the owner lifts
   the phone and puts it back on the sticker, so small changes in position are inside the normal.
2. **Same spot.** The page asks for the phone flat on the machine's sticker, touching the metal, microphone
   end towards the motor. The sticker marks the spot.
3. **Confirm by re-placing.** One flagged check says "not sure yet: lift the phone, put it back, check once
   more". Only when the next check (within 30 minutes) is flagged too does the owner hear "sounds off". A fault
   is still there after the phone is put back. A bad placement or a passing noise usually isn't.
4. **Even change.** If every band got louder or quieter by about the same amount, the phone is usually further
   away or closer, or the shed is louder. The verdict says so. If it still happens after re-placing, the owner
   hears "sounds off" with a note to check again when the shed is quiet.
5. **Whole shed and the 2-of-3 rule**, as above, before any mechanic is booked.

Not measured yet: how much a real phone's score moves when it is put down 5 cm away, on a real machine. The
fan trial (`docs/FAN_TRIAL.md`) is the first place to measure it. Do 3 extra healthy checks there, each with
the phone lifted and put back a little off the sticker.

## Two more checks added with this work

* **Start check** (`edge/adapt.start_check`): each machine is judged against its own learned normal, so a
  machine that was already worn while Dhadkan learned it would look normal. When the cluster has 2 or more
  other machines of the same type, Dhadkan compares their learned sound (loudness removed). If one is far from
  every other, the panel says "ask a mechanic to check it once". It's a prompt for a person, never an alarm.
* **Shed-wide check**, as above.
