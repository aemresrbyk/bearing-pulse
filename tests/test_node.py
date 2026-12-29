"""The node's result buffer and message format, compiled on the laptop and checked against the bridge.

    python tests/test_node.py        # needs a C++ compiler and paho-mqtt, no hardware, no dataset
"""
import io
import json
import subprocess
import sys
import tempfile
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "bridge")]
import check_link  # noqa: E402
import edge  # noqa: E402
import mqtt_to_influx as bridge  # noqa: E402

PROGRAM = r"""
#include <assert.h>
#include "node_core.h"
int main() {
  Result memory[4];
  Backlog b;
  b.begin(memory, 4);
  for (int i = 0; i < 10; i++) {                   // 10 results into 4 places: 6 oldest must go
    Result r = {};
    r.ns = 1800000000000000000LL + i * 320000000LL;
    for (int k = 0; k < BE_N_FEAT; k++) r.f[k] = -1.234567e-5f * (k + 1);
    r.label = i % BE_N_CLASS;
    r.conf = 0.5f;
    if (i == 9) r.f[3] = NAN;
    b.push(r);
  }
  assert(b.size() == 4 && b.lost == 6 && b.oldest() == 6 && !b.get(5) && !b.get(10));

  Sender s;
  uint32_t seq;
  s.restart(b, 0);
  for (uint32_t want = 6; want < 10; want++) { assert(s.pick(b, 100, &seq) && seq == want); s.sent(); }
  assert(!s.pick(b, 200, &seq));                   // all on the way
  b.confirm(7);
  s.confirmed(5000);
  assert(b.size() == 2 && b.oldest() == 8);
  assert(!s.pick(b, 14000, &seq));                 // still waiting for 8 and 9
  assert(s.pick(b, 15100, &seq) && seq == 8);      // no answer for 10 s: again from the oldest
  b.confirm(3);                                    // late answer: nothing happens
  assert(b.size() == 2);

  char msg[512], tiny[40];
  assert(resultJson(tiny, sizeof tiny, *b.get(8), 1, 8, 8) == -1);
  for (uint32_t i = 8; i < 10; i++) {
    if (resultJson(msg, sizeof msg, *b.get(i), 77, i, b.oldest()) < 0) return 1;
    puts(msg);
  }
}
"""


def run():
    lib = ROOT / "firmware" / "lib"
    with tempfile.TemporaryDirectory() as d:
        src, model, exe = Path(d) / "t.cpp", Path(d) / "model.o", Path(d) / "t"
        src.write_text(PROGRAM)
        subprocess.run(["cc", "-c", "-o", model, lib / "bearing_edge" / "model.c"], check=True)
        subprocess.run(["c++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", lib / "bearing_edge",
                        "-I", lib / "node_core", "-o", exe, src, model], check=True)
        return subprocess.run([exe], check=True, capture_output=True, text=True).stdout.splitlines()


def test_bridge():
    """Database down: keep the lines. Database refuses them: drop them, or nothing gets through any more."""
    sent, real = [], bridge.write

    def fail(error):
        def write(lines):
            raise error
        return write

    try:
        bridge.pending = ["a", "b"]
        bridge.write = fail(ConnectionRefusedError())
        bridge.flush()
        assert bridge.pending == ["a", "b"]
        bridge.write = fail(urllib.error.HTTPError("", 503, "", {}, io.BytesIO()))
        bridge.flush()
        assert bridge.pending == ["a", "b"]
        bridge.write = fail(urllib.error.HTTPError("", 401, "", {}, io.BytesIO()))      # wrong token: not the data's fault
        bridge.flush()
        assert bridge.pending == ["a", "b"]
        bridge.write = sent.extend
        bridge.flush()
        assert sent == ["a", "b"] and not bridge.pending
        bridge.pending = ["bad"]
        bridge.write = fail(urllib.error.HTTPError("", 400, "", {}, io.BytesIO(b"parse error")))
        bridge.flush()
        assert not bridge.pending
    finally:
        bridge.write = real
    for value in (None, float("nan")):
        try:
            bridge.to_lines("n", "model", {"t": 1, "rms": value, "label": "normal"})
            raise AssertionError(f"{value} accepted")
        except (TypeError, ValueError):
            pass
    print("bridge: retries when the database is down, drops what it refuses")


