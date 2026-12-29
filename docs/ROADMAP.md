# Roadmap

Last updated 29 December 2026.

## State

| Part | |
|---|---|
| Machine learning on CWRU | done |
| Node, network, dashboard, model in C, TLS, buffering, updates | tested with the simulator and in an ESP32 emulator, never run on hardware |
| Recording and retraining on own data | written, tested with a synthetic fan |
| Offline diagnosis | good on CWRU fan end and MFPT, finds half of the damage on SpectraQuest, blind to ball faults |
| Model on the chip | works as software; no better than guessing on another machine |
| Carrier board | designed in KiCad, not built |

## Next, with hardware

How to do each of these: [build guide](BUILD.md)

- [ ] Flash the `nosensor` build and see the board on the dashboard
- [ ] Wire the sensor and go through [the first-run list](../firmware/README.md#first-run-on-the-board)
- [ ] Record normal and unbalanced fan runs: 3 voltages × 2 labels × 3 sessions, labels alternating
- [ ] Train on them and look at "leave one speed out" first
- [ ] Switch the router off for 3 minutes and count what is lost (`src/check_link.py`)
- [ ] Update over Wi-Fi, measure the current
- [ ] Measure the DevKit's row spacing, build the board on perfboard, compare it with the breadboard

## Next, without hardware

- [ ] Look for ball damage at the cage frequency. Needs a dataset that has not been looked at yet, for example
      [HUST](https://data.mendeley.com/datasets/cbv7jyx4p9) (download by hand, the site blocks scripts)
- [ ] Rule and forest together on a rig where the 25x limit was not set
- [ ] Distance from the healthy state (`Baseline` in `src/validate_edge.py`) in the firmware, with one baseline per speed
- [ ] Raw recordings carry the nominal sample rate; the ADXL345's real rate is some percent off. Use the measured one

## Later

- [ ] A faster sensor (above 10 kHz), so that bearing damage itself becomes visible on the node
