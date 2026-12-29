# Data

The recordings are not in this repo. Download them into `data/raw/` (ignored by git).

## CWRU Bearing Data Center (Phase 1)

Source: https://engineering.case.edu/bearingdatacenter

Files used (12 kHz drive-end, 0.007" fault diameter):

| Condition | Load | File | Signal key |
|-----------|------|------|------------|
| Normal | 0 / 1 / 2 / 3 HP | 97 / 98 / 99 / 100 | `X097_DE_time` … |
| Inner race fault | 0 / 1 / 2 / 3 HP | 105 / 106 / 107 / 108 | `X105_DE_time` … |
| Ball fault | 0 / 1 / 2 / 3 HP | 118 / 119 / 120 / 121 | `X118_DE_time` … |
| Outer race fault (6:00) | 0 / 1 / 2 / 3 HP | 130 / 131 / 132 / 133 | `X130_DE_time` … |
| 0.014" faults (inner / ball / outer) | 0 HP | 169 / 185 / 197 | leave-one-severity-out (notebook 06) |
| 0.021" faults (inner / ball / outer) | 0 HP | 209 / 222 / 234 | defect-size shift (notebooks 05, 06) |

Download all of them:

```bash
mkdir -p data/raw && cd data/raw
for n in 97 98 99 100 105 106 107 108 118 119 120 121 130 131 132 133 169 185 197 209 222 234; do
  curl -fLO https://engineering.case.edu/sites/default/files/$n.mat
done
```

Notes:
- Normal baseline files **are** sampled at 48 kHz (verified: read as 48 kHz, their spectral peaks match the 12 kHz fault files). `src/bearing.py` resamples them with `scipy.signal.resample_poly(x, 1, 4)`.
- `99.mat` also contains `X098_*` keys, so always build the key from the file number.
- 98 and 99 have no RPM field; nominal 1772 / 1750 rpm is used.
- Shaft speed at 0 HP ≈ 1797 rpm.

## CWRU fan end (check of the diagnosis)

33 recordings of the other bearing of the same rig (SKF 6203: 8 balls, ball 0.2656", pitch 1.122"), signal key `X270_FE_time` …
Inner race 270-281, ball 282-293, outer race 294-297, 313, 315-318. Healthy: the `FE` signal of files 97-100.
`279.mat` states 1732 rpm, the vibration says 1774.

```bash
mkdir -p data/raw/fanend && cd data/raw/fanend
for n in $(seq 270 297) 313 315 316 317 318; do
  curl -fLO https://engineering.case.edu/sites/default/files/$n.mat
done
```

## MFPT (check of the diagnosis)

20 recordings: healthy, inner race, outer race. Shaft 25 Hz, 8 balls, ball 0.235", pitch 1.245". License CC BY-NC-SA 4.0.
Copy hosted by [MathWorks](https://github.com/mathworks/RollingElementBearingFaultDiagnosis-Data).

```bash
git clone --depth 1 https://github.com/mathworks/RollingElementBearingFaultDiagnosis-Data /tmp/mfpt
mkdir -p data/raw/mfpt && cp /tmp/mfpt/*_data/*.mat data/raw/mfpt/
```

## SpectraQuest (check of the diagnosis)

16 recordings at 12.8 kHz: healthy, inner race, outer race, ball, each at 1000 to 2500 rpm. MB ER-10K bearing, 8 balls, ball 0.34",
pitch 1.49". License CC BY 4.0, [doi 10.5281/zenodo.22705165](https://doi.org/10.5281/zenodo.22705165). The files with
combined faults (`CF_`) are not used.

```bash
mkdir -p data/raw/spectraquest && cd data/raw/spectraquest
for c in HB BF IRF ORF; do for r in 1000 1500 2000 2500; do
  curl -fL -o ${c}_${r}_SR12800.mat "https://zenodo.org/records/22705165/files/${c}_${r}_SR12800.mat?download=1"
done; done
```

## Own data (Phase 3 on)

Recorded from the ESP32 + ADXL345 node by `src/record.py` into `data/own/`, one `.npz` per run:

| Key | Meaning |
|---|---|
| `x` | samples in g, window mean already removed by the node |
| `lengths` | samples per gap-free segment (they add up to `len(x)`) |
| `fs`, `fs_measured` | nominal rate; rate by the node's clock (NaN if there was a gap) |
| `label`, `speed`, `note`, `node` | e.g. `imbalance`, fan voltage, free text, node name |
| `synthetic` | true if it came from the simulator |