def test_one_bad_line():
    """The database refuses a whole batch because of one line. Only that line may be lost."""
    stored, real = [], bridge.write

    def write(lines):
        if "bad" in lines:
            raise urllib.error.HTTPError("", 400, "", {}, io.BytesIO(b"parse error"))
        stored.extend(lines)

    try:
        bridge.write, bridge.pending = write, [f"l{i}" for i in range(500)] + ["bad"] + [f"m{i}" for i in range(500)]
        bridge.flush()
        assert len(stored) == 1000 and not bridge.pending, len(stored)

        # a wrong token is not the data's fault, although InfluxDB answers 400 to it
        bridge.write = lambda lines: (_ for _ in ()).throw(
            urllib.error.HTTPError("", 400, "", {}, io.BytesIO(b'{"error": "Authorization header was malformed"}')))
        bridge.pending = ["a"]
        bridge.flush()
        assert bridge.pending == ["a"]

        calls = []

        def write_then_down(lines):                  # the database disappears while the bad line is being looked for
            calls.append(1)
            if len(calls) > 3:
                raise ConnectionRefusedError()
            write(lines)

        stored.clear()
        bridge.write, bridge.pending = write_then_down, ["a", "b", "bad", "c"]
        bridge.flush()
        assert "bad" in bridge.pending or "c" in bridge.pending
        assert {"a", "b", "c"} <= {*stored, *bridge.pending}
    finally:
        bridge.write, bridge.pending = real, []
    # names come from the network and end up in the line format
    line, = bridge.to_lines("no de,1", "model", {"t": 1, "label": 'a"b\\', "truth": "x y"})
    assert line == 'model,node=no\\ de\\,1,truth=x\\ y label="a\\"b\\\\",fault=1.0 1', line
    print("bridge: one refused line costs one line")


def test_confirm():
    """The bridge confirms only what is stored and only up to the first gap."""
    r = bridge.Received()
    for seq, last in ((5, 5), (6, 6), (8, 6), (9, 6), (7, 7), (8, 8), (6, 8)):
        r.add(1, seq, 5)
        assert r.last == last, (seq, r.last)
    r.add(1, 21, 20)                                 # the node dropped 9 to 19 itself
    assert r.last == 19
    r.add(2, 0, 0)                                   # node restarted
    assert (r.boot, r.last) == (2, 0)

    answers, real = [], bridge.write
    message = type("M", (), {"topic": "bearingpulse/n/model", "payload": b'{"t":1,"boot":3,"seq":0,"oldest":0,"label":"normal"}'})
    bridge.publish = lambda topic, text: answers.append((topic, json.loads(text)))
    try:
        bridge.write = lambda lines: (_ for _ in ()).throw(ConnectionRefusedError())
        bridge.on_message(None, None, message)
        bridge.flush()
        assert not answers                           # not in the database, so no answer
        bridge.write = lambda lines: None
        bridge.flush()
        assert answers == [("bearingpulse/n/ack", {"boot": 3, "seq": 0})]
        bridge.keep(["x"] * (bridge.MAX_PENDING + 1), "test")          # thrown away, so no longer confirmed
        assert not bridge.received
        bridge.pending.clear()
    finally:
        bridge.write, bridge.publish = real, None


def test_check_link():
    t = [i * 321_000_000 for i in range(100) if not 40 <= i < 50]            # 10 windows missing, clock 0.3 % off
    expected, arrived, step, gaps = check_link.analyse(t)
    assert (expected, arrived) == (100, 90) and abs(step - 0.321) < 1e-9 and gaps == [(39 * 321_000_000, 10)]


if __name__ == "__main__":
    test_bridge()
    test_one_bad_line()
    test_check_link()
    test_confirm()
    msgs = [json.loads(line) for line in run()]                       # every line is valid JSON
    assert [m["t"] for m in msgs] == [1_800_000_000_000_000_000 + i * 320_000_000 for i in (8, 9)]
    classes = edge.model_classes()
    assert [m["label"] for m in msgs] == [classes[i % len(classes)] for i in (8, 9)]
    assert set(msgs[0]) == {"t", "boot", "seq", "oldest", *edge.FEATURE_NAMES, "label", "confidence"}
    assert abs(msgs[0]["rms"] + 1.234567e-5) < 1e-10
    line, = bridge.to_lines("node1", "model", msgs[0])
    assert line.startswith("model,node=node1 rms=") and line.endswith(str(msgs[0]["t"]))
    assert msgs[1]["kurtosis"] is None                                # NaN became null
    assert "seq" not in line
    print("node: oldest results dropped first, messages match the simulator and the bridge")
    print("ok")
