# Phase 3 — Edge features

**Status:** 🟨 Features in C, tested against NumPy; own dataset needs hardware

## Goal

Stop sending raw data. Compute features on the ESP32 and send only those — this is how real field devices save bandwidth and battery.

## Steps

### 10. Features on the ESP32
**Not** the Phase 1 features: the ADXL345 samples at most 3200 Hz (Nyquist 1600 Hz), so the 2–5 kHz
envelope band is out of reach. Instead, 12 cheap features per 1024-sample window: RMS, peak, crest
factor, kurtosis and 8 FFT band energies (200 Hz each, 0–1600 Hz, as shares of the total).
Python reference: `src/edge.py`. C version: `firmware/lib/bearing_edge/features.c`.
`tests/test_edge.py` compiles the C on the laptop and compares: largest difference 0.00002 (kurtosis,
float rounding). Still to do: the same comparison on the ESP32 itself.

### 11. Build my own labeled dataset
- **Normal:** fan running as-is
- **Fault (imbalance):** tape or a small weight on one blade
- Optional: different speeds / supply voltages

Record, label, save under `data/own/` (format documented in [`data/README.md`](../data/README.md)).

## Results

- Python vs. C on the laptop: max difference 0.00002 ✅
- Bandwidth: raw vs. features only (~3200 numbers/s vs. 12 numbers per 0.32 s window, to confirm on the device)
- Python vs. ESP32 feature mismatch:

## What went wrong

_…_

## Next

→ [Phase 4 — TinyML on ESP32](04-tinyml-on-esp32.md)
