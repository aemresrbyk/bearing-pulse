"""MQTT -> InfluxDB 3 bridge. Subscribes to bearingpulse/<node>/<kind> and writes line protocol.

    raw       {"t0": ns, "fs": Hz, "x": [...]}   -> one point per sample in measurement "raw"
    features  {"t": ns, "rms": .., ...}          -> one point per window in measurement "features"
    model     same as features + "label", "confidence"
    status    {"t": ns, "uptime_s": .., ...}     -> the node's own health, every 10 s

Results from the real node also carry boot, seq and oldest. After a batch is in the database the bridge answers on
bearingpulse/<node>/ack with the last seq up to which nothing is missing, and the node deletes its copies. Without an
answer the node sends them again. A repeat has the same timestamp, so the database keeps one.
"""
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request

import paho.mqtt.client as mqtt

INFLUX = os.environ.get("INFLUX_URL", "http://127.0.0.1:8181")
DB = os.environ.get("INFLUX_DB", "bearingpulse")
TOKEN = os.environ.get("INFLUX_TOKEN", "")          # set by scripts/stack.sh
WRITE_URL = f"{INFLUX}/api/v3/write_lp?db={DB}&precision=nanosecond"
FLUSH_S = 1.0   # each write waits ~0.5 s for InfluxDB's WAL, so one write per message can't keep up

MAX_PENDING = 2_000_000   # lines kept while the database is down: about 10 min of raw data, hours of results

pending, lock = [], threading.Lock()


def name(s):
    """Tag, field or measurement name for line protocol. It may come from the network, so nothing in it may end the name."""
    s = " ".join(str(s).split("\n")).replace("\\", "/")
    return "".join("\\" + c if c in ", =" else c for c in s) or "none"


def text(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_lines(node, kind, msg):
    """Convert one MQTT message into InfluxDB line protocol."""
    tags = f"node={name(node)}"
    if "truth" in msg:
        tags += f",truth={name(msg['truth'])}"
    if kind == "raw":
        dt = int(1e9 / msg["fs"])
        return [f"raw,{tags} x={v} {msg['t0'] + i * dt}" for i, v in enumerate(msg["x"])]
    fields = []
    for k, v in msg.items():
        if k in ("t", "truth", "boot", "seq", "oldest"):
            continue
        if not isinstance(v, str) and not math.isfinite(v):
            raise ValueError(f"{k} is {v}")
        fields.append(f"{name(k)}={text(v) if isinstance(v, str) else float(v)}")
    if kind == "model":   # numeric copy of the label: Grafana alerts need a number, not a string
        fields.append(f"fault={float(msg['label'] != 'normal')}")
    return [f"{name(kind)},{tags} {','.join(fields)} {msg['t']}"]


class Received:
    """Which results of one node have arrived without a gap."""

    def __init__(self):
        self.boot, self.last = None, -1

    def add(self, boot, seq, oldest):
        if boot != self.boot:                       # node or bridge was restarted
            self.boot, self.last = boot, oldest - 1
        self.last = max(self.last, oldest - 1)      # what the node no longer has can't be waited for
        if seq == self.last + 1:                    # after a gap: don't confirm, the node will repeat from there
            self.last = seq


received = {}             # node -> Received, guarded by lock
publish = None            # set by make_client()


def write(lines):
    req = urllib.request.Request(WRITE_URL, data="\n".join(lines).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})
    urllib.request.urlopen(req, timeout=5).read()


def store(lines):
    """Write the lines, without those the database refuses for their content."""
    try:
        write(lines)
    except urllib.error.HTTPError as e:
        if e.code not in (400, 413, 422):   # not the content's fault, e.g. 401 or 503
            raise
        reason = e.read()[:300].decode(errors="replace")
        if "authorization" in reason.lower():       # InfluxDB answers 400, not 401, to a malformed token
            raise RuntimeError(reason) from None
        # InfluxDB 3 stores the good lines of such a batch itself. A lone line sent again would block everything after it
        if "partial write" in reason or len(lines) == 1:
            print(f"the database refused: {e.code} {reason}", flush=True)
            return
        store(lines[: len(lines) // 2])
        store(lines[len(lines) // 2:])


def on_message(client, userdata, m):
    _, node, kind = m.topic.split("/")
    if kind == "ack":           # our own answers
        return
    seq = None
    try:
        msg = json.loads(m.payload)
        if kind == "model" and "seq" in msg:
            seq = int(msg["boot"]), int(msg["seq"]), int(msg["oldest"])
        lines = to_lines(node, kind, msg)
    except Exception as e:      # a malformed message must not kill the bridge
        print(f"bad message on {m.topic}: {e}", flush=True)
        lines = []
    with lock:
        pending.extend(lines)
        if seq:                 # also for a bad message: repeating it would not make it better
            received.setdefault(node, Received()).add(*seq)


def flush():
    """Write everything that is waiting. If the database is down the lines stay for the next round."""
    global pending
    with lock:
        batch, pending = pending, []
        answers = {node: (r.boot, r.last) for node, r in received.items()}
    if not batch:
        return
    try:
        store(batch)
    except Exception as e:      # not reachable. Lines already stored are sent twice: same timestamp, so no duplicates
        return keep(batch, e)
    for node, (boot, seq) in answers.items():
        if publish:
            publish(f"bearingpulse/{node}/ack", json.dumps({"boot": boot, "seq": seq}))


def keep(batch, error):
    global pending
    with lock:
        pending = batch + pending
        lost = max(0, len(pending) - MAX_PENDING)
        pending = pending[lost:]
        if lost:                # never confirm what was thrown away: start again at the oldest the node still has
            received.clear()
    print(f"write failed, {len(pending)} lines waiting, {lost} oldest dropped: {error}", flush=True)


def flush_forever():
    while True:
        time.sleep(FLUSH_S)
        flush()


def make_client(host, port):
    global publish
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="bridge")
    c.on_message = on_message
    c.on_connect = lambda cl, *a: cl.subscribe("bearingpulse/+/+")   # re-subscribe after reconnect
    c.connect(host, port)
    publish = c.publish
    return c


if __name__ == "__main__":
    make_client(os.environ.get("MQTT_HOST", "127.0.0.1"), 1883).loop_start()   # MQTT in its own thread
    flush_forever()
