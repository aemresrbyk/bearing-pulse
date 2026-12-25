"""What was lost between the node and the database? For the outage test and the first run on the board.

    python src/check_link.py --minutes 10

Every window is 0.32 s, so the time between the first and the last result says how many there should be. Compares that
with what arrived, lists the gaps, and shows what the node itself reported. Needs scripts/stack.sh start.
"""
import argparse
import json
import urllib.parse
import urllib.request

import numpy as np

import edge

STEP = edge.WINDOW / edge.FS
COUNTERS = ["results_lost", "windows_dropped", "fifo_overflows", "sensor_restarts"]


def query(sql):
    token = json.loads((edge.ROOT / ".local" / "influx-token.json").read_text())["token"]
    url = "http://127.0.0.1:8181/api/v3/query_sql?" + urllib.parse.urlencode({"db": "bearingpulse", "q": sql, "format": "json"})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def analyse(t_ns):
    """(expected windows, arrived, real window length in s, gaps as (start ns, missing windows))"""
    t = np.unique(np.asarray(t_ns, dtype=np.int64))
    if len(t) < 3:
        raise SystemExit("fewer than 3 results in this period: is the node running?")
    d = np.diff(t) / 1e9
    step = float(np.median(d))                       # the sensor's own clock is a little off 3200 Hz
    missing = np.round(d / step).astype(int) - 1
    gaps = [(int(t[i]), int(missing[i])) for i in np.flatnonzero(missing > 0)]
    return len(t) + int(missing.clip(0).sum()), len(t), step, gaps


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--node", default="node1")
    a = ap.parse_args()
    if not a.node.isalnum():
        ap.error("--node: letters and digits only")
    where = f"where node = '{a.node}' and time > now() - interval '{int(a.minutes * 60)} seconds' order by time"
    rows = query(f"select time from model {where}")
    expected, arrived, step, gaps = analyse([np.datetime64(r["time"], "ns").astype(np.int64) for r in rows])
    print(f"{arrived} of {expected} windows arrived, {expected - arrived} missing ({1 - arrived / expected:.2%})")
    print(f"sample rate by the node's clock: {edge.WINDOW / step:.0f} Hz (nominal {edge.FS})")
    for start, n in gaps[:20]:
        print(f"  {np.datetime64(start, 'ns').astype('datetime64[s]')} UTC: {n} windows, {n * step:.1f} s")
    status = query(f"select * from status {where}")
    if status:
        print("reported by the node since boot: " + ", ".join(f"{k} {status[-1].get(k, 0) or 0:.0f}" for k in COUNTERS))


if __name__ == "__main__":
    main()
