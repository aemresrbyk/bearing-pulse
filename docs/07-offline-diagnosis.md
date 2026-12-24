# Offline diagnosis that shows its reasons

**Status:** Code done and tested on synthetic signals · benchmark on CWRU data not run yet

## Goal

A factory or power plant often can't send its data to a cloud, and a technician won't trust "inner race, 0.91"
without a reason. [`src/diagnose.py`](../src/diagnose.py) runs on a laptop without internet, needs no training
data, and says why:

```bash
python src/diagnose.py data/raw/105.mat --fs 12000 --rpm 1797 --html report.html
```

It reads `.mat`, `.npy`, `.npz` and `.csv`. The HTML report is one file with its plots inside.

## How it decides

1. **Geometry gives the frequencies.** Balls, diameters and shaft speed give BPFO, BPFI and 2×BSF.
2. **Envelope spectrum** (band-pass, Hilbert, FFT), averaged over 1 s blocks so noise peaks flatten out.
3. **Is there a peak where geometry says?** The strongest bin within 1.5 % is compared with the noise floor around it.
4. **How surprising is it?** In plain noise an averaged spectrum bin follows a Gamma distribution, which gives the
   chance of seeing such a peak by luck. Below 1 in 10 000 it counts as a signature.

The basic frequency must stand out by itself. Harmonics are only shown: 3×BPFO and 2×BPFI are 0.7 % apart on this
bearing, so a harmonic alone can point to the wrong part.

## When it refuses

- **Sample rate too low.** At the ADXL345's 3200 Hz the ringing was never recorded, so it stops with an error.
- **No peak:** it says "no signature found", not "healthy".

## Tested so far (synthetic signals, `tests/test_own.py`)

| | |
|---|---|
| Simulated clicks in noise, 10 per fault type | 30 / 30 right |
| Pure noise, 300 recordings each of 1 s and 5 s | 0 false alarms |
| Right defect, wrong shaft speed | no signature reported |

These show the code does what it should. They are not an accuracy: real machines have other peaks than noise.

## Benchmark

[`src/benchmark.py`](../src/benchmark.py) compares this rule with a Random Forest (17 features, or only the 3
envelope features), a small CNN and UniFault on the same CWRU splits: one motor load held out, then one defect size held out.

| Held out | Physics | RF 17 | RF envelope | CNN | UniFault, scratch | UniFault, pretrained* |
|---|---|---|---|---|---|---|
| Load | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ |
| Defect size | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ |

### * Why UniFault gets an asterisk

[UniFault](https://arxiv.org/abs/2504.01373) is a transformer pretrained on many bearing datasets. The paper lists
CWRU among them and names only IMS, PU and CNC as kept out of pretraining. So the published weights have probably
seen the very recordings used as the test here, and a high score could be memory.

To keep the comparison honest, [`src/unifault.py`](../src/unifault.py) also trains the **same network from random
weights**. The gap between the two columns is what pretraining added, at most. A clean test of the pretrained model
needs data it has never seen, such as my own recordings from a faster sensor.

```bash
pip install torch
# download the "Tiny Model" checkpoint linked in github.com/emadeldeen24/UniFault
python src/benchmark.py --unifault path/to/pretrain-epoch=1.ckpt
```

Use a machine with an NVIDIA or Apple GPU: the full run trains UniFault 42 times (7 splits, 3 seeds, 2 versions).
`--seeds 1` cuts that to 14 for a first look.
