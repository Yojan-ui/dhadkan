---
title: How well Dhadkan works, and its limits
faults: []
machines: [any]
sources:
  readme: {title: "Dhadkan README.md, Latest results and What doesn't work yet", url: "https://github.com/Yojan-ui/dhadkan/blob/main/README.md", accessed: "2026-12-22"}
---

## What is real and what is demo

The sound and vibration recordings are real, from public labs (DCASE 2020 and 2022, MIMII, NASA IMS, CWRU). The models and the
WhatsApp alert loop are real too. The three factories, their owners, mechanics, dealers and prices of downtime are
demo ones. In Demo mode, Loom 4's bearing is a real bearing that failed on a NASA test rig, replayed as this loom.

## No test in a real factory yet

There are no recordings from a real shed yet, and no owner or mechanic has tested it. The phone check has not been
measured on a real machine either.

## How early it warns

On 4 real bearings that were run until they failed (NASA IMS), the alarm came 0.5 to 4.9 days before the end, with a
median of about 2 days. That was measured on vibration. For sound alone there is no measured lead time.

## No exact breakdown date

Dhadkan gives a range of days, or no estimate when the trend is not clear. It never gives a failure date. On the
NASA bearings the estimate could be wrong by a week or more.

## False alarms

On 12 machines that no model had trained on, 0.4% of healthy days were flagged. The price of that care is that it caught
49.5% of the faulty days, most of them on loudness changes under 1 dB, and waits about 6 readings before it speaks. On 15
newer sets of recordings (DCASE 2022) that did not hold: the same rule flagged 24% of healthy days, and 39% when speed,
load or background had changed. None of this was measured in a real shed.

## Air compressors

On 9.4 hours of a real air compressor, recorded in its own factory, the live check was no better than guessing: it caught
5 of 21 unhealthy recordings and gave a false alarm on 2 of 5 healthy ones. The live check listens for loudness, and
this machine's faults change the tone. A check of the tone was tried and also alarmed on healthy machines, so it is not in
the app.

## Noisy sheds and neighbours

Recordings of 7 real machines were mixed into one shed on a computer. There the right machine was named 99.8% of the time, and a healthy
neighbour was also blamed 6.5% of the time. The loudest copy of a sound wins, because a sound is strongest next to the
machine that makes it. Quiet faults are often missed: only 22% were caught in that test.

## The benchmark score

On the DCASE 2020 sound benchmark, our benchmark model averages 94.8 AUC over 3 training runs. The official baseline is
75.5 and the 2020 winner is 95.5. That holds only for machines it had trained on; on 12 it had never heard it averages
79.0 over 3 runs. This model is not in the live app, which uses a simpler loudness check.

## How the agent was tested

With IBM Granite running live on one computer, the agent passed 54 of 54 test scenarios in the demo factory, and no
action got past the owner's approval. That was one run, on one computer, with demo readings.

## What it cannot do

It cannot stop a machine, give an exact breakdown date, or name the fault from phone sound alone without the owner's
word. Loud, steady faults are easier to catch than quiet ones. There is no Android app yet.
