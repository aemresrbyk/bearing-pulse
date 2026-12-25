# Offline diagnosis that shows its reasons

**Status:** Code done · benchmark run on CWRU data · UniFault not run yet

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

## Tests (synthetic signals, `tests/test_own.py`)

| | |
|---|---|
| Simulated clicks in noise, 10 per fault type | 30 / 30 right |
| Pure noise, 300 recordings each of 1 s and 5 s | 0 false alarms |
| Right defect, wrong shaft speed | no signature reported |

These show the code does what it should. They are not an accuracy: real machines have other peaks than noise.

## Benchmark

[`src/benchmark.py`](../src/benchmark.py) compares this rule with a Random Forest (17 features, or only the 3
envelope features), a small CNN and UniFault on the same CWRU splits: one motor load held out, then one defect size held out.

Mean of the per-class accuracies, one training seed. Always answering one class scores 25 %.

| Held out | Physics (no training) | RF 17 | RF envelope | CNN |
|---|---|---|---|---|
| Load, mean of 0-3 HP | 74.3 % | 100 % | 100 % | 100 % |
| Defect size 0.007" | 75.0 % | 100 % | 94.4 % | 100 % |
| Defect size 0.014" | 50.0 % | 50.0 % | 50.0 % | 50.0 % |
| Defect size 0.021" | 80.6 % | 50.0 % | **100 %** | 50.0 % |
| Defect size, mean | 68.5 % | 66.7 % | **81.5 %** | 66.7 % |

UniFault has not been run yet.

**What the physics rule gets right, in 1 s blocks over all loads and sizes:**

| True condition | Right | What it said otherwise |
|---|---|---|
| Inner race | 55 / 55 | |
| Outer race | 45 / 54 | all 9 misses are the 0.014" recording |
| Normal | 30 / 31 | one false alarm |
| Ball | **2 / 54** | 30 "no signature", 22 the wrong part |

What I take from it:

- **100 % under a new load is the easy test.** The same damaged bearings appear in training and test, only the
  load differs. A new defect size means a bearing the model has never seen, and there every method drops.
- **The CNN did no better than the forest on 17 features.** Three envelope features tied to bearing geometry carried
  over best. The choice of features mattered more than the size of the model.
- **Physics and learning fail in different places.** On the 0.014" inner race fault both forests said "ball" in 9 of 9
  blocks, while the physics rule was right in 9 of 9, because the BPFI peak is there and very strong.
- **The physics rule can't see ball faults here.** Worse, it sometimes named another part. Its wrong answers were
  at most 62x the noise floor and all but two right ones at least 252x, so the report now says "damaged part unclear"
  below 150x. That limit was chosen after seeing these results and needs a check on another machine. The table above
  scores the plain rule without it.
- **Small sample.** Each defect size has one recording per fault. One recording that goes wrong moves a score by
  25 points, so differences of that size are hints, not proof.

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
