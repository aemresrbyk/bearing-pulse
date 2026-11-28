# Phase 5: Field-ready

**Status:** 🟨 TLS + password done · buffering, OTA and deep sleep wait for hardware

## Goal

Turn the demo into something that would survive outside the desk: lost Wi-Fi, remote updates, battery,
security.

## Steps

### 17. Security ✅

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

### 15. Survive connection loss ⏳ hardware

Buffer results in memory (or flash) while Wi-Fi/MQTT is down; send them when the link returns. Test by
switching the router off for 5 minutes.

### 16. OTA updates and deep sleep ⏳ hardware

- Update firmware over Wi-Fi without a USB cable
- Deep sleep between measurements; measure current draw and estimate battery life

## Results

| | |
|---|---|
| Broker rejects wrong / missing password | ✅ |
| Data lost during a 5-minute outage | ⏳ |
| Current draw (active / sleep) | ⏳ |
| Estimated battery life | ⏳ |

## What went wrong

_Filled in after the hardware run._

## Next

→ [Phase 6: Custom board](06-custom-pcb.md)
