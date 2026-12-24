# Phase 4: TinyML on ESP32

**Status:** 🟨 Model exported to C and tested, Grafana alert done · on-device run waits for hardware

## Goal

Run the classifier on the device itself and raise an alarm without the laptop doing any ML.

## Steps

### 12. Train a small model ✅ (on CWRU data) · ⏳ retrain on own data

[`src/train_edge.py`](../src/train_edge.py): Random Forest, **10 trees, depth ≤ 6**, on the 12 edge features
of CWRU recordings converted to ADXL345 conditions. Small on purpose so it fits in ESP32 flash with room
to spare. Accuracy is measured **leave-one-load-out**: train on three motor loads, test on the fourth.

| Load held out | 0 HP | 1 HP | 2 HP | 3 HP | Mean |
|---|---|---|---|---|---|
| Accuracy | 75.9 % | 75.8 % | 100 % | 81.6 % | **83.3 %** |

Lower than Phase 1's 100 % because the fault signature is weak below 1600 Hz. Expected, and the reason the
device reports its confidence.

**On my own data:** [`src/train_own.py`](../src/train_own.py) trains the same small forest on `data/own/`.

```bash
python src/train_own.py             # report
python src/train_own.py --export    # write model.c, then flash
```

It holds out whole sessions, never single windows, because neighbouring windows are nearly identical. It also
holds out whole fan speeds, which is the first half of the robustness test (step 14). The score is the mean of
the per-class accuracies, so always answering "normal" gives 0.50, not a flattering number.

The class list is generated together with the model (`model_classes.h`, `be_class_names`). It used to be fixed
at 4 in the firmware, and a 2-class model would have been labelled wrongly.

### 13. Deploy to the ESP32 ✅ C code · ⏳ hardware

`tree_to_c()` turns each scikit-learn tree into nested `if (feat[9] <= -1.03f) { … }` code;
`export()` writes [`model.c`](../firmware/lib/bearing_edge/model.c) with `be_predict()`, which averages the
10 trees' class probabilities. A 40-line exporter instead of `micromlgen`: no dependency, and I know
exactly what it generates.

The device publishes `label` + `confidence` with every window. Grafana's **"Bearing fault"** alert
([`rules.yml`](../grafana/provisioning/alerting/rules.yml)) fires when more than half of a node's windows in
the last minute are faults, held for 30 s, so one wrong window never pages anyone.

### 14. Robustness test ⏳ hardware

Change fan speed (LM2596 voltage) and sensor mounting. Does the model hold, or does it fail like Phase 1
did under defect-size change?

## Results

| | |
|---|---|
| Model size | 14.5 kB of C source, no heap allocation |
| C model vs scikit-learn | probabilities equal to < 10⁻⁷, labels 100 % identical |
| End to end (raw → C features → C model), outer race recording | > 90 % `outer` (test threshold), see `tests/test_edge.py` |
| Alert, simulated node | fires on inner race data, clears on normal data |

| Condition (own fan) | Accuracy | Notes |
|-----------|----------|-------|
| Same as training | ⏳ | |
| Different speed | ⏳ | |
| Sensor re-mounted | ⏳ | |

Inference time and RAM on the ESP32: ⏳ hardware.

## What went wrong

_Filled in after the hardware run._

## Next

→ [Phase 5: Field-ready](05-field-ready.md)
