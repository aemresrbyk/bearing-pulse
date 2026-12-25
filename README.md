# Bearing Pulse

![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab)
![ESP32](https://img.shields.io/badge/target-ESP32-e7352c)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**End-to-end vibration fault detection: from a public bearing dataset to my own sensor node, on-device ML and a custom board.**

A small, at-home version of an industrial predictive maintenance system (the kind used on wind turbines and other rotating machines). Every phase is written up as a build log, including what went wrong and where the model fails.

![Grafana dashboard: the device's prediction, its confidence, prediction vs ground truth, raw vibration and features](images/02-grafana.png)
<sub>Live dashboard. The simulated node replays CWRU recordings through an ADXL345 model (normal → inner → ball → outer); the C model running on the "device" agrees with the ground truth.</sub>

> **Status:** Phase 1 done. Phases 2–5 software done and tested with a simulated node; the hardware (ESP32, ADXL345, fan) is ordered and on its way.

---

## How it works

```mermaid
flowchart LR
    subgraph node["Sensor node · ESP32"]
        direction TB
        S["ADXL345<br/>3200 Hz, ±16 g"] -->|SPI| F["Features in C<br/>RMS, kurtosis, 8 FFT bands"]
        F --> M["Random Forest in C<br/>10 trees, 14.5 kB"]
    end
    SIM["Simulator<br/>CWRU recordings"] -.->|same messages| B
    M -->|"MQTT · TLS + password"| B[("Mosquitto")]
    B --> BR["Bridge<br/>Python"] --> DB[("InfluxDB 3")] --> G["Grafana<br/>dashboard + alert"]
```

Rotating machines fail slowly: bearings wear, rotors go out of balance. Vibration shows this long before a breakdown. The project walks the whole chain a monitoring system needs (**sensor → microcontroller → network → database → dashboard → model → alarm**) and asks the question most demos skip: **when does the model get it wrong?**

Full walkthrough of every part (what, why, which file): [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)

## Phases

| # | Phase | What it covers | Status |
|---|-------|----------------|--------|
| 1 | [ML on CWRU bearing data](docs/01-ml-on-cwru-data.md) | FFT, envelope spectrum, features, Random Forest, failure under load and defect-size change | ✅ Done |
| 2 | [Sensor node + MQTT](docs/02-sensor-node-mqtt.md) | ESP32 + ADXL345 over SPI, MQTT, InfluxDB, Grafana | 🟨 Software + wiring done, hardware pending |
| 3 | [Edge features](docs/03-edge-features.md) | Features computed on the ESP32 in C, own labelled dataset | 🟨 C features tested against NumPy; own dataset needs hardware |
| 4 | [TinyML on ESP32](docs/04-tinyml-on-esp32.md) | Model on the device, Grafana alarm, robustness test | 🟨 C model + alert done; on-device run needs hardware |
| 5 | [Field-ready](docs/05-field-ready.md) | TLS, offline buffering, OTA updates, deep sleep | 🟨 TLS done; buffering + OTA written, need hardware to test |
| 6 | [Custom board](docs/06-custom-pcb.md) | PCB designed in KiCad (order-ready), built by hand on perfboard | ⬜ Planned |

## Results

### Phase 1: CWRU bearing data ([write-up](docs/01-ml-on-cwru-data.md))

Drive-end vibration at 12 kHz → 2048-sample windows → features → Random Forest. Train/test split by time inside each recording, so neighbouring windows never leak into the test set.

A bearing defect makes a short impact every time a ball passes it. The impacts ring the housing at kHz resonances, so a plain FFT hides the fault frequency. Band-pass (2–5 kHz) → Hilbert envelope → FFT recovers the impact rate, which matches the frequency computed from bearing geometry:

![envelope spectrum](images/01-envelope-spectrum.png)

| Test | All 17 features | Envelope features only (3) |
|------|-----------------|----------------------------|
| 0 HP, time split | 100 % | 100 % |
| Train 0 HP → test 1 / 2 / 3 HP | 100 / 100 / 100 % | 100 / 100 / 100 % |
| Train 0.007" → test 0.021" defects | 59.3 % | **97.7 %** |
| Leave-one-severity-out, mean of 3 folds | 57.5 % | **75.5 %** |

**What I learned:** with all features the model learned the spectral *fingerprint* of one defect size and fell to 59.3 % on a bigger defect. Keeping only the envelope amplitudes at the bearing fault frequencies (BPFO, BPFI, 2×BSF), which depend on geometry and shaft speed but not on defect size, brought it to 97.7 %. The feature set was chosen by leave-one-severity-out cross-validation, not by the test score.

| All 17 features: every inner-race fault becomes "ball" | Envelope features only |
|---|---|
| ![train 0.007" test 0.021", all features](images/01-fault-size-shift-cm.png) | ![train 0.007" test 0.021", envelope features](images/01-env-features-021-cm.png) |

### Phases 2–4: the same job on a cheap sensor ([walkthrough](docs/HOW-IT-WORKS.md#2-phases-2-4-adapting-to-a-real-sensor))

The ADXL345 samples at most 3200 Hz, so it sees nothing above 1600 Hz and the 2–5 kHz envelope band from Phase 1 is out of reach. The edge model therefore uses 12 cheap features (RMS, peak, crest factor, kurtosis, 8 × 200 Hz band-energy shares), trained on CWRU recordings converted to what an ADXL345 would measure (resampled to 3200 Hz, clipped to ±16 g, quantised to 3.9 mg).

| | |
|---|---|
| Leave-one-load-out accuracy (0 / 1 / 2 / 3 HP held out) | 75.9 / 75.8 / 100 / 81.6 %, **mean 83.3 %** |
| Model on the device | 10 trees, depth ≤ 6, exported to **14.5 kB of plain C** by my own 40-line exporter |
| C features vs NumPy | max relative error **2 × 10⁻⁵** (float rounding in kurtosis) |
| C model vs scikit-learn | probabilities equal to **< 10⁻⁷**, labels 100 % identical |
| Alert | fires when > 50 % of a node's windows in the last minute are faults, for 30 s |

The drop from 100 % to 83 % is the price of the sensor's bandwidth, not a bug. On my own rig the "fault" will be an imbalanced fan, a once-per-revolution signature the ADXL345 sees well; real bearing-defect detection on the device would need a faster sensor (an analog MEMS accelerometer with an external ADC). These numbers are simulated until Phase 3's own dataset replaces them.

### Limitations

- **0.014" defects stay hard (~37 % for every feature set).** In these recordings the outer race fault shows no dominant BPFO peak and the ball fault no clear 2×BSF peak; Smith & Randall's CWRU benchmark (2015) also flags several as not clearly diagnosable. No model can learn a signature that isn't in the signal. The 0.014" inner race fault is different: its BPFI peak is strong and the untrained [physics rule](docs/07-offline-diagnosis.md) finds it, but the trained forests call it a ball fault.
- **Ball faults are the weakest class:** a spinning ball only sometimes hits the defect against a race, so its envelope peak is weak.
- **Confidence is the warning sign:** with all features, no wrong prediction on 0.021" had confidence above 0.5 (vs 0.98 in-distribution). Under load change, confidence dropped 0.98 → 0.84 before any error. That is why the device sends its confidence with every prediction.
- **One rig, seeded faults:** CWRU faults were made by electro-discharge machining on one test rig. Real machines add noise, varying speed and gradual wear, so 100 % here is not a field accuracy.

Two data traps worth knowing: the CWRU **normal recordings are 48 kHz** while the fault recordings are 12 kHz (verified from matching spectral peaks), and **`99.mat` also contains file 98's signal keys**.

## Hardware

![Wiring: ESP32 DevKit to GY-291 ADXL345 over SPI, and the fan's separate 12 V supply through an LM2596 buck regulator](hardware/02-wiring.svg)

| ADXL345 (GY-291) | ESP32 | Signal |
|---|---|---|
| VCC | 3V3 | 3.3 V |
| GND | GND | ground |
| SCL | GPIO18 | SPI clock (VSPI SCK) |
| SDA | GPIO23 | data to sensor (VSPI MOSI) |
| SDO | GPIO19 | data from sensor (VSPI MISO) |
| CS | GPIO5 | chip select (VSPI CS) |
| INT1 | GPIO4 | data-ready / FIFO interrupt |

ESP32 DevKit · ADXL345 · 80 mm 12 V fan · LM2596 buck regulator · 12 V adapter. Full list with prices: [BOM.md](BOM.md)

## Quick start

**Phase 1** (Python 3.10–3.12; the newest Python may lack scipy wheels):

```bash
git clone https://github.com/aemresrbyk/bearing-pulse.git
cd bearing-pulse
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python src/bearing.py            # self-check, prints "ok"
jupyter notebook notebooks/
```

The dataset is not in the repo: [download steps](data/README.md).

**Phases 2–5, no hardware needed.** A simulator replays CWRU recordings over MQTT in the exact message format the ESP32 will use.

```bash
brew install mosquitto influxdb grafana
scripts/make_certs.sh                                   # TLS certs + MQTT password (.local/, .env)
scripts/stack.sh start                                  # Mosquitto, InfluxDB 3, Grafana, MQTT→Influx bridge
python sim/node_sim.py --mode model --cycle --tls       # normal → inner → ball → outer, 20 s each
python src/train_edge.py && python tests/test_edge.py   # retrain, then check C == Python, prints "ok"
```

**Diagnose one recording offline**, with the reason for the answer:

```bash
python src/diagnose.py data/raw/105.mat --fs 12000 --rpm 1797 --html report.html
```

Dashboard and the "Bearing fault" alert: http://localhost:3000 · `scripts/stack.sh stop` to shut down.

## Tests

The same computation exists three times: Python (training), C (the device) and that C compiled on the laptop. [`tests/test_edge.py`](tests/test_edge.py) checks they agree:

```console
$ python src/train_edge.py && python tests/test_edge.py
max relative error per feature: rms 0, peak 0, crest 0, kurtosis 1.9e-05, band0..7 0
model: 481 windows, max |C prob - sklearn prob| = 7.21e-08, same label: 100.000%
end to end on outer race recording: 100.0% 'outer'
ok
```

[`tests/test_own.py`](tests/test_own.py) covers recording, retraining and diagnosis on synthetic signals, so it runs without the dataset.

`python src/bearing.py` self-checks the Phase 1 fault-frequency formulas and envelope detector. A GitHub Actions workflow running all of them is in [`.github/workflows/test.yml`](.github/workflows/test.yml).

## Repository layout

```
bearing-pulse/
├── src/
│   ├── bearing.py         Phase 1: loading, fault frequencies, envelope, features
│   ├── edge.py            ADXL345 model, edge features, ctypes wrapper for the C library
│   ├── train_edge.py      trains the edge model on CWRU, exports it to C
│   ├── record.py          records labelled raw data from the node
│   ├── train_own.py       retrains and exports the edge model on those recordings
│   ├── diagnose.py        explainable offline diagnosis, HTML report
│   ├── benchmark.py       physics vs Random Forest vs CNN vs UniFault under changed conditions
│   └── unifault.py        UniFault network, loads the published weights (optional, needs torch)
├── notebooks/             Phase 1 analysis, one notebook per step
├── firmware/
│   ├── src/main.cpp       sensor node: SPI sampling, on-device model, TLS MQTT, backlog, OTA
│   └── lib/bearing_edge/  C99 features + generated Random Forest (runs on the ESP32)
├── tests/                 C == Python reference; recording, retraining, diagnosis
├── sim/                   simulated sensor node (CWRU recordings or a synthetic fan)
├── bridge/                MQTT → InfluxDB bridge
├── grafana/               dashboard and alert rule, loaded from files
├── services/, scripts/    Mosquitto config, TLS setup, start/stop script
├── hardware/              wiring diagram, KiCad project (Phase 6)
├── docs/                  one build log per phase + HOW-IT-WORKS
├── data/                  download notes (raw data is not committed)
└── images/                plots and screenshots used in the docs
```

## Next steps (hardware on its way)

- [x] Wiring diagram and SPI pin choice
- [x] ESP32 firmware: ADXL345 over SPI, TLS MQTT, `bearing_edge` on the device, offline backlog, OTA; compiles, first run waits for the board ([firmware/](firmware/README.md))
- [x] Scripts to record labelled data (normal / imbalance) and retrain on it, tested with the simulator
- [x] Explainable offline diagnosis with an HTML report ([docs](docs/07-offline-diagnosis.md))
- [x] Benchmark on the CWRU data: physics rule vs Random Forest vs CNN ([results](docs/07-offline-diagnosis.md#benchmark))
- [ ] Add UniFault to that benchmark
- [ ] KiCad schematic and layout (Phase 6)

## Author

**Ali Emre Sarıbıyık**: final-year Electrical & Electronics Engineering student. Signal processing, applied ML, embedded systems.

Related: [watt-bench](https://github.com/aemresrbyk/watt-bench), an automated bench that measures regulator efficiency (same build-log style, same ESP32).

## License

Code: [MIT](LICENSE) · Docs and images: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Acknowledgements

Bearing data: [Case Western Reserve University Bearing Data Center](https://engineering.case.edu/bearingdatacenter).
