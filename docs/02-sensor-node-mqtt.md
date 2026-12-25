# Phase 2: Sensor node + MQTT

The laptop side works with a simulated node. The board has not been wired yet.  
**Hardware:** ESP32 DevKit, ADXL345 (GY-291), 12 V fan, LM2596 buck regulator, breadboard

## Goal

Build my own vibration sensor node and stream live data to a dashboard on my laptop.

![System overview](../images/system.svg)

## Steps

### 7. Wire the sensor

The full procedure is in the [build guide](BUILD.md).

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
  Phase 4 robustness test). It is a step-down converter and needs about 1 to 1.5 V of headroom, so from
  12 V it reaches roughly 10.5 V. For full speed connect the fan to the adapter directly. Clean DC on purpose: PWM speed control could add its own vibration.
- **Sensor zip-tied rigidly to the fan frame.** Foam tape would damp exactly the vibration we measure.

### 8. Send over MQTT

Topic layout `bearingpulse/<node>/<kind>`, JSON payloads:

| Kind | Content | Phase |
|---|---|---|
| `raw` | packets of 256 samples | 2 |
| `features` | 12 features | 3 |
| `model` | 12 features + `label` + `confidence` | 4 |
| `status` | uptime, results waiting and lost, windows dropped, sensor restarts; every 10 s | 5 |

Until the board arrives, [`sim/node_sim.py`](../sim/node_sim.py) plays CWRU recordings in real time, passed
through a model of the ADXL345 (3200 Hz, ±16 g, 7.8 mg steps), in exactly this format. Swapping the
simulator for the ESP32 changes nothing downstream. Wi-Fi and MQTT credentials go in `firmware/src/secrets.h`
(git-ignored; template in [`secrets.example.h`](../firmware/secrets.example.h)).

### 9. Store and visualise

[`bridge/mqtt_to_influx.py`](../bridge/mqtt_to_influx.py) writes every message to InfluxDB 3 in batches
(one write per second; single writes could not keep up). Grafana is configured from files in
[`grafana/`](../grafana/), so the dashboard ships with the repo.

![Grafana dashboard](../images/02-grafana.png)

## Results

| | Simulated node | ESP32 |
|---|---|---|
| Sample rate | 3200 Hz (by construction) | not measured |
| Messages | 12.5 raw packets/s, ~3 model results/s | not measured |
| Data loss in the bridge | none (failed batches are retried) | not measured |

## What went wrong

- Writing each MQTT message to InfluxDB on its own took ~0.5 s per write and fell behind within seconds.
  Fixed by batching in the bridge.
- The bridge retried every failed batch, including one the database refuses. A single bad line would have blocked everything
  after it for good. Now it retries only when the database is unreachable or reports an error of its own.
- Two simulators with the same MQTT client name kept throwing each other off the broker, which left holes in the raw plot.
- **The sensor is coarser than I had assumed.** One register step is 3.9 mg, but at 3200 Hz the ADXL345 always sends the lowest
  bit as 0 (datasheet rev. A, page 31), so real steps are 7.8 mg. Simulator and training data now use that. The held-out
  accuracy moved from 83.3 to 83.1 %.

## Next

[Phase 3: Edge features](03-edge-features.md)
