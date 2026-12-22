# Dhadkan on DCASE 2020 Task 2, scored the official way

Dhadkan's sound model, trained only on recordings of healthy machines, beats the official DCASE 2020 Task 2
baseline on all four machine types we hold (fan, pump, slider, valve). On the evaluation machines its
4-type mean AUC is 94.8 against the baseline's 75.5. The 2020 winner scored 95.5 on the same four types.
Our mean pAUC (88.2) is above the winner's (86.7). Both are the average of 3 training runs, which gave 94.6, 93.7
and 95.9 AUC. (Until 22 Dec 2026 this page quoted the first run alone, as 94.7.)

**These scores are for machines whose own normal recordings were in the training**, as the challenge allows. On a
machine the model has never heard, it scores 79.0 (mean of 3 runs), and it is not in the live app
([below](#a-machine-the-model-has-never-heard)).

Records: `docs/runs/idclf_3seeds_20261222T144352Z.json` (the headline: 3 runs, every machine ID),
`docs/runs/idclf_s0e20_20261208T204142Z.json` (first run, every score variant),
`docs/runs/dcase_ensemble_20261208T204844Z.json` (the choice on dev, then eval),
`docs/runs/dcase_before_20261208T204956Z.json` (the existing detectors under the same scorer).
Code: `edge/dcase_official.py`, `edge/idclf.py`, `edge/bench_ensemble.py`. Run it with `make bench` (or
`.\dev.ps1 bench`), which needs `requirements-bench.txt` (PyTorch).

## Protocol (the challenge's own)

- **Normal clips only.** Every model is trained on the normal training clips: the development IDs
  00/02/04/06 plus the challenge's "additional training dataset" (normal clips of evaluation IDs
  01/03/05). No anomalous clip is used to train, tune or choose anything.
- **AUC and pAUC per machine ID**, averaged over the IDs of a type. pAUC uses max_fpr 0.1, computed as the
  baseline code computes it (`edge/scoring.pauc`). Development = IDs 00-06 test split; evaluation = IDs
  01-05 test split with the published ground truth.
- **Choose on dev, score eval once.** The score variant (or combination of variants) with the best mean
  development pAUC is chosen by code (`edge/bench_ensemble.py`). The evaluation numbers of that choice are
  the headline. The model of the last epoch is used, and no epoch is picked by any test score.
- **4 of 6 types.** The challenge also has ToyCar and ToyConveyor, which we have not downloaded. So every
  mean here, ours and the published ones, is over fan / pump / slider / valve.
- Alarm level for recall and false alarms: the 95th percentile of each machine's 50 held-out normal
  training clips (never trained on).

## Method

A machine-ID classifier, following the 2020 winner (Giri et al.,
[paper](https://dcase.community/documents/workshop2020/proceedings/DCASE2020Workshop_Giri_65.pdf)). One
MobileNetV2 (width 0.5, trained from scratch) per machine type learns to tell its 7 machines apart from
64-frame patches of a 128-band log-mel. Each machine's mel axis is also warped by exponents 0.95 and 1.05,
and each warped version is a class of its own. Trained 20 epochs, AdamW with a one-cycle learning rate,
on the Apple M4 GPU: 92 minutes for all four types.

The chosen score is **k-NN on the network's embedding**: the cosine distance from a clip's mean embedding
to the nearest of up to 400 normal training clips of the same machine. The other variants are in the
record. Minus the log-probability of the true ID (Giri's score) also beats the baseline on every type, at
91.2 mean AUC.

## Results: evaluation machines (AUC / pAUC, %)

| system | fan | pump | slider | valve | mean (4 types) |
|---|---|---|---|---|---|
| **Dhadkan ID classifier, k-NN on embedding (chosen on dev), mean of 3 runs** | **94.3 / 87.4** | **92.6 / 84.6** | **95.2 / 88.5** | **96.9 / 92.4** | **94.8 / 88.2** |
| Spread between the runs (standard deviation) | 0.1 / 0.8 | 1.8 / 2.0 | 2.4 / 3.9 | 0.3 / 0.7 | 1.1 / 1.2 |
| Dhadkan ID classifier, minus log-prob of true ID (first run) | 89.9 / 84.2 | 90.9 / 82.9 | 92.4 / 86.1 | 91.7 / 87.0 | 91.2 / 85.1 |
| Dhadkan before: `rms` loudness detector (the dashboard's) | 85.4 / 82.6 | 62.1 / 69.4 | 77.2 / 75.4 | 79.2 / 80.2 | 76.0 / 76.9 |
| Dhadkan before: autoencoder | 52.3 / 51.5 | 67.0 / 58.3 | 70.5 / 55.6 | 38.0 / 48.8 | 57.0 / 53.5 |
| DCASE 2020 official baseline | 82.8 / 65.8 | 82.4 / 64.1 | 79.4 / 58.9 | 57.4 / 50.8 | 75.5 / 59.9 |
| Rank 1: Giri_Amazon_task2_2 | 94.5 / 84.3 | 93.7 / 81.7 | 97.6 / 89.7 | 96.1 / 90.9 | 95.5 / 86.7 |
| Primus_CP-JKU_task2_2 | 96.8 / 95.2 | 97.8 / 92.2 | 97.3 / 88.7 | 90.2 / 86.7 | 95.5 / 90.7 |

The runs: 94.6 / 87.8, 93.7 / 87.3 and 95.9 / 89.6. All three beat the baseline on every type, and choosing on the
development machines alone picks the same score (k-NN on the embedding) in each.

Versus the baseline (AUC points): fan +11.5, pump +10.2, slider +15.8, valve +39.5.
Versus rank 1 (AUC points): fan -0.2, pump -1.0, slider -2.5, valve +0.7. pAUC is above rank 1 on fan, pump
and valve, and 1.3 points below on slider.

At the alarm level (95th percentile of held-out normals), on evaluation machines, first run: recall 77 / 75 / 73 / 84%
with false alarms 6.7 / 5.3 / 5.3 / 5.3% (fan / pump / slider / valve).

## Results: development machines (AUC / pAUC, %)

| system | fan | pump | slider | valve | mean (4 types) |
|---|---|---|---|---|---|
| Dhadkan ID classifier, k-NN on embedding, mean of 3 runs | 84.2 / 77.2 | 85.9 / 79.1 | 93.7 / 79.9 | 98.8 / 95.3 | 90.7 / 82.9 |
| Dhadkan before: `rms` | 94.5 / 90.6 | 79.5 / 73.4 | 80.5 / 80.0 | 76.9 / 77.2 | 82.8 / 80.3 |
| Dhadkan before: autoencoder | 57.9 / 51.9 | 67.8 / 60.2 | 84.6 / 69.3 | 65.1 / 51.4 | 68.9 / 58.2 |
| DCASE 2020 official baseline | 65.8 / 52.5 | 72.9 / 60.0 | 84.8 / 66.5 | 66.3 / 51.0 | 72.4 / 57.5 |
| Giri et al., best ensemble (paper, Table 2) | 82.4 / 78.2 | 87.6 / 82.4 | 97.3 / 88.0 | 98.5 / 94.9 | 91.4 / 85.9 |

On development fan, the plain loudness detector (`rms`, 94.5) is better than the classifier (84.2): DCASE's
development fan anomalies are mostly louder. A per-type choice of members (k-NN + Mahalanobis + loudness for
fan) raises development fan to 88.6, but on the 4-type mean it is no better on eval (94.6 vs 94.7, first run), so the
single chosen system stays the headline.

## A machine the model has never heard

A new customer's machine is not in anyone's training set. So on 22 Dec 2026 we trained one model per type on IDs
00/02/04/06 only and tested it on IDs 01/03/05, which it had never heard (12 machines). Each new machine gives
only a few normal clips, used as the k-NN's reference. Loudness (`rms`) learns from the same clips. The
last two rows are models from another machine type, and the model that had the machine in its training (first run
only). The classifier row is the mean of 3 training runs, ± their standard deviation; loudness has no training, so it
has no spread. Mean over the 4 types, AUC / pAUC in %:

| normal clips per new machine | 25 | 50 | 400 |
|---|---|---|---|
| **ID classifier, machine never heard, type known** | 77.8 ± 4.0 / 67.4 ± 1.2 | **79.0 ± 4.2 / 68.4 ± 1.2** | 82.7 ± 4.2 / 70.9 ± 1.6 |
| `rms` loudness (in the live app) | 78.3 / 76.8 | 77.8 / 76.8 | 77.7 / 76.8 |
| ID classifier trained on another type (mean of the 3 other types) | 67.7 / 57.2 | 69.1 / 58.0 | 72.6 / 60.3 |
| ID classifier that had trained on this machine | 93.2 / 86.9 | 93.6 / 87.1 | 94.6 / 87.8 |

At an alarm level set from the new machine's own reference clips, single clips, faulty caught / false alarms in %:

| normal clips per new machine | 25 | 50 | 400 |
|---|---|---|---|
| ID classifier, machine never heard (mean of 3 runs) | 40.8 / 6.7 | 41.1 / 5.6 | 45.7 / 4.8 |
| `rms` loudness | 52.4 / 4.2 | 55.0 / 4.1 | 56.6 / 4.4 |

The runs, at 50 clips: 81.8 / 69.1, 81.1 / 69.1 and 74.1 / 67.0. (Until the other two finished, this page quoted the
first run alone, 81.8, which turned out to be the best of the three.)

By machine type, at 50 clips, AUC / pAUC in %:

| | fan | pump | slider | valve |
|---|---|---|---|---|
| ID classifier, machine never heard (mean of 3 runs) | 74.6 / 66.3 | 74.4 / 59.4 | 80.0 / 66.7 | 86.9 / 81.3 |
| `rms` loudness | 85.2 / 82.4 | 68.6 / 69.5 | 77.5 / 75.0 | 79.8 / 80.3 |

**So the live app keeps loudness plus the cross-check.** Overall (AUC) the two are level at 25 and 50 clips: about 1
point apart, while the runs differ by up to 8. At 400 clips the classifier is 5 points ahead. Where false alarms are rare (pAUC, and at the alarm level) loudness is ahead in every
run: it catches more with fewer false alarms at 25 and 50 clips, and catches more at a similar false-alarm rate at
400. What hurts is not having trained on the machine, more than having few clips. At 50 clips the classifier has the
higher AUC on 5 or 6 of the 12 machines, depending on the run, so combining the two may help. That is an idea from
looking at these results, not a result: it needs tuning on the even IDs and a check on data not used here.

Limits: 3 test machines per type, one lab dataset. The 25 and 50 clip rows average 20 random picks, and the same picks
are used in every run, so the ± is training luck only, not how much machines differ.
Record: `docs/runs/idclf_lmo_3seeds_20261222T180520Z.json` (3 runs, every machine, with the SHA-256 of each run's own
record) and `docs/runs/idclf_lmo_20261222T090515Z.json` (the first run in full). The last two rows of the first table
come from a separate test whose record (143 KB) is not in the repo. Code: `edge/idclf_newmachine.py lmo` and `transfer`.

## What this does and does not show

- It does show that Dhadkan's machine-sound model beats the official baseline on every machine type we hold,
  under the challenge's rules, and comes within a point of the 2020 winner on the 4-type mean AUC.
- Three runs, which differ by up to 2.1 AUC points; the baseline paper reports 10. Quote the average, not the best
  run. The spread shows training luck only, not how it would do in a real factory. Do not call it
  "state of the art": the winner is still ahead on mean AUC, and later DCASE editions (2021-2024) use harder
  domain-shift tasks this does not test.
- This is a benchmark model. The live dashboard still scores readings with its own detectors
  (`get_machine_health` is unchanged), because on a machine it has not trained on this model raises worse alarms.
- Do not mix in `edge/classify.py`'s supervised ensemble (82.7%). It trains on anomalous development clips,
  which DCASE does not allow, and it pools machines into one AUC.

Published numbers: baseline development from [Koizumi et al. 2020, Table 1](https://arxiv.org/abs/2006.05822)
(mean of its per-ID rows); evaluation baseline and teams from the
[official results page](https://dcase.community/challenge2020/task-unsupervised-detection-of-anomalous-sounds-results).
Checked 8 Dec 2026.
