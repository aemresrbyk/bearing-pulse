"""The complete firmware in Espressif's ESP32 emulator, talking to a real broker over TLS.

    python tests/test_emulator.py path/to/qemu-system-xtensa

Emulator: https://github.com/espressif/qemu/releases (the qemu-xtensa-softmmu package). Also needs PlatformIO,
Mosquitto and internet: the ESP-IDF Ethernet driver is downloaded, and the node asks a time server.

What is real here: the tasks, the watchdog, features and model on an Xtensa CPU, the TLS handshake with
certificate check, MQTT login, the result buffer. What is not: Wi-Fi, the sensor (made-up signal) and the timing.
The test kills the broker, brings the bridge back later than the node, and checks that no result is missing.
"""
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bridge"))
import mqtt_to_influx as bridge  # noqa: E402
D = ROOT / ".local" / "emulator"
IDF = "https://raw.githubusercontent.com/espressif/esp-idf/v6.1.1/components/esp_eth/src/openeth/"
TLS_PORT, PLAIN_PORT = 18883, 18884
OUTAGE_S = int(os.environ.get("OUTAGE_S", 60))


def sh(*cmd, **kw):
    subprocess.run([str(c) for c in cmd], check=True, capture_output=True, **kw)


def prepare():
    lib = D / "lib" / "openeth"
    lib.mkdir(parents=True, exist_ok=True)
    for name in ("esp_eth_mac_openeth.c", "openeth.h", "esp_openeth.h"):
        if not (lib / name).exists():
            (lib / name).write_bytes(urllib.request.urlopen(IDF + name, timeout=30).read())
    # own CA and broker certificate. 10.0.2.2 is this computer, seen from inside the emulator
    sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-subj", "/CN=emulator-ca",
       "-keyout", D / "ca.key", "-out", D / "ca.crt")
    sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", D / "server.key",
       "-out", D / "server.csr")
    (D / "san").write_text("subjectAltName=IP:10.0.2.2,IP:127.0.0.1\n")
    sh("openssl", "x509", "-req", "-in", D / "server.csr", "-CA", D / "ca.crt", "-CAkey", D / "ca.key",
       "-CAcreateserial", "-days", "30", "-extfile", D / "san", "-out", D / "server.crt")
    (D / "passwd").unlink(missing_ok=True)
    (D / "passwd").touch(0o600)
    sh("mosquitto_passwd", "-b", D / "passwd", "node", "test")
    (D / "mosquitto.conf").write_text(
        f"per_listener_settings true\nlistener {PLAIN_PORT} 127.0.0.1\nallow_anonymous true\n"
        f"listener {TLS_PORT} 127.0.0.1\nallow_anonymous false\npassword_file {D}/passwd\n"
        f"cafile {D}/ca.crt\ncertfile {D}/server.crt\nkeyfile {D}/server.key\n")
    (D / "emulator_secrets.h").write_text(
        f'#pragma once\n#define MQTT_HOST "10.0.2.2"\n#define MQTT_PORT {TLS_PORT}\n#define MQTT_USER "node"\n'
        '#define MQTT_PASSWORD "test"\n#define OTA_PASSWORD "test"\n'
        f'static const char MQTT_CA_CERT[] = R"PEM(\n{(D / "ca.crt").read_text()})PEM";\n')


def build():
    subprocess.run(["pio", "run", "-s", "-e", "emulator"], cwd=ROOT / "firmware", check=True)
    b = ROOT / "firmware" / ".pio" / "build" / "emulator"
    boot_app0 = next(Path.home().glob(".platformio/packages/framework-arduinoespressif32*/tools/partitions/boot_app0.bin"))
    flash = bytearray(b"\xff" * (4 << 20))
    for offset, f in ((0x1000, b / "bootloader.bin"), (0x8000, b / "partitions.bin"), (0xE000, boot_app0),
                      (0x10000, b / "firmware.bin")):
        data = f.read_bytes()
        flash[offset:offset + len(data)] = data
    (D / "flash.bin").write_bytes(flash)


class Broker:
    def start(self):
        self.p = subprocess.Popen(["mosquitto", "-c", D / "mosquitto.conf"], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        time.sleep(1)
        assert self.p.poll() is None, "mosquitto did not start"

    def stop(self):
        self.p.terminate()
        self.p.wait()


def wait(condition, seconds, what):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return
        time.sleep(0.5)
    raise AssertionError(f"timeout: {what}. Log: {D / 'serial.log'}")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    prepare()
    build()
    model, status, stored = {}, [], []

    def store(lines):                            # in place of the database
        for line in lines:
            kind, fields, t = line.split(" ")
            values = dict(f.split("=") for f in fields.split(","))
            stored.append(int(t))
            if kind.startswith("model"):
                model[int(t)] = values
            else:
                status.append({k: float(v) for k, v in values.items()})

    bridge.write, bridge.FLUSH_S = store, 1.0
    threading.Thread(target=bridge.flush_forever, daemon=True).start()
    broker = Broker()
    broker.start()
    client = bridge.make_client("127.0.0.1", PLAIN_PORT)
    client.loop_start()
    log = open(D / "serial.log", "w")
    qemu = subprocess.Popen([sys.argv[1], "-machine", "esp32", "-m", "4M", "-nographic",
                             "-drive", f"file={D / 'flash.bin'},if=mtd,format=raw",
                             "-nic", "user,model=open_eth"], stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    try:
        wait(lambda: len(model) > 30 and status, 120, "first results")
        print(f"connected over TLS, {len(model)} results, status: {status[-1]}")
        broker.p.kill()                                   # no goodbye, like a power cut
        broker.p.wait()
        client.loop_stop()                                # and the bridge comes back later than the node
        print(f"bridge off for {OUTAGE_S} s, broker for {OUTAGE_S - 15} s")
        time.sleep(OUTAGE_S - 15)
        before = time.time_ns()
        broker.start()
        time.sleep(15)
        client.reconnect()
        client.loop_start()
        wait(lambda: any(t > before + 25e9 for t in list(model)), 120, "results after the outage")
        time.sleep(12)                                    # one more status message
    finally:
        qemu.terminate()
        client.loop_stop()
        if broker.p.poll() is None:
            broker.stop()

    t = np.array(sorted(model))
    steps = np.diff(t) / 1e9
    last = status[-1]
    print(f"{len(t)} results over {(t[-1] - t[0]) / 1e9:.0f} s, longest step {steps.max():.2f} s "
          f"(one window is 0.32 s), last status: {last}")
    text = (D / "serial.log").read_text(errors="replace")
    boots = len(re.findall(r"bearing pulse node1, reset reason", text))
    assert boots == 1, f"the node restarted {boots - 1} times"
    assert last["results_lost"] == 0 and last["backlog"] < 20
    seconds = (t[-1] - t[0]) / 1e9
    missing = round(seconds / 0.32) + 1 - len(t)
    holes = [(round((a - t[0]) / 1e9, 1), round(d, 2)) for a, d in zip(t, steps) if d > 0.45]
    print(f"missing windows: {missing}, holes (second, length): {holes}")
    assert abs(missing) <= last["windows_dropped"], "results are missing and the node did not report it"
    rms = np.array([float(m["rms"]) for m in model.values()])
    assert abs(np.median(rms) - np.hypot(0.05 / 2 ** 0.5, 0.02 / 3 ** 0.5)) < 0.003, np.median(rms)
    print("ok")


if __name__ == "__main__":
    main()
