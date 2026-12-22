# Not flagging healthy machines

Every false alarm costs a small-factory owner something real: a mechanic's visit, a stopped machine, and trust in
the next alert. This page says how Dhadkan decides to tell the owner, how often it would alarm on a machine that is
actually fine, and what that costs in faults caught. Code: [edge/confirm.py](../edge/confirm.py). Measurement:
[edge/quiet_eval.py](../edge/quiet_eval.py), `.\dev.ps1 false-alarms` (Windows) or `make false-alarms`. Record:
`docs/runs/quiet_*.json` (newest).

## Which models, and why

The problem statement says there is no labelled fault data, so everything that decides "this machine is fine"
learns from that one machine's healthy running only:

| model | kind | what it learns | where |
|---|---|---|---|
| Convolutional autoencoder on 1 s log-mel windows | deep, unsupervised | how this kind of machine's sound is built; a reading it cannot rebuild is unusual | edge/model.py, calibrated per machine in edge/detectors.py |
| Isolation Forest on loudness + spectrum + MFCC | classical, unsupervised | how easy a reading is to isolate from the machine's healthy readings | edge/detectors.py `IForest` |
| Mahalanobis distance on MFCC statistics (Ledoit-Wolf shrunk covariance) | classical, Gaussian | the machine's healthy cloud of sound features; distance from it | edge/detectors.py `Mfcc` |
| Robust loudness, spectrum-shape and click scores | classical, robust statistics | the machine's own median and spread | edge/detectors.py |
| Gaussian mixture over loudness + spectrum shape | classical, unsupervised | the machine's operating states (idle, light, full load, a slower speed), k = 1..3 by BIC | edge/confirm.py `OperatingStates` |

A supervised classifier (edge/classify.py) gives a second opinion in the planner's answer, but it never decides an
alarm: it was trained on other machines' faults.

## How Dhadkan decides to tell the owner

1. **Against the right normal.** A reading is scored against the operating state it is most like. A machine that
   runs lighter in the afternoon is not "different from normal". (The loudness gate from PR #54 still keeps idle
   and off readings away from the loaded normal.)
2. **Strong reading.** Its risk is at least 1.5 x the machine's alarm level (1.0 = the 95th percentile of its own
   healthy readings) **and** at least two independent detectors are above their own 95th percentile. One detector
   alone is never enough.
3. **Persistence.** The owner hears only when 2 of the last 3 readings are strong, the newest included.
4. **Unsure means re-record, never alarm.** A reading above the alarm level that is not confirmed makes the
   planner ask for a fresh recording (`request_rerecord`). That recording is also the persistence check.
5. **A change only one detector sees, kept up** (added 22 Dec 2026). A machine that only got louder never gets a
   second detector's backing, so until then it could never alarm, however loud (the flour-mill demo's recorded
   gearbox fault reached 10x its alarm level and only asked for re-recordings). Now 5 scored readings in a row at
   1.5x or more, each a fresh recording the owner was asked for, alarm, and the machine's evidence says only one
   view changed: "if its load or speed changed on purpose, tell Dhadkan". **Re-measured 22 Dec** on the
   machine-days below, before and after this rule: false-alarm days unchanged in every group (unseen 0%,
   speed change 0%, held-out 0.11%, selection 0%), faulty days caught unchanged or up (unseen 67.52 to 67.54,
   speed change 79.17 to 79.42, held-out 62.08 to 63.11, selection 84.20). **This does not prove the rule safe:**
   those days are shuffled recordings, and no healthy machine in them has more than 3 clips above 1.5x, so 5 in a
   row almost cannot happen. The case that could go wrong is a planned load or speed change that lasts and that
   the learned states do not cover. Testing it needs healthy recordings in time order, from a real machine.
6. **Mostly loudness? Ask the owner first** (added 22 Dec 2026, `server/modules/load.py`). More work makes a healthy
   machine louder, and so do some faults; sound alone cannot tell them apart. When an alarm rests on loudness
   (`Policy.mostly_loudness`: at most two detectors agree on every strong reading, or only one on some of them),
   the owner gets one question on WhatsApp: "Did its work change?"
   - **Yes:** no alarm. After 10 readings the new work is learned as a second normal *beside* the old one, and a
     change that is more than loudness still alarms, at either load.
   - **No, or no answer within 8 hours (one shift, our assumption):** the alarm goes ahead. A machine whose owner
     has no phone number on file alarms at once.

   **What it costs:** in trials on the demo recordings the question came before about 80% of the alarms that heavier
   work caused (the same healthy clips played 1.4x and 1.8x louder), but also before about half of the alarms for
   recorded faults. Those owners hear "did its work change?" first, and the alarm up to 8 hours later if they do not
   answer. These are trials on 5 s clips from 7 machines, not a recorded run, and louder playback is only a stand-in
   for heavier work.

