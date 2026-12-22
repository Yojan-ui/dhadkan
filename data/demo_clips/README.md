# Demo clips shipped with the repo

The 180 ten-second recordings the dashboard's machines replay (56 MB), so a server build never depends on a
download from Zenodo (the Render build's download failed on 16 Dec 2026). The Dockerfile copies them into
`data/raw/` before `python -m data.real demo`, which then only fetches what is still missing.

- `dcase2020/{fan,pump}/test/`: DCASE 2020 Challenge Task 2 development set (MIMII-based), IDs 00 and 02, the
  first 15 normal and 15 anomalous test clips each. Koizumi et al. / Purohit et al., licence CC BY-NC-SA 4.0
  (non-commercial), https://zenodo.org/records/3678171
- `mimii_due/gearbox/source_test/`: MIMII DUE gearbox, sections 00-02, the first 10 normal and 10 anomalous
  source-domain test clips each. Tanabe et al., licence CC BY-SA 4.0, https://zenodo.org/records/4740355

Real recordings; the factories, owners and machines they are played as are SIMULATED.
