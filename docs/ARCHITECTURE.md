# Architecture: what this is, why it exists, how it fits together

Short version of the whole project. For a walk through the code, line by line where it matters, read
[HOW-IT-WORKS.md](HOW-IT-WORKS.md). For what is left to do, [ROADMAP.md](ROADMAP.md).

## What it is

Bearing Pulse listens to a machine's vibration and says whether something is wrong. It has two parts:

1. **A monitoring system.** A small sensor node measures vibration, decides on the spot whether it looks normal,
   and sends the decision to a dashboard that raises an alarm.
2. **An offline diagnosis tool.** Given one recording, it checks for the known signature of a damaged bearing and
   explains its answer. It needs no internet and no training data.

## Why it exists

Bearings carry rotating shafts and wear out slowly. Vibration changes long before the machine stops, so whoever
measures it can plan the repair. Industrial systems do this already. I wanted to build the whole chain myself, from
sensor to alarm, and to answer the question demos tend to skip: **when is the model wrong, and does it know?**

Three constraints shaped the design:

- **Cheap parts.** An ESP32 and an ADXL345, not an industrial accelerometer.
- **Data stays on site.** Everything runs on the node and one laptop. No cloud service is involved.
- **Every claim is tested.** Where something was only simulated, the docs say so.

## The system

```mermaid
flowchart LR
    subgraph train["Training · laptop"]
        CW["CWRU recordings"] --> T1["train_edge.py"]
        OWN["Own recordings"] --> T2["train_own.py"]
    end
    subgraph node["Sensor node · ESP32"]
        S["ADXL345"] -->|SPI| F["Features"] --> M["Random Forest"]
    end
    T1 -->|"model.c"| M
    T2 -->|"model.c"| M
    M -->|"MQTT · TLS + password"| B[("Mosquitto")]
    SIM["Simulator"] -.->|"same messages"| B
    B --> BR["Bridge"] --> DB[("InfluxDB 3")] --> G["Grafana<br/>dashboard + alert"]
    B -->|"raw samples"| REC["record.py"] --> OWN
```

```mermaid
flowchart LR
    X["One recording<br/>.mat .csv .npy .npz"] --> E["Envelope spectrum"]
    GEO["Bearing geometry<br/>+ shaft speed"] --> P["Predicted fault<br/>frequencies"]
    E --> C{"Peak where<br/>predicted?"}
    P --> C
    C --> R["HTML report<br/>with the reason"]
```

| Part | Job | Where |
|---|---|---|
| Firmware | Sample at 3200 Hz, compute 12 features, run the model, publish | `firmware/` |
| `bearing_edge` | Features and model in plain C99. The same files compile for the ESP32 and the laptop | `firmware/lib/bearing_edge/` |
| Simulator | Stands in for the node: replays CWRU recordings or a synthetic fan | `sim/` |
| Mosquitto | Message broker between node and laptop | `services/mosquitto.conf` |
| Bridge | Writes messages to the database in batches | `bridge/` |
| InfluxDB, Grafana | Store, show, alert. Configured from files in the repo | `grafana/` |
| Recording and retraining | Labelled data from the real node, new model from it | `src/record.py`, `src/train_own.py` |
| Diagnosis | Explainable check of one recording | `src/diagnose.py` |
| Benchmark | Physics rule vs Random Forest vs CNN on the same splits | `src/benchmark.py` |

## What happens to one measurement

1. The ADXL345 fills its own 32-sample buffer and signals the ESP32 every 16 samples.
2. A high-priority task collects 1024 samples (0.32 s) while the previous window is being processed.
3. The mean is removed, because it is gravity and not vibration.
4. C code turns the window into 12 numbers: RMS, peak, crest factor, kurtosis and the energy share of 8 bands.
5. Ten small decision trees vote. The result is a label and a confidence.
6. The result goes out as one JSON message, encrypted. If the network is down it waits in a 512-entry buffer.
7. The bridge stores it, Grafana shows it. If more than half of the last minute says "fault" and that lasts 30 s,
   the alert fires.

## Decisions and their price

| Decision | Why | Price |
|---|---|---|
| Decide on the node, send results | About 22 times less data than raw samples, and it keeps deciding when the network is down | Changing the model means new firmware (possible over Wi-Fi) |
| Random Forest, not a neural network | Works with little data, becomes plain `if/else` in C, and can be checked against Python | Learns only what the features show |
| Own C exporter and FFT | Few lines, no dependency, testable on the laptop | I maintain them |
| ADXL345 | Cheap and available | Sees nothing above 1600 Hz, so early bearing damage (2-5 kHz ringing) is out of reach. It suits imbalance |
| Simulator with the same message format | Everything after the node could be built and tested before the hardware arrived | It can't show wiring, noise or timing problems |
| Class list generated with the model | A model with other classes needs no firmware edit | None noticed so far |
| Broker port 8883 with TLS and password, 1883 only on localhost | Nobody else on the network can read or fake data | Certificates must be renewed if the laptop's address changes |
| Physics rule for diagnosis | Needs no training data and can give its reason | Blind to ball faults on CWRU |
| Report refuses to name a part when evidence is weak | A wrong part costs a technician more than "not sure" | Fewer definite answers |

## What was learned

- **100 % meant little.** Under a new motor load all trained models score 100 %, but the same damaged bearings are in
  the training data. On a defect size they had never seen, the best method averaged 81.5 %.
- **Features mattered more than model size.** Three envelope features tied to bearing geometry beat both a forest
  with 17 features and a CNN on that test.
- **Physics and learning fail in different places,** so using both to check each other is the next idea to test.

Numbers and caveats: [07-offline-diagnosis.md](07-offline-diagnosis.md#benchmark), [README](../README.md#limitations).

## What it is not

- **Not proven in the field.** The model has seen lab data with artificial defects. The firmware compiles but has not
  run on a board yet.
- **Not a safety device.** It gives a hint to a person. It must not start, stop or protect a machine.
