# What holds on a bearing nobody has seen?

29 December 2026. No hardware: every number comes from public recordings. Repeat with `python src/validate.py`,
`python src/validate.py --plain` and `python src/validate_edge.py`.

## The rule: whitening before the envelope

The old rule compared the envelope peak with 150 times the noise floor. Steady tones of a machine (shaft, motor) can beat against
each other inside the envelope band and make strong peaks that have nothing to do with a bearing. **Cepstrum pre-whitening** gives every
frequency the same magnitude, so steady tones disappear and slipping bearing clicks stay
([Borghesani et al. 2013](https://doi.org/10.1016/j.ymssp.2012.11.001)).

[An earlier note](07-offline-diagnosis.md#two-ideas-that-did-not-help) dropped this idea because half of the inner race peaks fell below 150x. That
was the wrong comparison: whitening lowers wrong peaks far more than right ones, so the limit has to move with it. On the CWRU drive-end
recordings right answers are now at least 47x and wrong ones at most 13x (before: 252x against 74x, with 33 wrong peaks instead of 1). The new
limit is 25x.

**How it was tested.** Method and limit were chosen on drive-end recordings only and [committed](https://github.com/aemresrbyk/bearing-pulse/commits/improve/diagnosis-and-bridge)
before the first fan-end recording was evaluated: another bearing (SKF 6203) and another sensor, 37 recordings. MFPT and SpectraQuest are weaker
evidence, because the failure of the old rule there was known.

Blocks of 1 s, old rule → new rule:

| | Blocks | Right | Wrong part | Unclear | Missed |
|---|---|---|---|---|---|
| **Fan end, healthy** | 35 | **0 → 33** | **30 → 0** | 5 → 2 | |
| Fan end, inner race | 120 | 108 → 107 | 2 → 8 | 10 → 5 | 0 → 0 |
| Fan end, outer race | 90 | 64 → 90 | 0 → 0 | 26 → 0 | 0 → 0 |
| Fan end, ball | 120 | 0 → 1 | 0 → 1 | 22 → 9 | 98 → 109 |
| MFPT, healthy | 18 | 18 → 18 | 0 → 0 | 0 → 0 | |
| MFPT, inner race | 21 | 21 → 21 | 0 → 0 | 0 → 0 | 0 → 0 |
| MFPT, outer race | 39 | 38 → 31 | 0 → 0 | 1 → 8 | 0 → 0 |
| SpectraQuest, healthy | 136 | 78 → 119 | 0 → 1 | 58 → 16 | |
| SpectraQuest, inner race | 108 | 62 → 74 | 0 → 0 | 16 → 9 | 30 → 25 |
| SpectraQuest, outer race | 91 | 0 → 36 | 0 → 0 | 47 → 14 | 44 → 41 |
| SpectraQuest, ball | 134 | 0 → 0 | 0 → 0 | 0 → 1 | 134 → 133 |

- **The old claim "it never named the wrong part" was wrong.** It held on the two rigs tested then. On the healthy fan-end bearing the old rule
  named a damaged part in 30 of 35 blocks.
- **The new rule is not free of errors either:** 10 wrong parts in 912 blocks.
- **It lost something:** 7 more MFPT outer race blocks are "unclear".
- **Ball faults stay invisible.** 1 right block in 254.
- Blocks of one recording resemble each other. This is evidence from 73 recordings on three rigs, not from 912 independent tests.

### A wrong speed in the dataset

6 of the 8 wrong inner race answers come from one file, `279.mat`. It states 1732 rpm. The vibration says 1774, and the load of that file (1 HP) belongs
to 1772. With `--find-speed` the wrong answers on the fan end drop from 9 to 3. The table above keeps them, because the test was
defined with the speed from the file. `diagnose.py` now warns when the given speed and the signal differ by more than 1 %.

## The model on the chip

83.1 % was measured with one motor load held out. The same damaged bearings were in training, so it says little about a new one.
Balanced accuracy (guessing: 25 %, on MFPT 33 %), now with the sensor's own noise (16.5 mg, estimated from the datasheet):

| Test | Balanced accuracy | |
|---|---|---|
| Same bearings, unseen load, mean of four | 82.1 % | |
| Unseen bearing, 0.007 / 0.014 / 0.021" | 36.0 / 30.6 / 31.1 % | |
| Same rig, fan-end bearing | 51.7 % | |
| **MFPT** | **16.0 %** | every healthy window is called damaged |
| **SpectraQuest** | **31.5 %** | 77 % of healthy windows are called damaged |

**The model on the ESP32 cannot name damage on a machine it was not trained on.** It shows that the chain from sensor to dashboard works. The
sensor sees nothing above 1600 Hz, and band energies describe the rig more than the bearing.

## What the same features can do

Ask an easier question: *has this machine changed since it was healthy?* No fault classes, only the distance (Mahalanobis) from the machine's own
healthy windows. Alarm limit: 1.5 times the 99 % quantile of the healthy windows.

| | False alarms, known load and speed | False alarms, **unseen** load or speed | Damaged windows found |
|---|---|---|---|
| CWRU drive end | 0 % | 15.7 % | 96 to 98 % |
| CWRU fan end | 0 % | 43.5 % | 100 % |
| MFPT | 0 % | 0 % | 100 % |
| SpectraQuest | 0 % | 24.3 % | 90 % |

This also finds the ball faults. Two warnings:

- The first column splits each healthy recording in time, so test and baseline were recorded minutes apart. The second column is closer to reality.
- To damage a bearing, the rigs were taken apart. Part of what is "found" may be the reassembly and not the damage. Only a machine that wears
  while it is being watched can settle that.

Consequence for the fan rig: record healthy runs at **every** speed first, and use the distance as the alarm. It is not in the firmware yet.
