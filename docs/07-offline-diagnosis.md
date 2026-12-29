# Offline diagnosis that shows its reasons

> **Changed on 29 December 2026.** The rule now whitens the signal first and uses a limit of 25x instead of 150x. This page describes the
> first version and keeps its numbers; `python src/validate.py --plain` still produces them. Current results: [page 8](08-generalisation.md).

## Goal

A factory or power plant often can't send its data to a cloud, and a technician won't trust "inner race, 0.91"
without a reason. [`src/diagnose.py`](../src/diagnose.py) runs on a laptop without internet, needs no training
data, and says why:

```bash
python src/diagnose.py data/raw/105.mat --fs 12000 --rpm 1797 --html report.html
```

It reads `.mat`, `.npy`, `.npz` and `.csv`. The HTML report is one file with its plots inside. Given several files it prints
one line for each.

The shaft speed has to be right: CWRU file 133 turns at 1725 rpm, and with 1797 the answer becomes "part unclear". If the
speed is only known within 4 %, `--find-speed` reads it from the signal. It looks for the speed whose multiples 1x to 6x stand
out most in the plain spectrum. On all 22 CWRU recordings, starting from 1760 rpm each time, it was within 0.1 % of the
speed given in the data. On MFPT no such lines are strong enough, and it says so instead of guessing.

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
envelope features), a small CNN on the same CWRU splits: one motor load held out, then one defect size held out.

Mean of the per-class accuracies, averaged over three training seeds (they gave the same scores). Always answering one class scores 25 %.

| Held out | Physics (no training) | RF 17 | RF envelope | CNN |
|---|---|---|---|---|
| Load, mean of 0-3 HP | 74.3 % | 100 % | 100 % | 100 % |
| Defect size 0.007" | 75.0 % | 100 % | 94.4 % | 100 % |
| Defect size 0.014" | 50.0 % | 50.0 % | 50.0 % | 50.0 % |
| Defect size 0.021" | 80.6 % | 50.0 % | **100 %** | 50.0 % |
| Defect size, mean | 68.5 % | 66.7 % | **81.5 %** | 66.7 % |

**What the physics rule gets right, in 1 s blocks over all loads and sizes:**

| True condition | Right | Otherwise |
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
  at most 62x the noise floor and all but two right ones at least 252x, so the report says "damaged part unclear"
  below 150x. That limit was chosen after seeing these results; it is tested on other machines [below](#two-machines-it-had-never-seen).
  The table above scores the plain rule without it.
- **Small sample.** Each defect size has one recording per fault. One recording that goes wrong moves a score by
  25 points, so differences of that size are hints, not proof.

### Letting the two check each other

They fail in different places, so an answer that both give should be worth more. Here the forest on envelope features and the
rule (with its 150x limit) must agree, otherwise the answer is "not sure". Share of all blocks:

| Held out | Right | Wrong | Not sure | Forest alone, wrong |
|---|---|---|---|---|
| Load, 0 to 3 HP | 71 to 75 % | 0 % | 25 to 29 % | 0 % |
| Defect size 0.007" | 69.0 % | 0 % | 31.0 % | 6.9 % |
| Defect size 0.014" | 6.9 % | 0 % | 93.1 % | 62.1 % |
| Defect size 0.021" | 69.0 % | 0 % | 31.0 % | 0 % |

No wrong answer is left. The price is that every ball fault ends up as "not sure", because the rule never confirms one. The 150x
limit was set on this same data, so the zero is flattering. A fair number needs a rig with enough recordings to train the
forest and test both.

## Two machines it had never seen

[`src/validate.py`](../src/validate.py) runs the rule on MFPT and SpectraQuest recordings. Frequency band, tolerance and the 150x
limit stayed as they were set on CWRU. Blocks of 1 s:

| | Recordings | Blocks | Right | Wrong part | Unclear | Missed |
|---|---|---|---|---|---|---|
| MFPT inner race | 7 | 21 | 21 | 0 | 0 | 0 |
| MFPT outer race | 10 | 39 | 38 | 0 | 1 | 0 |
| MFPT healthy | 3 | 18 | 18 | 0 | 0 | 0 |
| SpectraQuest inner race | 4 | 108 | 62 | 0 | 16 | 30 |
| SpectraQuest outer race | 4 | 91 | 0 | 0 | 47 | 44 |
| SpectraQuest ball | 4 | 134 | 0 | 0 | 0 | 134 |
| SpectraQuest healthy | 4 | 136 | 78 | 0 | 58 | 0 |

**The limit held.** In 547 blocks the rule never named a wrong part. Blocks from one recording resemble each other, so this is
36 recordings' worth of evidence and not 547.

**On SpectraQuest it is close to useless.** It finds the inner race fault at three of four speeds and nothing else. "Unclear" on
43 % of the healthy blocks means that answer can't be used as an alarm. I looked at the envelope spectra afterwards to see why:

- The outer race peak is at 3.02 to 3.04 times the shaft speed, the geometry predicts 3.09. That is 1.5 to 2 % off, and the rule
  looks only 1.5 % to each side. The shaft speed is not the reason: `--find-speed` finds it within 0.3 % of the nominal value,
  and using it changes almost nothing (63 instead of 62 inner race blocks, outer race still none). Slip or rounded
  dimensions are left.
- 3.0 times the shaft speed is also the third shaft harmonic, which is strong on this rig even with a healthy bearing.
- The ball recordings have their strongest peak at 0.76 times the shaft speed, which is twice the cage frequency. The rule
  doesn't look there.

I have not changed the rule to fit, because then this data would no longer be a test. The cage frequency is the next thing to
try, and it needs a third dataset to be judged on.

## Two ideas that did not help

Both were tried on CWRU only, to get the ball faults:

- **Choosing the frequency band from the signal.** I ran ten bands from 0.5 to 5.4 kHz. The median ball peak never got above 11x
  the noise floor in any of them, and one healthy recording reached 15x. There is no band to choose.
- **Cepstrum prewhitening** (rejected too early, [see page 8](08-generalisation.md)), which flattens the spectrum before the envelope. It found 5 of 60 ball blocks instead of 2 and
  weakened the inner race peaks so much that more than half fell below 150x.

## UniFault, not run yet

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
