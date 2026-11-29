// Copy this file to src/secrets.h and fill in your values.
// secrets.h is git-ignored: never commit real credentials.
#pragma once

#define WIFI_SSID     "your-wifi-name"
#define WIFI_PASSWORD "your-wifi-password"

// Laptop running Mosquitto. Its IP must be in the broker certificate: scripts/make_certs.sh <this-ip>
#define MQTT_HOST     "192.168.1.10"
#define MQTT_PORT     8883
#define MQTT_USER     "from-.env"           // from .env (MQTT_USER)
#define MQTT_PASSWORD "from-.env"           // from .env (MQTT_PASSWORD)

// Over-the-air updates (pio run -e ota -t upload, with BP_OTA_PASSWORD set to the same value)
#define OTA_PASSWORD  "choose-one"

// Contents of .local/certs/ca.crt, so the node can check it is talking to our broker.
static const char MQTT_CA_CERT[] = R"PEM(
-----BEGIN CERTIFICATE-----
paste .local/certs/ca.crt here
-----END CERTIFICATE-----
)PEM";
