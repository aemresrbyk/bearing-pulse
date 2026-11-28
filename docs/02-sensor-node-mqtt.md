# Phase 2: Sensor node + MQTT

**Status:** 🟨 Software and wiring done, tested with a simulated node · hardware pending
**Hardware:** ESP32 DevKit, ADXL345 (GY-291), 12 V fan, LM2596 buck regulator, breadboard

## Goal

Build my own vibration sensor node and stream live data to a dashboard on my laptop.

```mermaid
flowchart LR
    S["ADXL345"] -->|SPI| E["ESP32"] -->|"Wi-Fi · MQTT"| B[("Mosquitto")] --> BR["Bridge"] --> DB[("InfluxDB 3")] --> G["Grafana"]
```

## Steps

### 7. Wire the sensor ✅ designed · ⏳ build waits for hardware

![wiring diagram](../hardware/02-wiring.svg)

| ADXL345 (GY-291) | ESP32 | Signal |
|---|---|---|
| VCC | 3V3 | 3.3 V |
| GND | GND | ground |
| SCL | GPIO18 | SPI clock (VSPI SCK) |
| SDA | GPIO23 | data to sensor (VSPI MOSI) |
| SDO | GPIO19 | data from sensor (VSPI MISO) |
| CS | GPIO5 | chip select (VSPI CS) |
| INT1 | GPIO4 | data-ready / FIFO interrupt |

Why these choices:

- **SPI, not I²C.** 3200 samples/s × 3 axes × 2 bytes, plus addressing overhead, is close to the limit of
  400 kHz I²C. SPI runs at up to 5 MHz; the datasheet asks for ≥ 2 MHz at 3200 Hz output rate.
- **VSPI default pins** (18/19/23/5): the ESP32's hardware SPI peripheral uses them without remapping.
- **INT1 on GPIO4:** the sensor raises it when its FIFO has samples, so the ESP32 reads in bursts instead
  of polling. GPIO4 has no boot-time role.
- **GPIO5 is a strapping pin** and must be high at boot. CS idles high, so this is safe.
- **Fan on its own supply.** The 12 V adapter feeds the LM2596, whose output sets the fan speed (used in the
  Phase 4 robustness test). Clean DC on purpose: PWM speed control could add its own vibration.
- **Sensor zip-tied rigidly to the fan frame.** Foam tape would damp exactly the vibration we measure.

### 8. Send over MQTT ✅ (simulated node)

Topic layout `bearingpulse/<node>/<kind>`, JSON payloads:

| Kind | Content | Phase |
|---|---|---|
| `raw` | packets of 256 samples | 2 |
| `features` | 12 features | 3 |
| `model` | 12 features + `label` + `confidence` | 4 |

Until the board arrives, [`sim/node_sim.py`](../sim/node_sim.py) plays CWRU recordings in real time, passed
through a model of the ADXL345 (3200 Hz, ±16 g, 3.9 mg steps), in exactly this format. Swapping the
simulator for the ESP32 changes nothing downstream. Wi-Fi and MQTT credentials go in `firmware/secrets.h`
(git-ignored; template in [`secrets.example.h`](../firmware/secrets.example.h)).

### 9. Store and visualise ✅

[`bridge/mqtt_to_influx.py`](../bridge/mqtt_to_influx.py) writes every message to InfluxDB 3 in batches
(one write per second; single writes could not keep up). Grafana is configured from files in
[`grafana/`](../grafana/), so the dashboard ships with the repo.

![Grafana dashboard](../images/02-grafana.png)

## Results

| | Simulated node | ESP32 |
|---|---|---|
| Sample rate | 3200 Hz (by construction) | ⏳ hardware |
| Messages | 12.5 raw packets/s, ~3 model results/s | ⏳ hardware |
| Data loss in the bridge | none (failed batches are retried) | ⏳ hardware |

## What went wrong

- Writing each MQTT message to InfluxDB on its own took ~0.5 s per write and fell behind within seconds.
  Fixed by batching in the bridge.

## Next

→ [Phase 3: Edge features](03-edge-features.md)
