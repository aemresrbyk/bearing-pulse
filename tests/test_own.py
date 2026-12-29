"""Tests for recording, retraining and diagnosis. Synthetic signals only: no dataset, no hardware.

    python tests/test_own.py
"""
import contextlib
import io
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "sim")]
import diagnose  # noqa: E402
import edge  # noqa: E402
import fan  # noqa: E402
import record  # noqa: E402
import train_own  # noqa: E402

STEP = int(256 * 1e9 / edge.FS)


def packets(x, t0=1_800_000_000_000_000_000, **extra):
    return [{"t0": t0 + i * STEP, "fs": edge.FS, "x": x[i * 256:(i + 1) * 256].tolist(), **extra}
            for i in range(len(x) // 256)]


def test_recorder(tmp):
    x = np.arange(256 * 20) / 1000
    P = packets(x)
    rec = record.Recorder()
    for i, p in enumerate(P):
        if i != 10:                                        # one packet is lost
            rec.add({**p, "t0": p["t0"] + (-1) ** i * 10_000_000})      # 10 ms of clock jitter
    for bad in (None, {}, {"t0": 1, "fs": 3200, "x": ["a"]}, {"t0": 1, "fs": 100, "x": [1.0]}):
        rec.add(bad)
    assert [len(s) for s in rec.segments] == [10, 9] and rec.bad == 4
    rec.save(tmp / "gap.npz", label="normal", speed=12.0, note="", node="n")
    W, meta = record.load_session(tmp / "gap.npz")
    assert W.shape == (2 + 2, edge.WINDOW) and not meta["synthetic"]
    # inside a window the ramp never jumps, so no window spans the gap
    assert np.abs(np.diff(W, axis=1) - 0.001).max() < 1e-5 and np.abs(W.mean(1)).max() < 1e-9
    whole = record.Recorder()
    for p in P:
        whole.add(p)
    assert abs(whole.fs_measured - edge.FS) < 0.01
    print("recorder: gap found, jitter tolerated, bad packets skipped")


def test_retrain(tmp):
    own, fw = tmp / "own", tmp / "fw"
    for i, (label, volts) in enumerate([(l, v) for v in (8, 10, 12) for l in fan.LABELS] * 2):
        rec = record.Recorder()
        for p in packets(fan.fan(label, volts, seconds=12, seed=i), truth=label):
            rec.add(p)
        rec.save(own / f"{i:02d}.npz", label=label, speed=float(volts), note="", node="sim")
    shutil.copytree(edge.C_DIR, fw)                        # never touch the real firmware from a test
    edge.C_DIR, edge.LIB, edge._lib = fw, tmp / "own.so", None
    try:
        train_own.main(["--data", str(own), "--export"])
        raise AssertionError("simulated data was exported without --allow-synthetic")
    except SystemExit as e:
        assert "simulated" in str(e)
    train_own.main(["--data", str(own), "--export", "--allow-synthetic"])   # also checks C == scikit-learn
    assert edge.model_classes() == ["normal", "imbalance"]
    assert "BE_N_CLASS 2" in (fw / "model_classes.h").read_text()
    x = fan.fan("imbalance", 12, seconds=1, seed=99)[: edge.WINDOW]
    assert edge.predict(x - x.mean())["label"] == "imbalance"
    print("retrain: 2-class model exported, compiled and used without touching the firmware")


def defect(rate, seconds=10, fs=12000, level=1.0, seed=0):
    """Clicks at `rate` per second (1 % random slip) that ring at 3.2 kHz, in unit noise."""
    rng = np.random.default_rng(seed)
    n = int(seconds * fs)
    x = np.zeros(n)
    x[(np.cumsum(rng.normal(1, 0.01, int(rate * seconds * 0.95))) / rate * fs).astype(int)] = level * 3
    t = np.arange(int(0.005 * fs)) / fs
    return np.convolve(x, np.exp(-t * 900) * np.sin(2 * np.pi * 3200 * t))[:n] + rng.normal(0, 1, n)


def test_diagnose(tmp):
    freqs = diagnose.fault_freqs(1797)
    ref = diagnose.bearing.fault_freqs(1797)
    assert np.allclose([freqs["outer"], freqs["inner"], freqs["ball"]], [ref["BPFO"], ref["BPFI"], 2 * ref["BSF"]])
    for fault in diagnose.FAULTS:
        got = [diagnose.diagnose(defect(freqs[fault], seed=s), 12000, freqs)[0] for s in range(10)]
        assert got == [fault] * 10, (fault, got)
    rng = np.random.default_rng(1)
    alarms = {s: sum(diagnose.diagnose(rng.normal(size=s * 12000), 12000, freqs)[0] is not None for _ in range(300))
              for s in (1, 5)}
    print(f"diagnose: 30/30 synthetic defects right, false alarms in 300 noise signals: {alarms} (key = seconds)")
    assert max(alarms.values()) <= 3
    # a weak defect may be detected, but the text must not name the part as if it were certain
    weak, ev, _ = diagnose.diagnose(defect(freqs["outer"], level=0.45), 12000, freqs)
    assert weak == "outer" and ev[0].ratio < diagnose.STRONG and "too weak to name" in diagnose.explain(weak, ev, 10)
    # wrong shaft speed must not produce a confident answer for the wrong part
    assert diagnose.diagnose(defect(freqs["outer"]), 12000, diagnose.fault_freqs(1500))[0] is None
    # shaft speed from the signal: found within 0.1 % when there is a line, refused in plain noise
    t = np.arange(120000) / 12000
    shaft = sum(np.sin(2 * np.pi * h * 1740 / 60 * t + h) for h in (1, 2, 3)) + rng.normal(size=len(t))
    assert abs(diagnose.find_speed(shaft, 12000, 1790) / 1740 - 1) < 1e-3
    assert "looks like 17" in diagnose.speed_warning(shaft, 12000, 1790) and diagnose.speed_warning(shaft, 12000, 1742) is None
    # steady tones of a healthy machine, one of them close to a fault frequency, are not bearing damage
    tones = sum(np.sin(2 * np.pi * f0 * t) for f0 in (3000, 3000 + freqs["outer"], 3000 - freqs["outer"], 60, 120))
    healthy = tones + rng.normal(size=len(t))
    assert diagnose.diagnose(healthy, 12000, freqs)[0] is None
    assert diagnose.diagnose(healthy, 12000, freqs, whitening=False)[0] == "outer"      # what whitening is for
    assert not any(diagnose.find_speed(rng.normal(size=120000), 12000, 1790) for _ in range(100))
    for bad in (np.zeros(12000), np.ones(100), np.full(12000, np.nan)):
        try:
            diagnose.diagnose(bad, 12000, freqs)
            raise AssertionError("bad signal accepted")
        except ValueError:
            pass
    try:                                                   # ADXL345 rate: honest refusal, not a guess
        diagnose.diagnose(rng.normal(size=6400), 3200, freqs)
        raise AssertionError("3200 Hz accepted")
    except ValueError as e:
        assert "not recorded" in str(e)
    np.savetxt(tmp / "x.csv", defect(freqs["inner"]))
    diagnose.main([str(tmp / "x.csv"), "--fs", "12000", "--rpm", "1797", "--html", str(tmp / "r.html")])
    out = io.StringIO()                                    # several files, one of them missing
    with contextlib.redirect_stdout(out):
        diagnose.main([str(tmp / "x.csv"), str(tmp / "gone.csv"), "--fs", "12000", "--rpm", "1797"])
    first, second = out.getvalue().splitlines()
    assert "inner" in first and "error" in second
    page = (tmp / "r.html").read_text(encoding="utf-8")
    assert "Fault signature: inner" in page and "http" not in page     # nothing is loaded from the network


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        test_recorder(Path(d))
        test_diagnose(Path(d))
        test_retrain(Path(d))
    print("ok")
