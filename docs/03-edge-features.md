# Phase 3: Edge features

The C code is written and tested against NumPy. My own recordings need the hardware.

## Goal

Stop sending raw data. Compute features on the ESP32 and send only those: this is how real field devices
save bandwidth and battery.

## The constraint that shapes everything

The ADXL345 samples at most **3200 Hz**, so it sees nothing above **1600 Hz** (Nyquist). The 2–5 kHz
resonance band behind Phase 1's envelope features is out of reach. The edge features are therefore cheap,
broadband ones that survive the low sample rate.

## Steps

### 10. Features on the ESP32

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
  Sine, cosine and window values are computed once and kept in tables (8 kB). The ESP32 has no hardware for
  `double`, and the first version called `sin()` and `cos()` 5120 times per window.
- Test: [`tests/test_edge.py`](../tests/test_edge.py) compiles the C on the laptop, calls it through
  `ctypes` and compares it with NumPy on every class and load.

### 11. Build my own labelled dataset

- **Normal:** fan running as-is
- **Fault (imbalance):** tape or a small weight on one blade
- Three supply voltages, for example 6, 8 and 10 V. The LM2596 can't reach 12 V from a 12 V adapter

Recordings go under `data/own/`, one file per run, written by [`src/record.py`](../src/record.py):

```bash
cd firmware && pio run -e record -t upload && cd ..      # firmware that also sends raw samples
python src/record.py --label normal    --speed 10 --seconds 120
python src/record.py --label imbalance --speed 10 --seconds 120
```

How to record so that the result means something:

- **Alternate the labels** (normal, imbalance, normal, ...). Recording all of one label first lets the model
  learn "morning vs afternoon" or "how the sensor sat that day" instead of the fault.
- **At least 3 sessions per label and 3 voltages.** With only two voltages the simulated imbalance at the
  unseen lower one was mostly missed (36 % found): the force grows with speed squared, so a slow fan shows less of it.
- **Lost packets start a new segment.** A gap inside a window would look like an impact.

Try it without hardware. `sim/fan.py` makes a synthetic fan whose amplitudes are guesses, so it tests the
scripts and says nothing about a real fan. Its recordings are marked and are refused by `--export`:

```bash
python sim/node_sim.py --source fan --condition imbalance --speed 9 --seconds 40 &
python src/record.py --label imbalance --speed 9 --seconds 30 --out /tmp/own
```

## Results

| | |
|---|---|
| C vs NumPy, max relative error | **5 × 10⁻⁶** (kurtosis, float rounding) |
| MQTT payload, raw vs features (JSON, one axis) | 27.4 kB/s vs 1.25 kB/s: **22× less** |
| Own dataset | not recorded yet |

## What went wrong

Nothing to report before the hardware run.

## Next

[Phase 4: TinyML on ESP32](04-tinyml-on-esp32.md)
