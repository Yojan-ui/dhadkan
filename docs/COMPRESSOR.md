# A real air compressor in its own factory (22 Dec 2026)

The hardest real test so far, and the live app does badly on it. This page says how badly, why, and what to change.

## The recordings

"Sound database of Industrial Machine for Audio Anomaly Detection", Shaikh, Jawarkar and Ahmed, 2024,
[Zenodo 12685116](https://zenodo.org/records/12685116), CC BY 4.0. One air compressor, recorded where it works. The
authors mixed in no other sound and damaged nothing on purpose; they found 14 different unhealthy states. We used all
26 files, 9.4 hours: 5 healthy recordings (5.5 hours) and 21 unhealthy ones (3.9 hours). We did not make these
recordings, and the page does not say which factory they come from.

## The test

Written down before any score was seen, and nothing was tuned on this data. It runs the live app's own code: 10-second
readings, the burst filter, the "compressor" preset, the same learning, the same alarm rule.

1. Learn the machine's normal from 4 healthy recordings.
2. Play the 5th healthy recording, which the app has never heard. Any alarm is a false alarm.
3. Play each of the 21 unhealthy recordings. An alarm is a catch.
4. Repeat 5 times, so each healthy recording is left out once.

## The result

| | live app |
|---|---|
| unhealthy recordings caught in most of the 5 repeats | **5 of 21** |
| unhealthy recordings never caught in any repeat | 9 of 21 |
| healthy recordings with a false alarm | **2 of 5** |
| healthy machine-days with a false alarm (24 readings = 1 day) | 10 of 78 (13%) |
| AUC, unhealthy against healthy (50% is a coin toss) | **47%** |

On this machine the live app is no better than guessing.

## Why

The live app's score is a loudness check: it was the best single choice on the fans, pumps, sliders and valves it was
picked on. This compressor's healthy and unhealthy recordings are almost equally loud. What changes is the tone.

After seeing the result we ran each detector the project already has on its own, over the same 5 repeats. This is a
look at the cause, not a score to quote for the app:

| detector alone | AUC | healthy recordings mostly (over half) above the alarm level |
|---|---|---|
| tone statistics (`mfcc`) | 93% | 3 of 5 |
| shape of the sound (`spectral`) | 91% | 1 of 5 |
| isolation forest | 89% | 2 of 5 |
| autoencoder (trained on pumps) | 70% | 0 of 5 |
| loudness (`rms`, the live app's score) | 66% | 1 of 5 |
| clicks and knocks (`transient`) | 61% | 1 of 5 |

The app's 47% is not the 66% in the loudness row because the app adds steps on top of it, such as learning separate
operating states.

So the fault can be heard in the tone. But the tone also changes from one healthy recording to the next, and an alarm
level learned on some recordings does not hold on a new one. Switching the app to a tone check today would catch more
and cry wolf more.

## What to change

1. Score tone as well as loudness for compressors.
2. Learn the normal over several separate sessions, not one long one, so a new day does not look like a fault.
3. Choose both on other machines, then run this test again once. Tuning on this compressor would make the number
   worthless.

## Limits

One machine. Readings are back to back, not an hour apart. Healthy and unhealthy sound come from different files, so a
different microphone position could look like a fault, or hide one; the tone numbers above may be partly that.

## Run it

```
make compressor        # or .\dev.ps1 compressor   (downloads 1.1 GB the first time)
```

Code: `edge/compressor.py`. Record: `docs/runs/compressor_20261222T130533Z.json`.
