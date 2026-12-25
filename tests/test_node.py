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
import edge  # noqa: E402
import mqtt_to_influx as bridge  # noqa: E402

PROGRAM = r"""
#include "node_core.h"
int main() {
  Result memory[4];
  Backlog b;
  b.begin(memory, 4);
  for (int i = 0; i < 10; i++) {                   // 10 results into 4 places: 6 oldest must go
    Result r = {};
    r.us = i * 320000LL;
    for (int k = 0; k < BE_N_FEAT; k++) r.f[k] = -1.234567e-5f * (k + 1);
    r.label = i % BE_N_CLASS;
    r.conf = 0.5f;
    if (i == 9) r.f[3] = NAN;
    b.push(r);
  }
  char msg[512], tiny[40];
  printf("%d %u %d\n", b.size(), (unsigned)b.lost, resultJson(tiny, sizeof tiny, b.oldest(), 0));
  while (b.size()) {
    if (resultJson(msg, sizeof msg, b.oldest(), 1800000000000000000LL) < 0) return 1;
    puts(msg);
    b.pop();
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


if __name__ == "__main__":
    test_bridge()
    head, *lines = run()
    assert head == "4 6 -1", head                                     # kept, lost, "did not fit"
    msgs = [json.loads(line) for line in lines]                       # every line is valid JSON
    assert [m["t"] for m in msgs] == [1_800_000_000_000_000_000 + i * 320_000_000 for i in range(6, 10)]
    classes = edge.model_classes()
    assert [m["label"] for m in msgs] == [classes[i % len(classes)] for i in range(6, 10)]
    assert set(msgs[0]) == {"t", *edge.FEATURE_NAMES, "label", "confidence"}      # same keys as the simulator
    assert abs(msgs[0]["rms"] + 1.234567e-5) < 1e-10
    line, = bridge.to_lines("node1", "model", msgs[0])
    assert line.startswith("model,node=node1 rms=") and line.endswith(str(msgs[0]["t"]))
    assert msgs[3]["kurtosis"] is None                                # NaN became null
    print("node: oldest results dropped first, messages match the simulator and the bridge")
    print("ok")
