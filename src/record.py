"""Phase 3, step 11: record labelled vibration from the node into data/own/.

The node must send raw samples: flash it with `pio run -e record -t upload`, or use the simulator.

    python src/record.py --label normal    --speed 12 --seconds 120
    python src/record.py --label imbalance --speed 12 --seconds 120

One run = one file = one *session*. Training holds out whole sessions, so make several short ones and
switch the fan between normal and imbalance each time instead of recording all of one label first.
"""
import argparse
import json
import re
import threading
import time
from pathlib import Path

import numpy as np

import edge

OWN = edge.ROOT / "data" / "own"


class Recorder:
    """Joins raw MQTT packets into gap-free segments.

    A lost packet would put a jump in the middle of a window, and a jump looks like an impact. So a
    packet is appended only if it starts where the previous one ended; otherwise a new segment begins.
    """

    def __init__(self):
        self.segments, self.expected = [], None
        self.first_t0 = self.last_t0 = None
        self.n = self.n_before_last = self.bad = 0
        self.synthetic = False

    def add(self, msg):
        try:
            x = np.asarray(msg["x"], dtype=np.float32)
            t0, fs = int(msg["t0"]), int(msg["fs"])
            if fs != edge.FS or x.ndim != 1 or not len(x) or not np.isfinite(x).all():
                raise ValueError
        except (KeyError, TypeError, ValueError):
            self.bad += 1
            return
        self.synthetic |= "truth" in msg                      # only the simulator knows the truth
        length = len(x) * 1e9 / fs
        # Half a packet of tolerance: clock jitter passes, one lost packet does not
        if self.expected is None or abs(t0 - self.expected) > length / 2:
            self.segments.append([])
        self.segments[-1].append(x)
        self.expected = t0 + length
        if self.first_t0 is None:
            self.first_t0 = t0
        self.last_t0, self.n_before_last = t0, self.n
        self.n += len(x)

    @property
    def fs_measured(self):
        """Samples per second by the node's clock. Only meaningful without gaps."""
        if len(self.segments) != 1 or self.last_t0 == self.first_t0:
            return float("nan")
        return self.n_before_last / ((self.last_t0 - self.first_t0) / 1e9)

    def save(self, path, **meta):
        parts = [np.concatenate(s) for s in self.segments]
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, x=np.concatenate(parts), lengths=[len(p) for p in parts], fs=edge.FS,
                            fs_measured=self.fs_measured, synthetic=self.synthetic, **meta)


def load_session(path):
    """One recording -> (windows with their mean removed, metadata). No window crosses a gap."""
    with np.load(path) as d:
        meta = {k: d[k].item() for k in ("label", "speed", "synthetic", "note", "fs_measured")}
        segments = np.split(d["x"], np.cumsum(d["lengths"])[:-1])
    W = [s[: len(s) // edge.WINDOW * edge.WINDOW].reshape(-1, edge.WINDOW) for s in segments]
    W = np.concatenate(W).astype(np.float64)
    return W - W.mean(1, keepdims=True), meta                 # the firmware removes the mean too (gravity)


def main():
    import paho.mqtt.client as mqtt
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True, help="normal, imbalance, ...")
    ap.add_argument("--speed", type=float, required=True, help="fan supply in volts (LM2596 output)")
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--note", default="", help="e.g. 're-mounted sensor'")
    ap.add_argument("--node", default="node1")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--out", type=Path, default=OWN)
    args = ap.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.label):       # it becomes a file name and a C string
        ap.error("label: lower-case letters, digits and _ only")

    rec, lock = Recorder(), threading.Lock()

    def on_message(client, userdata, m):
        try:
            msg = json.loads(m.payload)
        except ValueError:
            msg = None
        with lock:
            rec.add(msg)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_message = on_message
    client.on_connect = lambda c, *a: c.subscribe(f"bearingpulse/{args.node}/raw")
    client.connect(args.host, 1883)
    client.loop_start()

    target, start, last_n, last_new = args.seconds * edge.FS, time.time(), 0, time.time()
    try:
        while rec.n < target:
            time.sleep(0.2)
            if rec.n != last_n:
                last_n, last_new = rec.n, time.time()
            print(f"\r{rec.n / edge.FS:6.1f} / {args.seconds:.0f} s, gaps: {max(len(rec.segments) - 1, 0)}", end="")
            if time.time() - last_new > 10:
                print("\nno raw data for 10 s: is the node running the 'record' firmware?")
                break
    except KeyboardInterrupt:
        print("\nstopped early")
    client.loop_stop()
    client.disconnect()

    with lock:
        if rec.n < edge.WINDOW:
            raise SystemExit("nothing saved: less than one window arrived")
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(start))
        path = args.out / f"{stamp}_{args.label}_{args.speed:g}V.npz"
        rec.save(path, label=args.label, speed=args.speed, note=args.note, node=args.node)
    print(f"\nsaved {path}: {rec.n / edge.FS:.1f} s, {len(rec.segments) - 1} gaps, {rec.bad} bad packets"
          + (", SYNTHETIC" if rec.synthetic else ""))
    if not np.isnan(rec.fs_measured):
        print(f"measured sample rate: {rec.fs_measured:.0f} Hz (nominal {edge.FS})")


if __name__ == "__main__":
    main()
