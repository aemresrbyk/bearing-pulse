# Roadmap

Last updated 25 December 2026.

## State

| Part | |
|---|---|
| Machine learning on CWRU | done |
| Node, network, dashboard, model in C, TLS, buffering, updates | written, tested with the simulator, never run on hardware |
| Recording and retraining on own data | written, tested with a synthetic fan |
| Offline diagnosis | very good on MFPT, poor on SpectraQuest, blind to ball faults |
| Carrier board | designed in KiCad, not built |

## Next, with hardware

- [ ] Wire the sensor and go through [the first-run list](../firmware/README.md#first-run-on-the-board)
- [ ] Record normal and unbalanced fan runs: 3 voltages × 2 labels × 3 sessions, labels alternating
- [ ] Train on them and look at "leave one speed out" first
- [ ] Switch the router off for 5 minutes and count what is lost
- [ ] Update over Wi-Fi, measure the current
- [ ] Measure the DevKit's row spacing, build the board on perfboard, compare it with the breadboard

## Next, without hardware

- [ ] Look for ball damage at the cage frequency. Needs a dataset that has not been looked at yet, for example
      [HUST](https://data.mendeley.com/datasets/cbv7jyx4p9) (download by hand, the site blocks scripts)
- [ ] Estimate the shaft speed from the signal instead of trusting the nominal value
- [ ] Rule and forest together on a rig where the 150x limit was not set

## Later

- [ ] A faster sensor (above 10 kHz), so that bearing damage itself becomes visible on the node
- [ ] Show how one machine changes over time
- [ ] Password for the database before it is opened to other computers