`server/health.py` applies this to every reading the baseline store scores (it stores the cross-check count per
reading). The planner's `get_machine_health` answer keeps its shape; the cross-check reason appears in `evidence`.

## Results

A machine-day is 24 readings (one an hour). Healthy days are 24 of a machine's healthy test recordings, faulty days
24 of its faulty ones, 400 random days per machine. "False-alarm days" = share of healthy days on which the owner
would have been told. "Faulty days caught" = share of faulty days on which the owner was told. In %.

- **Selection**: DCASE 2020 IDs 00 / 02 of pump, fan, valve, slider + gearbox sections 00 / 01 (10 machines).
- **Held-out**: IDs 04 / 06 + gearbox section 02 (9 machines).
- **Unseen**: DCASE 2020 evaluation IDs 01 / 03 / 05 (12 machines). No model, the autoencoder included, was
  trained on them, and no setting was chosen by looking at them.
- **Speed / load change**: the gearbox's MIMII DUE target domain, healthy and faulty, scored with the normal
  learned in its usual condition (3 machines, 10 healthy recordings each, so these numbers are coarse).

| rule | false-alarm days: selection / held-out / **unseen** / speed change | faulty days caught: selection / held-out / **unseen** / speed change | readings to alarm (unseen, median) |
|---|---|---|---|
| Alarm on every reading above its level | 55.8 / 68.1 / **60.9** / 100 | 90.0 / 87.8 / **82.9** / 100 | 1.8 |
| Before this change (2 of 3 readings, median >= 2x, loudness only) | 0.0 / 0.0 / **0.13** / 28.8 | 79.9 / 74.8 / **69.5** / 78.3 | 4.6 |
| Protocol pick (selection machines only) | 0.0 / 0.03 / **0.0** / 8.8 | 89.6 / 50.6 / **61.9** / 98.8 | 6.9 |
| **Shipped** (states + 2 detectors + 1.5x + 2 of 3) | 0.0 / 0.11 / **0.0** / **0.0** | 84.2 / 62.1 / **67.5** / 79.2 | 6.2 |

**Update, 22 Dec 2026: as the live app hears today.** The table above was measured on 7-8 Dec. The burst filter
([NOISE.md](NOISE.md)) went into the live app on 21 Dec and changes what the rule hears. The unseen machines again, same
rule, same days (`python -m edge.quiet_live`, record `docs/runs/quiet_live_20261222T141927Z.json`):

