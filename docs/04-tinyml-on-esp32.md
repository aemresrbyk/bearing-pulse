# Phase 4: TinyML on ESP32

The model runs as C on the laptop and in the simulator, and the alerts work. Not run on the chip yet.

## Goal

Run the classifier on the device itself and raise an alarm without the laptop doing any ML.

## Steps

### 12. Train a small model

[`src/train_edge.py`](../src/train_edge.py): Random Forest, **10 trees, depth ≤ 6**, on the 12 edge features
of CWRU recordings converted to ADXL345 conditions. Small on purpose so it fits in ESP32 flash with room
to spare. Accuracy is measured **leave-one-load-out**: train on three motor loads, test on the fourth.

| Load held out | 0 HP | 1 HP | 2 HP | 3 HP | Mean |
|---|---|---|---|---|---|
| Accuracy (same bearings, [not a new machine](08-generalisation.md#the-model-on-the-chip)) | 75.0 % | 75.8 % | 100 % | 81.6 % | **83.1 %** |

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

### 13. Deploy to the ESP32

`tree_to_c()` turns each scikit-learn tree into nested `if (feat[9] <= -1.03f) { … }` code;
`export()` writes [`model.c`](../firmware/lib/bearing_edge/model.c) with `be_predict()`, which averages the
10 trees' class probabilities. I wrote the 40-line exporter myself instead of using `micromlgen`, so there is no dependency and I can test what it generates.

The device publishes `label` + `confidence` with every window. Grafana's **"Bearing fault"** alert
([`rules.yml`](../grafana/provisioning/alerting/rules.yml)) fires when more than half of a node's windows in
the last minute are faults, held for 30 s, so one wrong window never pages anyone.

A second alert, **"Node silent"**, fires when a node that reported in the last hour sends no status for a minute. Without it a
dead node looks exactly like a healthy machine. Both were tested with the simulator.

### 14. Robustness test

Change fan speed (LM2596 voltage) and sensor mounting. Does the model hold, or does it fail like Phase 1
did under defect-size change?

## Results

| | |
|---|---|
| Model size | 16.3 kB of C source, no heap allocation |
| C model vs scikit-learn | probabilities equal to < 10⁻⁷, labels 100 % identical |
| End to end (raw → C features → C model), outer race recording | > 90 % `outer` (test threshold), see `tests/test_edge.py` |
| Fault alert, simulated node | fires on inner race data, clears afterwards |
| Silent alert, simulated node | fires after the simulator stops |

| Condition (own fan) | Accuracy | Notes |
|-----------|----------|-------|
| Same as training | not measured | |
| Different speed | not measured | |
| Sensor re-mounted | not measured | |

Time per window on the ESP32: not measured yet. The node reports it as `analysis_ms` in its status message.

## What went wrong

Nothing to report before the hardware run.

## Next

[Phase 5: Field-ready](05-field-ready.md)
