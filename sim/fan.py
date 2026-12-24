"""Synthetic fan vibration, only to test the recording and training scripts before the hardware arrives.

A fan with tape on one blade pulls outward once per turn, so its spectrum grows a line at the shaft
frequency, and the force rises with speed squared. The amplitudes below are guesses, not measurements:
a model trained on this proves that the pipeline runs, and says nothing about a real fan.
"""
import numpy as np

import edge

LABELS = ["normal", "imbalance"]
BLADES = 7
RATED_V, RATED_HZ = 12.0, 50.0      # 12 V fan, about 3000 rpm


def fan(label, volts=12.0, seconds=60, seed=0):
    """Acceleration in g at 3200 Hz, as the ADXL345 would report it (gravity already removed)."""
    rng = np.random.default_rng(seed)
    fr = RATED_HZ * volts / RATED_V * rng.uniform(0.98, 1.02)     # same voltage, slightly different speed
    t = np.arange(int(seconds * edge.FS)) / edge.FS
    # speed wanders a little during a run
    phase = 2 * np.pi * np.cumsum(fr * (1 + 0.003 * np.sin(2 * np.pi * 0.2 * t))) / edge.FS
    speed2 = (volts / RATED_V) ** 2
    unbalance = {"normal": 0.03, "imbalance": 0.15}[label] * rng.uniform(0.8, 1.2)   # no fan is perfect
    x = speed2 * (unbalance * np.sin(phase)
                  + 0.02 * np.sin(2 * phase + 1)
                  + 0.04 * np.sin(BLADES * phase + 2))
    x += rng.normal(0, 0.03, len(t))
    return np.round(np.clip(x, -edge.RANGE_G, edge.RANGE_G) / edge.LSB_G) * edge.LSB_G
