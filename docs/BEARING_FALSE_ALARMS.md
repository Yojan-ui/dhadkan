# Fewer bearing false alarms (8 Dec 2026)

`python -m edge.bearings` (`.\dev.ps1 bearings`, `make bearings`). Record: `docs/runs/bearings_20261208T021845Z.json`.
The full table is in `docs/DATA_MORE_RESULTS.md`, under "Early warning on run-to-failure bearings".
All 36 run-to-failure bearings are real recordings: NASA IMS (4 failures and 3 bearings that never failed),
FEMTO-ST PRONOSTIA (17) and XJTU-SY (15).

## What was wrong

After PR #51 the bearing early warning still alarmed where it should not, in three ways:

1. **Bearings that never failed.** On IMS test 2, bearings 2, 3 and 4 did not fail, yet they were in alarm
   on 14-29% of their readings. They share a shaft with bearing 1, which did fail, and its damage shakes them.
   So the alarm was right that the machine was in trouble, but it blamed the wrong bearing.
2. **A healthy start that is too short.** Each bearing's score is measured against its own first 10% of
   readings. On the short XJTU-SY runs that is only 12-16 readings. A band that happened to sit still in
   those few readings got a tiny spread, so any later wobble in it scored as damage. One example is FEMTO
   Bearing3_3: from 20% of its life its vibration level was *lower* than at the start, yet it was in alarm.
3. **The measure itself.** The "early-alarm share" counts every alarm in the first half of the life as
   false. But on three XJTU-SY bearings (1_2, 2_2, 3_5) the vibration is already 2-6x its healthy level
   before half the life, so those alarms are real wear. The measure stays, so the numbers can be compared, and a stricter one now
   sits beside it (below).

## What changed (edge/bearings.py)

- **Health score v2.** The healthy start is described by its median and MAD (robust to the run-in
  transient inside it) instead of its mean and standard deviation. Each band's spread is never taken
  below 0.05 log10 (about +-12% energy), and the score's scale never gets finer than that floor either.
- **Same shaft.** When several bearings on one shaft carry sensors, a bearing keeps its alarm only while
  its score is at least half that of the loudest bearing on the shaft. The machine still alarms if any
  bearing does: this changes which bearing the alert names, never whether the owner is told. When two
  bearings fail together (IMS test 1, bearings 3 and 4) both keep their alarms.
- **Alarm rule.** It is chosen the same way as before, on the 10 calibration bearings only (IMS + FEMTO
  learning set). It came out the same: smoothed over 3 readings >= 8.0, held for 3.
- **New measure: quiet-alarm share.** This uses the same window as the early-alarm share, but it ends where
  the bearing's broadband vibration level (RMS, rolling median of 15 readings) first reaches 1.5x its
  healthy level. Before that point nothing in the plain vibration level says the bearing has changed, so
  an alarm there is the nearest thing to a false alarm that these datasets can show. It is still not a
  labelled false-alarm rate, because an alarm there can also be a genuinely early warning.

## Results: 26 held-out bearings (FEMTO test set + XJTU-SY; never used to choose anything)

| | before (old dashboard rule) | PR #51 | now |
|---|---|---|---|
| bearings warned before the end | 26 / 26 | 25 / 26 | 25 / 26 |
| early-alarm share (old measure) | 77.4% | 15.2% | **9.2%** |
| quiet-alarm share (new measure) | 74.1% | 10.6% | **5.3%** |
| bearings with any quiet alarm | 25 | 8 | **5** |
| median warning before the end | 2.95 h | 0.98 h | 0.86 h |
| median warning, share of life | 82% | 40% | 30% |

The one bearing missed by both PR #51 and now is FEMTO Bearing2_5. Its vibration never rises before the
end of its run.

IMS bearings that never failed (every alarm is false), share of readings in alarm:

| bearing | before | PR #51 | now |
|---|---|---|---|
| 2nd_test/b2 | 36.2% | 14.6% | **0.2%** |
| 2nd_test/b3 | 85.4% | 14.3% | **0.2%** |
| 2nd_test/b4 | 45.3% | 29.0% | **3.7%** |

Where the gain comes from: v2 does the FEMTO / XJTU-SY part, and the same-shaft rule does the IMS part.
Without the shaft rule, v2 alone leaves those three healthy IMS bearings at about 13-18%.

## What it costs (honestly)

- **Warning time is shorter.** The median warning on the held-out bearings drops from 0.98 h to 0.86 h.
  Most of the old lead came from the false alarms themselves: FEMTO Bearing2_3 "warned" 4.7 h early from
  a spike at 14% of its life, then stayed quiet until the last minute. Some of the loss is real, though:
  IMS 2nd_test/b1 now warns 47 h before the end instead of 56 h, FEMTO Bearing1_1 2.8 h instead of 3.9 h,
  and XJTU-SY Bearing2_3 4.7 h instead of 6.7 h.
- **What is left.** Five XJTU-SY bearings (1_2, 1_3, 2_2, 2_3, 2_5) still alarm before their vibration
  level reaches 1.5x. On all five, the vibration level doubles 20-80 minutes after the first alarm, and the
  alarm stays on until the bearing fails. That looks like a real early warning, not a false alarm, but no
  label can prove it.
- **Small samples.** There are 26 held-out bearings and only 3 bearings that never failed, all on one rig.
  The shaft rule's 0.5 was set by hand, and only IMS can check it, because FEMTO and XJTU-SY have one
  sensor per run.

## How the constants were set (and what else was tried)

SD_FLOOR = 0.05 and SHAFT_RATIO = 0.5 were set by hand, not by a search. The alarm level was still chosen
on calibration bearings only. While choosing the recipe I looked at these variants on all bearings,
held-out ones included, so the held-out numbers above are not fully untouched by choice. Each row is the
recipe with its rule chosen on calibration bearings, before the same-shaft rule and the 1.0 scale floor
were added. Held-out columns:

| recipe | spread floor | warned | median lead (h) | early-alarm share | healthy IMS b2 / b3 / b4 |
|---|---|---|---|---|---|
| mean / std (v1) | 0 | 25 | 0.98 | 15.2% | 14.6 / 14.3 / 29.0% |
| mean / std | 0.05 | 25 | 0.94 | 11.9% | 12.6 / 13.9 / 18.3% |
| mean / std | 0.2 | 25 | 0.94 | 10.7% | 11.4 / 12.5 / 16.8% |
| median / MAD | 0 | 25 | 0.97 | 12.3% | 15.0 / 12.8 / 28.6% |
| **median / MAD (v2)** | **0.05** | 25 | 0.86 | 9.2% | 12.9 / 13.4 / 18.4% |
| median / MAD | 0.2 | 25 | 0.93 | 9.1% | 11.7 / 12.5 / 16.6% |
| energy rises only, mean / std | 0.05 | 25 | 0.97 | 12.9% | 17.2 / 14.3 / 27.3% |
| energy rises only, median / MAD | 0.1 | 25 | 1.20 | 12.6% | 18.1 / 16.1 / 26.2% |

## Not changed

The NASA IMS replay in Demo mode (`edge/ims.py`, `server/imsdemo.py`) still uses the v1 score, and so do
its committed demo pack and the time-to-threshold results in `docs/RESULTS.md`. Moving them to v2 means
rebuilding the pack with `python -m edge.ims`, which changes when the demo's alarm first appears.
