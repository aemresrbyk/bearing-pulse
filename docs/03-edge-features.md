# Phase 3: Edge features

**Status:** 🟨 Features in C done and tested against NumPy · own dataset waits for hardware

## Goal

Stop sending raw data. Compute features on the ESP32 and send only those: this is how real field devices
save bandwidth and battery.

## The constraint that shapes everything

The ADXL345 samples at most **3200 Hz**, so it sees nothing above **1600 Hz** (Nyquist). The 2–5 kHz
resonance band behind Phase 1's envelope features is out of reach. The edge features are therefore cheap,
broadband ones that survive the low sample rate.

## Steps

### 10. Features on the ESP32 ✅

Window: 1024 samples = 0.32 s ≈ 9.6 shaft revolutions; a power of two for the FFT; 4 kB of floats.

| Feature | Formula | Why |
|---|---|---|
| `rms` | √mean(x²) | overall vibration energy |
| `peak`, `crest` | max\|x\|, peak / rms | impacts raise the peak more than the RMS |
| `kurtosis` | m₄ / m₂² − 3 | "spikiness"; 0 for Gaussian noise, high for impacts |
| `band0..7` | log₁₀ of each 200 Hz band's share of FFT energy (Hann window, DC dropped) | where the energy sits; a *share*, so mounting tightness doesn't change it |

- Python reference: [`src/edge.py`](../src/edge.py) `features()`
- C99 for the ESP32: [`firmware/lib/bearing_edge/features.c`](../firmware/lib/bearing_edge/features.c),
  with its own radix-2 FFT (no library, so the same file compiles on the ESP32 and the laptop).
  Working buffers are `static` (8 kB) so they don't overflow the small ESP32 task stack; sums use `double`.
- Test: [`tests/test_edge.py`](../tests/test_edge.py) compiles the C on the laptop, calls it through
  `ctypes` and compares it with NumPy on every class and load.

### 11. Build my own labelled dataset ⏳ hardware

- **Normal:** fan running as-is
- **Fault (imbalance):** tape or a small weight on one blade
- Different supply voltages (fan speeds) via the LM2596

Recorded windows go under `data/own/`.

## Results

| | |
|---|---|
| C vs NumPy, max relative error | **2 × 10⁻⁵** (kurtosis, float rounding); every other feature smaller |
| MQTT payload, raw vs features (JSON, one axis) | 27.4 kB/s vs 1.25 kB/s: **22× less** |
| Own dataset | ⏳ hardware |

## What went wrong

_Filled in after the hardware run._

## Next

→ [Phase 4: TinyML on ESP32](04-tinyml-on-esp32.md)
