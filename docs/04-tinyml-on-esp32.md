# Phase 4 — TinyML on ESP32

**Status:** 🟨 Model in C + Grafana alert done; on-device run needs hardware

## Goal

Run the classifier on the device itself and raise an alarm without the laptop doing any ML.

## Steps

### 12. Train a small model
Phase 1 method on the Phase 3 dataset. Keep it small (few trees, shallow depth) so it fits in ESP32 memory.

### 13. Deploy to the ESP32
Converted with my own exporter in `src/train_edge.py` (`tree_to_c()`): every tree of a small Random
Forest (10 trees, depth ≤ 6) becomes nested `if/else` C code in `firmware/lib/bearing_edge/model.c`,
~14.5 kB of source. No dependency, and `tests/test_edge.py` checks the C probabilities match sklearn
(difference < 1e-7). Chosen over `micromlgen` because 40 lines I can read and test beat a black box.
Device publishes `normal` / `fault` + confidence over MQTT → alarm panel in Grafana.

_GIF:_ `images/04-alarm.gif` (tape on blade → alarm fires)

### 14. Robustness test
Change fan speed / voltage / mounting. Does the model still work, or does it fail like in Phase 1 step 5b?

## Results

| Condition | Accuracy | Notes |
|-----------|----------|-------|
| Simulated: CWRU through an ADXL345 model, leave-one-load-out | 83.3 % (mean of 4) | 75.9 / 75.8 / 100 / 81.6 %; see HOW-IT-WORKS §2.3 |
| Same as training | | |
| Different speed | | |
| Sensor re-mounted | | |

- Model size / RAM used:
- Inference time:

## What went wrong

_…_

## Next

→ [Phase 5 — Field-ready](05-field-ready.md)
