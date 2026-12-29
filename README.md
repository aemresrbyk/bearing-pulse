# Bearing Pulse

A vibration monitor for rotating machines, built from the sensor up: an ESP32 node that samples an accelerometer at 3200 Hz and classifies the signal on the chip, and a laptop that stores the results, plots them and raises an alarm. A second tool takes one recording and explains whether the bearing in it is damaged.

I built it to learn the whole chain, and to find out when the model is wrong.

![System overview](images/system.svg)

**State, December 2026:** everything runs with a simulated node that replays recordings from a public dataset. The firmware also runs in an ESP32 emulator, where it survived a 5-minute broker outage without losing a result. It has not run on a real board yet, so there are no results from my own hardware below.

![Grafana dashboard](images/02-grafana.png)
*The simulated node goes through normal, inner race, ball and outer race recordings. The model has seen these recordings in training, so this picture shows that the chain works and says nothing about accuracy.*

## Results

### A 100 % score that fell apart

On the [CWRU bearing dataset](https://engineering.case.edu/bearingdatacenter) a Random Forest with 17 features separates healthy, inner race, ball and outer race recordings perfectly. Trained on 0.007" defects and tested on 0.021" defects, the same forest drops to 59 %. It had learned what the spectrum of one particular defect looks like.

With only three features, the envelope amplitudes at the fault frequencies computed from the bearing's geometry, it reaches 98 % on the bigger defects. The choice of these three is not independent of that score, though: I picked them by cross-validation over all three defect sizes, and 0.021" was one of them. On the other two sizes alone the 17 features come out slightly ahead (67.9 against 64.6 %). What speaks for the three is the physics behind them, and the test on other machines below.

| Train → test | 17 features | 3 envelope features |
|---|---|---|
| 0 HP → 1, 2, 3 HP | 100 % | 100 % |
| 0.007" → 0.021" defects | 59.3 % | 97.7 % |
| One defect size held out, mean of 3 | 57.5 % | 75.5 % |

![Envelope spectrum with the computed fault frequencies](images/01-envelope-spectrum.png)

Details: [Phase 1](docs/01-ml-on-cwru-data.md)

### A rule tested on bearings it had never seen

`src/diagnose.py` uses no training at all. It computes where a damaged bearing should show a peak, looks there, and names a part only when the peak is at least 25 times the noise floor. Method and limit were set on the CWRU drive-end bearing, and committed before the fan-end recordings were evaluated. Blocks of one second:

| | Blocks | Right | Wrong part | "Unclear" | Missed |
|---|---|---|---|---|---|
| CWRU fan end, healthy | 35 | 33 | 0 | 2 | |
| CWRU fan end, inner race | 120 | 107 | 8 | 5 | 0 |
| CWRU fan end, outer race | 90 | 90 | 0 | 0 | 0 |
| MFPT, all recordings | 78 | 70 | 0 | 8 | 0 |
| SpectraQuest, healthy | 136 | 119 | 1 | 16 | |
| SpectraQuest, inner race | 108 | 74 | 0 | 9 | 25 |
| SpectraQuest, outer race | 91 | 36 | 0 | 14 | 41 |
| Ball faults, both rigs | 254 | 1 | 1 | 10 | 242 |

The first version of this rule had no whitening step, and I wrote here that it never named a wrong part. On the fan-end bearing it called 30 of 35 healthy blocks damaged. Six of the eight wrong inner race answers come from one file whose stated shaft speed is wrong. [All results, old against new](docs/08-generalisation.md)

### Two methods that check each other

On 0.014" defects the forest is wrong in 62 % of the blocks. If an answer only counts when the forest and the rule agree, none of the answers is wrong, and 93 % of the blocks become "not sure". On the other test splits 24 to 31 % become "not sure". [Benchmark](docs/07-offline-diagnosis.md#benchmark)

### The model on the ESP32

| | |
|---|---|
| Accuracy, same bearings, one motor load held out | mean 83.1 % |
| **Accuracy on other machines** (MFPT / SpectraQuest) | **16 / 32 %, no better than guessing** |
| Model | 10 trees, depth 6, exported to plain C |
| C features against NumPy | largest relative error 5 × 10⁻⁶ |
| C model against scikit-learn | same label on all 481 windows |

These numbers come from CWRU recordings converted to what an ADXL345 would measure. The sensor sees nothing above 1600 Hz, while the ringing that gives early bearing damage away is at 2 to 5 kHz. That is the most likely reason for the lower score. So the model shows that the chain works; it cannot name damage on a new machine. The same features do notice when a machine moves away from its own healthy state ([numbers and limits](docs/08-generalisation.md#what-the-same-features-can-do)). On my own rig the fault will be an unbalanced fan, which this sensor can see.

## Limits

- CWRU's defects were cut with electro-discharge machining on one rig. Real wear is slower and messier.
- Ball faults: the rule finds almost none, on three bearings.
- The 0.014" recordings are hard for every trained method (about 37 % per window). [Smith and Randall](https://doi.org/10.1016/j.ymssp.2015.04.021) also list several of them as not clearly diagnosable.
- This gives a hint to a person. It must not start, stop or protect a machine.

## Hardware

ESP32 DevKit, ADXL345 breakout (GY-291), 80 mm fan with its own 12 V supply. Parts and prices: [BOM.md](BOM.md)

**[Build guide](docs/BUILD.md):** every step from the first USB connection to the trained fan model, with all connections and the reason for each.

![Wiring](hardware/02-wiring.svg)

The carrier board is designed in KiCad and passes the design rule check. It has not been built. [Board files](hardware/)

<img src="images/06-3d.png" width="480" alt="KiCad render of the carrier board">

## Try it

Python 3.10 to 3.12. The recordings are not in the repo, see [data/README.md](data/README.md).

```bash
git clone https://github.com/aemresrbyk/bearing-pulse.git && cd bearing-pulse
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python src/diagnose.py data/raw/105.mat --fs 12000 --rpm 1797 --html report.html
```

The live system without hardware (macOS with Homebrew):

```bash
brew install mosquitto influxdb grafana
scripts/make_certs.sh                                 # own CA, broker certificate, MQTT password
scripts/stack.sh start
python sim/node_sim.py --mode model --cycle --tls     # dashboard: http://localhost:3000
scripts/stack.sh stop
```

Tests:

```bash
python tests/test_own.py      # recording, retraining, diagnosis. Synthetic signals, needs no dataset
python tests/test_node.py     # result buffer, message format, bridge. Needs a C++ compiler
python src/train_edge.py && python tests/test_edge.py     # C against Python. Needs the CWRU files
python src/validate.py && python src/validate_edge.py      # unseen bearings and machines. Needs all datasets
python tests/test_emulator.py path/to/qemu-system-xtensa   # the whole firmware in an ESP32 emulator
```

## Where things are

| Folder | |
|---|---|
| `src/` | signal processing, training, diagnosis, benchmark |
| `firmware/` | ESP32 program; features and model in C |
| `sim/`, `bridge/`, `grafana/`, `services/`, `scripts/` | simulated node and the laptop side |
| `hardware/` | wiring, KiCad project, Gerbers |
| `notebooks/` | the Phase 1 analysis, step by step |
| `docs/` | build log |

Start with [ARCHITECTURE](docs/ARCHITECTURE.md) for the design and its trade-offs, or [HOW-IT-WORKS](docs/HOW-IT-WORKS.md) for a walkthrough that assumes no code reading. The build log has one page per phase: [1 data](docs/01-ml-on-cwru-data.md), [2 node and MQTT](docs/02-sensor-node-mqtt.md), [3 features in C](docs/03-edge-features.md), [4 model on the chip](docs/04-tinyml-on-esp32.md), [5 security, outages, updates](docs/05-field-ready.md), [6 board](docs/06-custom-pcb.md), [7 diagnosis](docs/07-offline-diagnosis.md), [8 unseen bearings](docs/08-generalisation.md). Open work is in the [ROADMAP](docs/ROADMAP.md).

## Author

Ali Emre Sarıbıyık, final-year Electrical & Electronics Engineering student. Related project: [watt-bench](https://github.com/aemresrbyk/watt-bench), a bench that measures the efficiency of voltage regulators.

Code: [MIT](LICENSE). Docs and images: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Data: CWRU Bearing Data Center; MFPT (E. Bechhoefer); [SpectraQuest recordings](https://doi.org/10.5281/zenodo.22705165) by M. Pandiyan and T. Narendiranath Babu.