| 12 unseen machines | false-alarm days | faulty days caught |
|---|---|---|
| burst filter off (repeats the table's shipped row) | 0.0 | 67.8 |
| **burst filter on, as the live app runs** | **0.4** | **49.5** |
| filter on, loudness changes under 1 dB ignored | 0.4 | 20.1 |
| filter on, loudness changes under 2 dB ignored | 0.2 | 12.5 |

The loss is on the fans: IDs 03 and 05 went from every faulty day caught to almost none. Their faulty clips are only
0.2 to 0.9 dB away from normal. The filter cuts parts out of about 1 healthy clip in 8 and moves its loudness, usually by
0.2 to 0.5 dB and at times by 2 dB or more, so the learned normal gets wider than the fault. The last two rows say how
much of this result rests on changes nobody could hear. The other groups in the table have not been repeated with the
filter on.

What this says, plainly:

- Alarming on single readings would bother the owner on most healthy days. Persistence already fixed most of that
  before this change: in steady running the old rule alarmed on 0.13% of healthy days on unseen machines.
- **The false alarms owners would actually see come from changed running conditions.** After the gearbox's
  speed / load change, the old rule alarmed on 28.8% of healthy days. The shipped rule alarmed on none, and on no
  healthy day of the 12 unseen machines.
- **The cost:** on unseen machines it catches 67.5% of faulty days instead of 69.5%, and on the held-out machines
  62.1% instead of 74.8%. It also waits longer: a median of 6.2 readings to the alarm instead of 4.6. The biggest
  losses: valve ID 04 (every faulty day caught before, none now) and pump IDs 01 / 05 and fan ID 04 (12 to 16
  points each). Slider ID 02 goes the other way, from 0% to 49%.
- Re-record requests: about 2.4 per 100 healthy readings in steady running, 23 per 100 after a speed change. For a
  wired sensor that only means "take the next reading sooner". For an owner recording with a phone it is a real
  cost, and the right answer after a deliberate speed change is an owner-approved recalibration (edge/baseline.py
  `propose` / `approve`), which teaches Dhadkan the new state.

**How the shipped rule was chosen, honestly.** The evaluation picks a rule on the selection machines alone (the
"protocol pick"). We did not ship it: on the one held-out machine whose speed changed, it false-alarmed on 26% of
healthy days, the exact failure the owner must not see. We shipped the stricter rule with the cross-check instead,
and say so here: because the held-out machines informed that choice, the held-out row is not a clean test of it.
The unseen row is (nothing was chosen on it), and so is any new recording, such as the fan trial
([FAN_TRIAL.md](FAN_TRIAL.md)).

## Tried: adding up evidence (CUSUM) to win back caught faults

A CUSUM rule adds each reading's excess over a drift to a running total and alarms when the total crosses a line,
so one very abnormal reading alarms fast and a slightly odd one only if it keeps coming back
(`Policy(drift=..., h=...)` in edge/confirm.py, 40 settings in the same evaluation). It does not remove the
trade-off on these machines; it moves it:

| setting | false-alarm days: held-out / unseen / speed change | faulty days caught: held-out / unseen / speed change | readings to alarm (unseen) |
|---|---|---|---|
| shipped (states + 2 detectors + 1.5x + 2 of 3) | 0.11 / 0.0 / 0.0 | 62.1 / 67.5 / 79.2 | 6.2 |
| CUSUM drift 1, line 2, 2 detectors, states | **2.9** / 0.0 / 0.0 | 65.9 / 73.7 / 100 | 3.3 |
| CUSUM drift 1, line 2, 3 detectors, states | 0.0 / 0.0 / 0.0 | 53.6 / 73.5 / 59.9 | 4.2 |
| CUSUM drift 1, line 5, states | 0.0 / 0.0 / 0.0 | 54.6 / 66.9 / 100 | 4.7 |

Every CUSUM setting that catches more faults everywhere also false-alarmed on a held-out machine, and the ones
with no false alarm anywhere catch more in one group and fewer in another. Picking one of them by these tables
would be tuning on the machines we report, so the shipped rule stays. The real lever is a detector that separates
healthy from faulty better (the DCASE 2020 winners reach 94-98% AUC on these machines with a machine-ID
classifier; Dhadkan's loudness detector is at 57-87%): with cleaner scores the same zero-false-alarm rule catches
more.

## Limits

- DCASE test recordings are independent 10 s clips, not a time series, so a healthy "day" is a shuffle. In a real
  shed a bad hour (a generator next door) repeats. The run-to-failure bearings are the time-ordered check: there
  the health score already alarms only when 3 smoothed snapshots stay above the level, and the IMS bearings that
  never failed alarm on 0.2%, 0.2% and 3.7% of their life ([BEARING_FALSE_ALARMS.md](BEARING_FALSE_ALARMS.md),
  PR #52). This change does not alter the bearing path.
- DCASE faults are deliberate and mostly obvious. Slow wear starts quieter, so the faulty-day rates here are higher
  than they would be early in a real fault.
- **On newer recordings it alarms far more.** On 15 sets from DCASE 2022 (22 Dec 2026) this rule alarmed on 24% of
  healthy days in usual conditions and 39% in new ones, some of them for loudness changes under 1 dB
  ([COMPRESSOR.md](COMPRESSOR.md)).
- The speed / load change set is small (30 healthy recordings over 3 machines).
- Operating states need at least 10 readings each in the learning period. A state the machine never showed while
  learning cannot be learned: that is the re-record, then recalibration, path.
- On development machines the autoencoder was trained on the same machines and its per-machine calibration uses
  10 recordings only, so autoencoder-based rules look worse there than they are. The unseen machines are not
  affected.

## Reproduce

Needs the per-clip summaries `edge/compare.py` caches in `data/cache/` (Windows: `.\dev.ps1 compare` after
`.\dev.ps1 data-more`). Then `.\dev.ps1 false-alarms`, about 4 minutes on 4 cores.
