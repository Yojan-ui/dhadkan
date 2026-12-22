# A real air compressor in its own factory (22 Dec 2026)

The hardest real test so far, and the live app does badly on it. This page says how badly, why, and what we tried.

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

## What we tried next: a tone check (it did not pass)

`edge/tone.py` listens to tone only and learns how much a machine's healthy tone moves from day to day. To choose its
settings without touching the compressor, we used 15 other sets of real recordings: the bearings, fans, gearboxes,
sliders and valves of [DCASE 2022 Task 2](https://zenodo.org/records/6355122) (Hitachi, CC BY 4.0), three sets each. They
are recorded under changing speed, load, microphone position and background, so a healthy machine can be heard on a
"new day". The rules were committed before any score was computed: choose on 10 sets, confirm on 5.

A version was only allowed if at most 1% of ordinary healthy days alarmed, today's own alarms included. **None of the 90
versions passed.** They could not: today's rule alone already alarmed on 26% (next section). So we also looked at the
tone check alone. Every version that stayed quiet on healthy days (at most 1% usual, 5% new) caught at most 6% of faulty
days there. Nothing was added to the app, and the compressor was not played again. The version that caught the most
faults:

| 10 selection sets, share of machine-days with an alarm | healthy, usual conditions | healthy, new conditions | faulty, usual | faulty, new |
|---|---|---|---|---|
| live app today | 25.9% | 28.8% | 16.6% | 20.4% |
| with the best-catching tone check | 37.6% | 50.6% | 49.9% | 51.0% |

It catches more only by alarming more, on healthy machines too.

## The bigger finding: tiny loudness changes set off today's alarm

On these 15 sets the live rule itself alarmed on **24% of healthy days in usual conditions and 39% in new ones**,
and caught 38% and 34% of faulty days. On the 12 unseen DCASE 2020 machines in
[FALSE_ALARMS.md](FALSE_ALARMS.md) the same rule alarms on 0.4% of healthy days and 49.5% of faulty ones.

One healthy fan alarmed every day because it was 0.7 dB quieter than while it was learned. Its learning recordings
stayed within 0.3 dB, so the rule took 0.7 dB for a big change. No one can hear that, and moving a phone a little can
change more. One of the compressor's two false alarms came with the same kind of shift (about 1 dB quieter).

A look, not a tested change: on the same 15 sets, ignoring loudness changes under 2 dB cuts healthy days with an
alarm to 5% (usual) and 19% (new), and faulty days caught to 22% and 26%. So many of the caught faults rest on changes
that small too. The 12 unseen machines say the same: from 49.5% caught to 12.5%.

These counts are the alarm rule in `edge/confirm.py`. Since 22 Dec the app asks the owner "Did its work change?" before
an alarm that is mostly loudness, so some of these would reach the owner as a question first.

## What this means

Sound from a phone, compared with one machine's own past, is a reason to look again. It is not yet proof of a fault.
The next steps that could change that are recordings from real sheds over several days, and vibration measured on the
machine: on bearings, vibration warned 0.5 to 4.9 days before all 4 NASA IMS failures.

## Limits

The compressor is one machine. Readings are back to back, not an hour apart. Healthy and unhealthy sound come from
different files, so a different microphone position could look like a fault, or hide one; the tone numbers above may
be partly that. The 15 sets are shuffled 10-second clips, some with louder background, not days in a real shed.

## Run it

```
make compressor        # or .\dev.ps1 compressor   (downloads 1.1 GB the first time)
```

Code: `edge/compressor.py`. Record: `docs/runs/compressor_20261222T130533Z.json`.

The tone check: `python -m edge.tone_eval --zips <folder with the DCASE 2022 dev_*.zip files>`. Code: `edge/tone.py`,
`edge/tone_eval.py`; the live app does not use them. Record: `docs/runs/tone_20261222T134205Z.json`.
