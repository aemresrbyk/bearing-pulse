# Technical audit, 29 December 2026

Read: all source, firmware, tests, documents. Run: every test except the emulator test (needs Espressif's QEMU, not installed). No hardware was used.

## Strongest parts, worth reusing

- `diagnose.py`: geometry → envelope spectrum → noise-floor statistics → an answer that may be "unclear". No training, explains itself.
- One feature implementation in Python and one in C, held together by a test; the class list travels with the generated model.
- Result buffer with sequence numbers and confirmation after storage (`node_core.h`, bridge).
- Recorder that never lets a window cross a lost packet, and sessions as the unit of cross-validation.

## Findings

| # | Finding | Weight | State |
|---|---|---|---|
| 1 | Steady tones pass the old rule as bearing damage: 30 of 35 healthy fan-end blocks | high | **fixed**, [page 8](08-generalisation.md) |
| 2 | Without a database token InfluxDB answers 400. The bridge took that for bad data, threw every result away and told the node it was stored | high | **fixed**, tested against InfluxDB 3 |
| 2b | A batch refused as a whole (too large, unreadable) was dropped as a whole. InfluxDB 3 itself keeps the good lines of a mixed batch | low | **fixed**, tested |
| 3 | Node names and text from the network went into the line format unescaped | medium | **fixed**, tested |
| 4 | The 83.1 % of the chip model shares bearings between training and test; on other machines it guesses | high | **measured and stated** |
| 5 | A wrong shaft speed gives a confident wrong answer (`279.mat`) | medium | **warning added** |
| 6 | The ADXL345 model had steps and range but no noise | medium | added in `validate_edge.py`; training without it changes little |
| 7 | `test_node.py` was not part of CI | low | **fixed** |
| 8 | Ball faults are not found | high | open. No tested band or method helps |
| 9 | Raw packets are dated with the nominal rate; the sensor's oscillator differs | medium | open, needs the real board |
| 10 | Envelope band fixed at 2 to 5 kHz | medium | open; ten bands gave nothing better on CWRU |
| 11 | OTA password and MQTT user are shared by all nodes | low | open, one node exists |

## Limits of the evidence

- **Bandwidth.** Bearing damage rings at 2 to 5 kHz and above. The ADXL345 ends at 1600 Hz, so the node cannot see early damage. A sensor with at least
  10 kHz bandwidth is the hardware change that matters.
- **Sampling.** 1024 samples are 0.32 s: 3.1 Hz resolution, too coarse to separate BPFO from the third shaft harmonic at low speed.
- **Leakage.** Any split by time or load on CWRU repeats the same physical bearing. Only splits by defect size, bearing or rig count.
- **Artificial damage.** All three datasets use machined defects.
- **No own data.** Nothing here was measured by this project's hardware.
