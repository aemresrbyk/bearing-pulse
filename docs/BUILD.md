# Build guide

From a box of parts to a fan monitored on a dashboard. Each step says what to do, why, and how to tell that it worked.

I have not built the hardware yet. The wiring comes from the datasheets and matches the pins in the firmware, and the firmware
has run in an [ESP32 emulator](../firmware/README.md#tested-in-the-emulator), but nothing below has been confirmed on a real
board. I will correct this page as I go.

| Step | Needs |
|---|---|
| [1. Prepare the laptop](#1-prepare-the-laptop) | laptop |
| [2. Try the board without a sensor](#2-try-the-board-without-a-sensor) | ESP32, USB cable |
| [3. Solder and wire the sensor](#3-solder-and-wire-the-sensor) | ADXL345, soldering iron, jumper wires |
| [4. Power the fan](#4-power-the-fan) | 12 V adapter, LM2596, multimeter |
| [5. Mount the sensor](#5-mount-the-sensor) | fan, cable ties |
| [6. First run](#6-first-run) | |
| [7. Record the fan](#7-record-the-fan) | tape |
| [8. Train and flash the fan model](#8-train-and-flash-the-fan-model) | |
| [9. Test it](#9-test-it) | |
| [10. Move to a soldered board](#10-move-to-a-soldered-board) | perfboard, pin headers, 2 capacitors |

Parts and prices: [BOM.md](../BOM.md)

## The idea

![System overview](../images/system.svg)

The accelerometer sits on the fan frame and measures vibration 3200 times per second. The ESP32 collects 1024 samples (0.32 s),
computes 12 numbers from them and lets a small model name the condition. It sends the result over Wi-Fi to the laptop, which
stores it, draws it and raises an alarm.

## 1. Prepare the laptop

The scripts expect a Mac with Apple silicon and Homebrew, because `stack.sh` uses paths under `/opt/homebrew`.

```bash
brew install mosquitto influxdb grafana platformio python@3.12
git clone https://github.com/aemresrbyk/bearing-pulse.git && cd bearing-pulse
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Now create the certificates and the settings for the ESP32. Run this from the repo folder:

```bash
IP=$(ipconfig getifaddr en0)                               # the laptop's address on the Wi-Fi
scripts/make_certs.sh "$IP"
scripts/make_secrets.sh "wifi-name" "wifi-password" "$IP"
scripts/stack.sh start
```

| Command | Why |
|---|---|
| `make_certs.sh` | The connection is encrypted. The ESP32 only talks to a broker whose certificate contains the address it connects to, so the laptop's IP has to be in it |
| `make_secrets.sh` | Writes `firmware/src/secrets.h` with the Wi-Fi name, passwords and certificate. Git ignores this file. It also prints a password for updates over Wi-Fi: keep it for step 9 |
| `stack.sh start` | Starts the message broker, the database, the dashboard and the bridge between them |

- The ESP32 only supports 2.4 GHz Wi-Fi.
- If the laptop gets another IP address, run both `make_` scripts again, restart the stack and flash the board over USB. A fixed
  address in the router's settings avoids this.

**Worked if:** <http://localhost:3000/d/bearing-pulse> shows the dashboard, still without data.

## 2. Try the board without a sensor

Connect only the ESP32, by USB. This firmware makes up its own vibration signal.

```bash
cd firmware
pio run -e nosensor -t upload
pio device monitor
```

**Why first:** if something fails here, it can only be the board, the cable, the Wi-Fi or the certificates. With the sensor
attached there would be one more suspect.

**Worked if:** the monitor prints `MQTT connected`, and results appear on the dashboard. Ignore the condition it names, because
the signal is not real. Leave the monitor with Ctrl+C.

## 3. Solder and wire the sensor

Solder the 8-pin header to the ADXL345 module. Pins that are only pushed through the holes make loose contact, and on a
vibrating machine that looks like a fault.

**Unplug the USB cable before wiring.**

![Wiring](../hardware/02-wiring.svg)

| ADXL345 pin | ESP32 pin | Colour in the drawing | What it does | Why this pin |
|---|---|---|---|---|
| GND | GND | black | common reference | Without it the signals have no reference |
| VCC | 3V3 | red | supply | The ESP32's inputs tolerate 3.3 V only, so the sensor must not run from 5 V |
| CS | D5 (GPIO5) | orange | selects the sensor | Default chip select. GPIO5 must be high while the ESP32 starts, and CS is high when idle |
| INT1 | D4 (GPIO4) | purple | "16 samples are ready" | Any free input would do. GPIO4 does not affect how the ESP32 starts |
| INT2 | not connected | | second interrupt | One is enough |
| SDO | D19 (GPIO19) | green | data from sensor to ESP32 | Default pin of the ESP32's SPI hardware |
| SDA | D23 (GPIO23) | blue | data from ESP32 to sensor | Default pin of the ESP32's SPI hardware |
| SCL | D18 (GPIO18) | yellow | clock | Default pin of the ESP32's SPI hardware |

SDA and SCL are names from I²C. In SPI mode the same pins carry data in and clock.

- **Why SPI and not I²C:** 3200 samples per second on three axes nearly fill a 400 kHz I²C bus. SPI runs at 5 MHz here.
- **Why the interrupt wire:** the sensor stores up to 32 samples, which is 10 ms. It calls the ESP32 when 16 are waiting, so the
  ESP32 reads them in one go and does not have to ask all the time.
- **Keep the wires short,** 20 cm or less if possible. Long loose wires disturb a 5 MHz clock.
- Go by the names printed on both boards, not by the position in the drawing. Boards from different sellers differ.

Before plugging in, measure with the multimeter that 3V3 and GND are not connected to each other. Then check every wire against the
table once more.

## 4. Power the fan

```
12 V adapter  +  ->  LM2596 IN+      LM2596 OUT+  ->  fan red
12 V adapter  -  ->  LM2596 IN-      LM2596 OUT-  ->  fan black
```

1. Unplug the adapter, cut off its plug and strip the two wires. Keep the ends apart.
2. Plug it in and find out with the multimeter which wire is plus. Mark it and unplug again. The colours are not reliable, and
   reversed polarity destroys the regulator.
3. Screw the wires into the LM2596 input. Do not connect the fan yet.
4. Plug in and turn the small screw until the output shows 8 V. It can take many turns before anything changes.
5. Unplug, connect the fan, plug in again.

- **Why a separate supply:** the fan needs 12 V and up to 0.3 A, and its motor puts noise on the supply. The ESP32 runs from USB.
  No wire connects the two circuits. **Never connect the 12 V side to the ESP32 or the sensor.**
- **Why an LM2596:** its output voltage sets the fan speed, so the model can be tested at several speeds. A PWM controller switches
  the fan on and off quickly, which could add vibration of its own.
- **Why not 12 V:** the LM2596 only steps down and needs 1 to 1.5 V for itself. From 12 V it reaches about 10.5 V.

**Worked if:** the fan turns, and turns faster at 10 V than at 6 V.

## 5. Mount the sensor

Switch the fan off. Tie the module tightly to the fan's frame with cable ties through its mounting holes. It must not touch the
blades, and nothing should move when you push it with a finger.

- **Direction:** the firmware reads the X axis. An unbalanced fan shakes in the plane in which the blades turn, so the X arrow
  printed on the module must lie in that plane and not point along the shaft. If only another axis fits, change `AXIS` in
  `firmware/src/main.cpp` (0 = X, 1 = Y, 2 = Z).
- **Why cable ties and not foam tape:** foam absorbs the vibration that should be measured.
- **Wires:** tie them to the frame close to the sensor, so that they don't pull on it or hit it.
- Fix the fan itself too. If it can walk across the table, every recording is different.

## 6. First run

Back to the normal firmware:

```bash
cd firmware
pio run -t upload
pio device monitor
```

Every 10 s the node prints its status:

| Value | Should be | Otherwise |
|---|---|---|
| `fifo_overflows` | 0 | the sensor is not read fast enough. Check INT1 |
| `windows_dropped` | 0 | the analysis is too slow |
| `results_lost` | 0 | the connection was gone for more than 5.5 minutes |
| `sensor_restarts` | 0 | loose wire at the sensor |
| `analysis_ms` | well below 320 | a window is 320 ms long, the analysis has to finish before the next one |
| `backlog` | a handful | results are not confirmed. Is the bridge running? |

After 10 minutes, count what arrived in the database. Run this in the repo folder:

```bash
python src/check_link.py --minutes 10
```

**Worked if:** `ADXL345 not found` does not appear, no windows are missing, and tapping the frame shows up in the RMS plot.

The condition on the dashboard is still meaningless. The model on the chip was trained on bearings in a laboratory motor and has
never seen a fan. The next two steps change that.

## 7. Record the fan

This firmware also sends the raw samples:

```bash
cd firmware && pio run -e record -t upload && cd ..
```

The fault is an unbalanced fan: a small piece of tape on one blade. **Switch the fan off and wait until it stands still before
touching it.** Start with a small piece and make sure that it holds.

```bash
python src/record.py --label normal    --speed 6 --seconds 120
python src/record.py --label imbalance --speed 6 --seconds 120
```

`--speed` is the voltage at the LM2596 output. Give the fan half a minute to settle after each change. The plan is 18 recordings
of 2 minutes:

| | 6 V | 8 V | 10 V |
|---|---|---|---|
| normal | 3 | 3 | 3 |
| imbalance | 3 | 3 | 3 |

- **Why alternate between the labels:** if all normal recordings came first, the model could learn that the room got warmer or a
  cable moved, and still look perfect.
- **Why three voltages:** a model that has only seen one speed may recognise the speed and not the fault.
- **Why several short recordings:** neighbouring windows are almost identical. The test is only honest when whole recordings are
  held back.

**Worked if:** each recording ends with 0 gaps and a measured sample rate near 3200 Hz. The files are in `data/own/`.

## 8. Train and flash the fan model

```bash
python src/train_own.py
```

Look at two results:

- **Leave one session out:** tested on recordings the model has not seen, at speeds it knows.
- **Leave one speed out:** tested at a voltage it has never seen. This is the harder test and the more useful number.

Always answering "normal" would score 0.50. If the second result is close to that, the model has learned the speeds. More
voltages help more than longer recordings.

When the result is good enough:

```bash
python src/train_own.py --export         # writes the model as C code into the firmware
cd firmware && pio run -t upload
```

**Worked if:** the dashboard shows normal, and changes to imbalance with the tape on. The model has no class for a fan that is
switched off, so ignore the answer then. `python src/train_edge.py` brings the laboratory model back. It needs the
[CWRU files](../data/README.md).

## 9. Test it

| Test | How | Expected |
|---|---|---|
| Alarm | tape on a blade for 2 minutes | the alert "Bearing fault" fires, and clears after the tape is removed |
| Dead node | unplug the USB cable | "Node silent" fires after about a minute and a half |
| Lost connection | switch the router off for 3 minutes, wait until the node is back, then `python src/check_link.py --minutes 10` | no windows missing |
| Sensor moved | take the sensor off, mount it again, record with `--note "re-mounted"` | shows whether the model depends on the exact position |
| Update over Wi-Fi | `export BP_OTA_PASSWORD=...` (printed by `make_secrets.sh`), then `pio run -e ota -t upload` in `firmware/` | the node restarts with the new firmware |

Why 3 minutes and not 5: the node stores 5.5 minutes of results, and the router needs time to start again.

## 10. Move to a soldered board

Do this when the breadboard version works. Then a new fault can only come from the soldering.

![Schematic](../images/06-schematic.svg)

The schematic is drawn in KiCad. I will build it by hand on perfboard. The connections are the same as in step 3, with two
capacitors added:

| Part | Connection | Why |
|---|---|---|
| Two 15-pin female headers | hold the ESP32 | the ESP32 can be taken out again |
| 8-pin header | cable to the sensor | the sensor stays on the fan and the board does not have to |
| C1, 100 nF | between 3V3 and GND, next to the 8-pin header | catches fast dips on the sensor's supply |
| C2, 10 µF | between 3V3 and GND, plus side to 3V3 | catches slower dips caused by the cable. This one has a polarity |

1. Measure the distance between the ESP32's two pin rows. The KiCad layout assumes 25.4 mm. On perfboard, simply place the headers
   where the board fits.
2. Solder the headers with the ESP32 plugged in, so that they stay straight. Then take it out.
3. Solder the wires on the back, GND and 3V3 first.
4. Without the ESP32, check with the multimeter that every connection of the table in step 3 exists, that neighbouring pins are not
   connected, and that 3V3 and GND are not connected.
5. Plug in the ESP32 and repeat [step 6](#6-first-run). The values should match the breadboard version.

More about the board: [Phase 6](06-custom-pcb.md)

## When something does not work

| What you see | Likely cause |
|---|---|
| No serial port, upload finds no board | the USB cable only charges. Try another one, then look for a driver for the board's USB chip (CP210x or CH340) |
| Upload stops at `Connecting...` | hold the BOOT button until the upload starts |
| `ADXL345 not found (DEVID 0x00)` or `0xFF` | SDO, CS or the supply is not connected, or SDA and SDO are swapped |
| Never `MQTT connected`, and no error either | no Wi-Fi or no internet. Check name and password and use 2.4 GHz. The node needs the time from the internet to check the certificate |
| `MQTT connect failed, state -2` | the broker is not reachable or its certificate does not match. Is the stack running, did the laptop's IP change, does the macOS firewall block mosquitto? |
| `MQTT connect failed, state 4` or `5` | wrong password: run both `make_` scripts, restart the stack, flash again |
| `MQTT connected`, but an empty dashboard | see `.local/logs/bridge.log` |
| `no raw data for 10 s` while recording | the normal firmware is on the board. Flash `record` |
| The node restarts again and again | weak USB port or cable. `reset reason` in the monitor gives the cause |

[Main README](../README.md) · [How the firmware works](../firmware/README.md) · [Roadmap](ROADMAP.md)
