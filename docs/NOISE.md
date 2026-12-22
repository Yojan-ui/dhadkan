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

**Fixed 22 Dec 2026:** in the live app the shed-wide check and the which-machine check ([below](#which-machine-is-it))
looked only at readings that had passed the loudness gate. A shed that got much louder was therefore invisible to
them, and one machine could still raise the alarm. They now look at every reading of a running machine
(`server/brain.py`), and a change that belongs to the whole shed or to a neighbour ends in "measure again" however
loud it is.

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
   per frequency band, in power. A band counts as changed only if it moved 1.5 dB **and** 6 times more than it
   wobbled while learning.
2. When machine A is flagged, check every other sensor B: **is A's change a copy of B's change?** Same bands,
   same shape, fitted as `change_A = g x change_B`. Every sensor with a good copy heard the same sound.
3. **The loudest copy wins.** A sound is always strongest next to the machine that makes it. If the strongest
   copy is at least 4 dB above the next one, that machine is the source: A itself (A keeps the alarm), or B (the
   alarm moves to B, but only if B's own check agrees the sound starts there).
   * Half the sensors or more heard it, all within 6 dB: **the shed** (generator, open doors, a line
     starting). No machine is named; measure again.
   * The two strongest copies within 4 dB: the source may be between them. Measure again, unless A is the
     only machine flagged in the shed (then nobody else can be blamed by mistake, and A keeps its alarm).

It can only move or remove an alarm, never raise one. It needs no shed map. How well it works depends on
**isolation**: how much quieter a neighbour 3 m away is at a sensor than the sensor's own machine.
`attribute.isolation` measures it on site from one machine switching on or off.

### What we measured (rule frozen, then scored on three new sheds)

`python -m edge.attribute` (`make which-machine`, Windows `.\dev.ps1 which-machine`). Record:
`docs/runs/attribute_20261222T081517Z.json`. Chart: [media/attribute_chart.svg](media/attribute_chart.svg).

* **Sheds: SIMULATED.** 7 real machines (the DCASE 2020 / MIMII DUE demo clips: 2 fans, 2 pumps, 3 gearboxes).
  Each sensor hears its own machine plus every neighbour, 6 dB weaker per doubling of distance (never below
  isolation + 8 dB: the shed's echo), plus SYNTHETIC diffuse shed noise as loud as the machine. Machines differ
  in loudness by up to ±4 dB, phones in gain by up to ±2 dB.
* **Tuning shed** (seed 0): a 2 x 4 grid, 3 m apart. The 3 cut-offs (wobble 2-6x, copy fit 0.3-0.6, margin
  2-6 dB: 100 settings) were chosen there alone. The objective counts a healthy machine named twice as bad as a
  missed one.
* **Checked sheds** (seeds 1, 2): 2 random layouts. We looked at these while still changing the rule's structure,
  so they are not a clean test. They are in the record under `checked`.
* **Fresh sheds** (seeds 3, 4, 5): 3 more random layouts in a 15 x 9 m shed, machines at least 2 m apart, with
  their own machine levels, phone gains, noise and fault draws. First simulated after the rule was frozen, and
  nothing was changed afterwards. **The numbers below are these.** The recordings are the same 7 machines in
  every shed, so this tests new layouts and noise, not new machines.
* **Faults: REAL recordings.** One machine plays a recorded fault, the others normal readings. 540 cases per
  isolation. "Loud fault" plays the same fault 6 dB louder (a worn part rattling), the case where neighbours
  hear it. **Shed event: SYNTHETIC** generator drone and rumble, 6 dB over the machines, at every sensor.
* 3 readings in a row per case, scored with the live app's **2-of-3 rule**. Detector: the app's (loudness).

Loud fault, fresh sheds:

| isolation | how you get it (our assumption, not measured) | faulty machine named (before → after) | a HEALTHY machine also named (before → after) |
|---|---|---|---|
| 6 dB | phone far from its machine, very echoey shed | 100% → 86.1% | 92.6% → **24.8%** |
| 10 dB | phone on the machine, echoey shed | 100% → 99.3% | 66.1% → **17.6%** |
| 15 dB | phone on the machine (our working assumption) | 100% → 99.8% | 30.2% → **6.5%** |
| 25 dB | contact sensor on the bearing housing | 100% → 99.8% | 3.5% → **2.2%** |

| isolation | generator event: any machine named | healthy shed, 120 cases: any machine named |
|---|---|---|
| 6 dB | 100% → **0%** | 5.0% → 3.3% |
| 10 dB | 100% → **0%** | 7.5% → 5.0% |
| 15 dB | 100% → **0%** | 5.8% → 5.0% |
| 25 dB | 100% → **0%** | 3.3% → 2.5% |

How to read it:
* With a phone on the machine (15 dB), wrong-machine blame drops from 30.2% to 6.5% and the right machine is
  still named in 99.8% of cases. **It is not zero, even with a contact sensor (2.2%).** Sheds differ: at 15 dB
  the three gave 5.0%, 2.8% and 11.7%.
* At 6 dB isolation sound alone barely separates neighbours. The answer there is a contact sensor or putting the
  phone on the machine.
* **Healthy sheds still get a machine named in 2.5-5% of cases** here. This simulation uses the 2-of-3 rule on one
  detector; the live app also needs a second detector to agree ([FALSE_ALARMS.md](FALSE_ALARMS.md)), which is
  not simulated here.
* **Quiet faults** (the recordings as they are, not made louder) are caught 26-27% of the time before and
  15-23% after (15 dB: 26.7% → 22.2%). This is the loudness detector's limit on DCASE faults, not the shed's.
  docs/BENCHMARK.md has a stronger model (94.7 AUC), but it is not in the live app, and its score holds only for
  machines whose own normal recordings were in its training.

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
