# More real data (6 Dec 2026)

Until now the detectors were trained on 100 normal clips per DCASE machine (about a tenth of what DCASE
publishes) and early warning was checked on 4 bearing failures (NASA IMS). This adds the rest of the public
data that fits Dhadkan, all real recordings from labs, none simulated. The numbers it produces are in
[DATA_MORE_RESULTS.md](DATA_MORE_RESULTS.md), generated from the run records.

## What is added

| set | what | used for | size (download) | licence |
|---|---|---|---|---|
| DCASE 2020 Task 2 dev, full train split ([Zenodo 3678171](https://zenodo.org/records/3678171)) | every normal training clip of fan / pump / slider / valve IDs 00-06 (~13k clips, was 1,600) | training the autoencoders and the per-machine detectors | ~3.7 GB more (13,119 clips in the zips, 1,600 already here), read out of the zips with HTTP range requests | CC BY-NC-SA 4.0 (non-commercial) |
| DCASE 2020 Task 2 **evaluation** IDs 01 / 03 / 05: additional training set ([Zenodo 3727685](https://zenodo.org/records/3727685)), evaluation test set ([Zenodo 3841772](https://zenodo.org/records/3841772)), ground truth ([Zenodo 3951620](https://zenodo.org/records/3951620)) | 12 machines no model was trained on: normal training clips + labelled test clips | a clean held-out test: each machine is fitted only on its own normal clips and scored on the official labels | ~3.4 GB (Zenodo file sizes for the 4 machine types) | CC BY-NC-SA 4.0 (non-commercial) |
| FEMTO-ST PRONOSTIA ([NASA PCoE repository](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/), data set 10) | 17 bearings run to failure (6 learning + 11 full test runs), horizontal accelerometer, 25.6 kHz | choosing the alarm rule (learning set) and checking it (test set) | one zip from the NASA S3 bucket | NASA repository: public, acknowledge the repository and donors; cite Nectoux et al., IEEE PHM 2012 |
| XJTU-SY ([author's page](https://github.com/WangBiaoXJTU/xjtu-sy-bearing-datasets)) | 15 bearings run to failure under 3 speed / load conditions, 25.6 kHz | checking the alarm rule (all held out) | author's mirrors (Dropbox, Google Drive, MEGA, ...) | "publicly available and anyone can use them"; cite Wang, Lei, Li, Li, IEEE Trans. Reliability 69(1), 2020. No formal licence named. |

Kept as they were: MIMII (+6 / -6 dB), MIMII DUE gearbox, NASA IMS, CWRU.

Not added (yet), from the finale audit's list: DCASE 2022-24 (different machine types and domain-shift
splits; worth it next), Paderborn, MaFaulDa / Ottawa 2023, the smartphone motor set. Each needs its own
loader and a licence check.

**Non-commercial note.** The whole DCASE 2020 set, development and evaluation IDs, is CC BY-NC-SA 4.0. The
evaluation IDs are used here only to measure the detectors, and nothing trained ships from them (the per-machine
models fitted on them live in the evaluation run only). The sound models in the repo and the fan and pump demo clips
do come from the development IDs. If Dhadkan is sold, replace those first: the original MIMII release
([Zenodo 3384388](https://zenodo.org/records/3384388)) is CC BY-SA 4.0, or use our own recordings.

## Commands

```
make data-more       # or .\dev.ps1 data-more   (resumable; skips what is already there)
make more-data       # or .\dev.ps1 more-data   (the whole before/after run, below)
```

`more-data` runs, in order:

1. `DHADKAN_TRAIN_PER_ID=100 python -m edge.compare`: the per-machine detectors with the 16 Nov amount of
   training data and the 16 Nov autoencoders, now also scored on the unseen evaluation machines ("before").
2. `python -m edge.train`: retrains the autoencoders on the full training split (new `edge/models/*`,
   new `docs/runs/eval_*.json`, same official test clips as the 16 Nov record).
3. `python -m edge.compare`: the same comparison with all training data and the new autoencoders ("after").
   The detector set the dashboard uses is whatever this run chooses on the selection units.
4. `python -m edge.bearings`: early warning on every run-to-failure bearing (rule chosen on IMS + FEMTO
   learning set, reported on FEMTO test + XJTU-SY).
5. `python -m edge.results` and `python -m edge.before_after`: RESULTS.md and DATA_MORE_RESULTS.md.

Disk: about 7 GB more audio under `data/raw` (git-ignored), plus the two bearing sets (their sizes are logged
at download, before unpacking). Training time grows with the data: the 16 Nov run
took 19 min on 100 clips per machine.
