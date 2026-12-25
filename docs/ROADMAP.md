# Where the project stands and what comes next

**Last updated:** 25 December 2026

## Where it stands

| Part | State |
|---|---|
| Phase 1: machine learning on CWRU data | Done |
| Phases 2-5: node, network, dashboard, on-device model, TLS, buffering, OTA | Written, tested with the simulator. Not run on hardware |
| Firmware | Compiles with espressif32 9.0.0, normal and `record` build. RAM 32 %, flash 87 % |
| Recording and retraining on own data | Written, tested with a synthetic fan. No real recordings yet |
| Offline diagnosis | Works on CWRU for inner and outer race faults, not for ball faults |
| Benchmark | Physics rule, two forests and a CNN run on CWRU. UniFault is supported but has not been run |
| Phase 6: custom board | Not started |

## Next, without hardware

- [ ] Go through the dashboard and alert with the simulator once more on the new machine
- [ ] **Check the diagnosis on a second dataset** (MFPT or Paderborn). The report's evidence limit of 150x was
      chosen on CWRU, so nobody knows yet whether it holds elsewhere
- [ ] Combine the physics rule and the forest: agree → say it, disagree → "not sure"
- [ ] Ball faults: choose the envelope band from the signal instead of a fixed 2-5 kHz, look at cage-frequency
      sidebands. Tune on CWRU, measure on the second dataset
- [ ] Benchmark with 3 seeds instead of 1
- [ ] Firmware: fix the format-string warnings of the new compiler, pin the platform version
- [ ] KiCad schematic and layout (Phase 6)

## Next, with hardware

- [ ] Wire the sensor and run the firmware: sensor ID, real sample rate, dropped windows
- [ ] Record normal and imbalanced fan runs: 3 voltages × 2 labels × 3 sessions, labels alternating
- [ ] Train on them, look at "leave one speed out" first
- [ ] Switch the router off for 5 minutes and measure what is lost. The buffer holds about 2.7 minutes, so some loss
      is expected
- [ ] OTA update and current measurement
- [ ] Build the circuit on perfboard and compare it with the breadboard

## Later

- [ ] A faster sensor (above 10 kHz sampling), so that bearing damage itself becomes visible on the node
- [ ] Diagnosis for a whole folder, and a simple local interface
- [ ] Show how one machine changes over time
- [ ] Database password, watchdog on the ESP32, alert when a node goes silent
