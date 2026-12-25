# Phase 5: Field-ready

TLS and passwords work. Buffering, updates and self-recovery are written and compile, but need the board to be tested.

## Goal

Turn the demo into something that would survive outside the desk: lost Wi-Fi, remote updates, battery,
security.

## Steps

### 17. Security

Without protection, anyone on the network could read the data or publish a fake "all normal".

- [`scripts/make_certs.sh`](../scripts/make_certs.sh) creates a small private certificate authority, a
  broker certificate signed by it, and a random MQTT password stored hashed by `mosquitto_passwd`.
  Everything lands in `.local/` and `.env`, both git-ignored.
- [`services/mosquitto.conf`](../services/mosquitto.conf) has two listeners:

| Port | Bound to | Auth | Used by |
|---|---|---|---|
| 1883 | 127.0.0.1 only | none | the bridge, on the same laptop |
| 8883 | whole network | TLS + username/password | sensor nodes |

Tested with the simulator in `--tls` mode (connects exactly like the ESP32 will): right password → data
arrives; wrong or missing password → `not authorised`.

### 15. Survive connection loss

Every result is stored with the time it was measured and sent oldest first when the broker is back. The buffer holds 1024
results, about 5.5 minutes. When it is full the oldest are dropped and counted, and the count is in the status message.

The network runs in its own task. In the first version it shared a loop with the analysis, and an attempt to reach a broker
that is switched off can block for seconds, so the node would have lost measurements during exactly the outage the buffer
was meant for.

The node also starts measuring before it has Wi-Fi or knows the time. Results carry the time since boot and get their real
timestamp when they are sent.

### Recover without a visit

- **Watchdog:** a task that hangs for 60 s restarts the node.
- **Sensor:** if no samples arrive for a second, the node configures the sensor again and counts it.
- **Status message** every 10 s, with an alert when it stops ([Phase 4](04-tinyml-on-esp32.md)).

### 16. Updates over Wi-Fi

ArduinoOTA with a password: `pio run -e ota -t upload`.

Deep sleep only pays off on a battery node that measures a few windows and sleeps. This one runs from USB, so I will measure
the current first.

## Results

| | |
|---|---|
| Broker rejects wrong / missing password | yes |
| Data lost during a 5-minute outage | not measured |
| Current draw (active / sleep) | not measured |
| Estimated battery life | not measured |

## What went wrong

See step 15: network and analysis in one loop. Found by reading the code, not by a test.

## Next

[Phase 6: Custom board](06-custom-pcb.md)
