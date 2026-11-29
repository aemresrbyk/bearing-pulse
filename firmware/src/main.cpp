// Bearing Pulse sensor node.
// ADXL345 over SPI at 3200 Hz -> 1024-sample windows -> features + Random Forest on the ESP32
// -> MQTT over TLS, in the same JSON format as sim/node_sim.py (so bridge and Grafana stay unchanged).
// Wiring: hardware/02-wiring.svg
#include <Arduino.h>
#include <SPI.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <ArduinoOTA.h>
#include <sys/time.h>
#include "bearing_edge.h"
#include "secrets.h"

#define NODE     "node1"
#define AXIS     0      // 0 = X, 1 = Y, 2 = Z: mount so this axis is radial to the fan shaft, like CWRU's sensor
#define SEND_RAW 0      // 1 = also publish raw samples (~27 kB/s), needed to record our own dataset

const int PIN_SCK = 18, PIN_MISO = 19, PIN_MOSI = 23, PIN_CS = 5, PIN_INT1 = 4;
const uint32_t FS = 3200;

// ---------- ADXL345 (register numbers from the datasheet) ----------
enum : uint8_t {
  DEVID = 0x00, BW_RATE = 0x2C, POWER_CTL = 0x2D, INT_ENABLE = 0x2E, INT_MAP = 0x2F,
  DATA_FORMAT = 0x31, DATAX0 = 0x32, FIFO_CTL = 0x38, FIFO_STATUS = 0x39
};
const float G_PER_LSB = 0.0039f;  // full-resolution mode: 3.9 mg per bit at every range
const int WATERMARK = 16;         // INT1 fires when the 32-deep FIFO holds 16 samples (every 5 ms)
SPISettings adxlSpi(5000000, MSBFIRST, SPI_MODE3);  // datasheet: SPI mode 3, max 5 MHz

void adxlWrite(uint8_t reg, uint8_t v) {
  SPI.beginTransaction(adxlSpi);
  digitalWrite(PIN_CS, LOW);
  SPI.transfer(reg);
  SPI.transfer(v);
  digitalWrite(PIN_CS, HIGH);
  SPI.endTransaction();
}

void adxlRead(uint8_t reg, uint8_t *buf, int n) {
  SPI.beginTransaction(adxlSpi);
  digitalWrite(PIN_CS, LOW);
  SPI.transfer(reg | 0x80 | (n > 1 ? 0x40 : 0));  // bit 7 = read, bit 6 = several bytes in one go
  for (int i = 0; i < n; i++) buf[i] = SPI.transfer(0);
  digitalWrite(PIN_CS, HIGH);
  SPI.endTransaction();
}

bool adxlBegin() {
  uint8_t id;
  adxlRead(DEVID, &id, 1);
  if (id != 0xE5) {
    Serial.printf("ADXL345 not found (DEVID 0x%02X, expected 0xE5): check wiring\n", id);
    return false;
  }
  adxlWrite(POWER_CTL, 0x00);              // standby while configuring
  adxlWrite(DATA_FORMAT, 0x0B);            // full resolution, ±16 g, 4-wire SPI, INT active high
  adxlWrite(BW_RATE, 0x0F);                // 3200 Hz output rate
  adxlWrite(FIFO_CTL, 0x80 | WATERMARK);   // stream mode: FIFO keeps the newest 32 samples
  adxlWrite(INT_MAP, 0x00);                // every interrupt on INT1
  adxlWrite(INT_ENABLE, 0x02);             // watermark interrupt only
  adxlWrite(POWER_CTL, 0x08);              // start measuring
  return true;
}

// ---------- sampling: its own high-priority task, so Wi-Fi delays never overflow the 10 ms FIFO ----------
static float win[2][BE_WINDOW];      // double buffer: one filling, one being processed
static int64_t winEnd[2];            // time of the last sample in each window, ns since 1970
static QueueHandle_t fullQ, freeQ;   // buffer indexes: filled windows -> loop(), processed -> sampler
static SemaphoreHandle_t dataReady;
static volatile uint32_t windowsDropped = 0;

int64_t nowNs() {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (int64_t)tv.tv_sec * 1000000000LL + (int64_t)tv.tv_usec * 1000;
}

void IRAM_ATTR onInt1() {
  BaseType_t woke = pdFALSE;
  xSemaphoreGiveFromISR(dataReady, &woke);
  if (woke) portYIELD_FROM_ISR();
}

void sampler(void *) {
  int w = 0, n = 0;
  for (;;) {
    // INT1 is level-type: if it stayed high we would miss the next edge, so also poll every 20 ms
    xSemaphoreTake(dataReady, pdMS_TO_TICKS(20));
    uint8_t status;
    adxlRead(FIFO_STATUS, &status, 1);
    for (int k = status & 0x3F; k > 0; k--) {
      uint8_t b[6];
      adxlRead(DATAX0, b, 6);   // reading all 6 data bytes pops one sample from the FIFO
      delayMicroseconds(5);     // datasheet: 5 us between FIFO reads
      win[w][n++] = (int16_t)(b[2 * AXIS] | (b[2 * AXIS + 1] << 8)) * G_PER_LSB;
      if (n == BE_WINDOW) {
        winEnd[w] = nowNs();
        int next;
        if (xQueueReceive(freeQ, &next, 0) == pdTRUE) {  // loop() has a free buffer: hand this one over
          xQueueSend(fullQ, &w, 0);
          w = next;
        } else {
          windowsDropped++;                              // loop() still busy: overwrite this window
        }
        n = 0;
      }
    }
  }
}

// ---------- results waiting to be sent (connection loss, step 15) ----------
struct Result { int64_t t; float f[BE_N_FEAT]; int label; float conf; };
const int BACKLOG = 512;               // 512 windows x 0.32 s = 2.7 min offline; 32 kB of RAM
static Result backlog[BACKLOG];
static int head = 0, count = 0;        // oldest entry, number of entries
static uint32_t resultsLost = 0;

void keep(const Result &r) {
  if (count == BACKLOG) { head = (head + 1) % BACKLOG; count--; resultsLost++; }  // full: drop the oldest
  backlog[(head + count) % BACKLOG] = r;
  count++;
}

// ---------- MQTT ----------
WiFiClientSecure net;
PubSubClient mqtt(net);
const char *CLASSES[BE_N_CLASS] = {"normal", "inner", "ball", "outer"};
const char *FEATURES[BE_N_FEAT] = {"rms", "peak", "crest", "kurtosis", "band0", "band1",
                                   "band2", "band3", "band4", "band5", "band6", "band7"};

bool publishResult(const Result &r) {
  char msg[512];
  int p = snprintf(msg, sizeof msg, "{\"t\":%lld", (long long)r.t);
  for (int i = 0; i < BE_N_FEAT; i++)  // NaN is not valid JSON: send null, the bridge skips the message
    p += isfinite(r.f[i]) ? snprintf(msg + p, sizeof msg - p, ",\"%s\":%.6g", FEATURES[i], r.f[i])
                          : snprintf(msg + p, sizeof msg - p, ",\"%s\":null", FEATURES[i]);
  snprintf(msg + p, sizeof msg - p, ",\"label\":\"%s\",\"confidence\":%.3f}", CLASSES[r.label], r.conf);
  return mqtt.publish("bearingpulse/" NODE "/model", msg);
}

void publishRaw(const float *x, int64_t tEnd) {  // 4 packets of 256 samples, like the simulator
  static char msg[4096];
  for (int s = 0; s < BE_WINDOW; s += 256) {
    int64_t t0 = tEnd - (int64_t)(BE_WINDOW - 1 - s) * 1000000000LL / FS;
    int p = snprintf(msg, sizeof msg, "{\"t0\":%lld,\"fs\":%u,\"x\":[", (long long)t0, FS);
    for (int i = 0; i < 256; i++) p += snprintf(msg + p, sizeof msg - p, i ? ",%.4f" : "%.4f", x[s + i]);
    snprintf(msg + p, sizeof msg - p, "]}");
    mqtt.publish("bearingpulse/" NODE "/raw", msg);
  }
}

void keepConnected() {  // retry every 5 s; sampling and the backlog keep running in the meantime
  static uint32_t last = 0;
  if (mqtt.connected() || millis() - last < 5000) return;
  last = millis();
  if (WiFi.status() != WL_CONNECTED) { WiFi.reconnect(); return; }
  if (mqtt.connect("bearing-" NODE, MQTT_USER, MQTT_PASSWORD)) Serial.println("MQTT connected");
  else Serial.printf("MQTT connect failed, state %d\n", mqtt.state());
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
  pinMode(PIN_CS, OUTPUT);
  digitalWrite(PIN_CS, HIGH);
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_CS);
  while (!adxlBegin()) delay(2000);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // Wi-Fi power saving adds send delays; this node is mains powered
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print('.'); }
  Serial.printf(" %s\n", WiFi.localIP().toString().c_str());

  // Real time is needed twice: timestamps on every result, and checking the broker certificate's dates
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  while (time(nullptr) < 1700000000) delay(200);

  net.setCACert(MQTT_CA_CERT);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(4096);  // default 256 bytes is too small for one raw packet

  ArduinoOTA.setHostname("bearing-" NODE);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.begin();

  fullQ = xQueueCreate(1, sizeof(int));
  freeQ = xQueueCreate(1, sizeof(int));
  int spare = 1;
  xQueueSend(freeQ, &spare, 0);  // the sampler starts on buffer 0, buffer 1 is free
  dataReady = xSemaphoreCreateBinary();
  attachInterrupt(PIN_INT1, onInt1, RISING);
  xTaskCreatePinnedToCore(sampler, "sampler", 4096, nullptr, configMAX_PRIORITIES - 1, nullptr, 1);
}

void loop() {
  ArduinoOTA.handle();
  keepConnected();
  mqtt.loop();

  int w;
  if (xQueueReceive(fullQ, &w, pdMS_TO_TICKS(10)) == pdTRUE) {
    float *x = win[w];
    // CWRU's sensor does not see gravity, the ADXL345 does (up to 1 g on one axis): remove the window mean
    float mean = 0;
    for (int i = 0; i < BE_WINDOW; i++) mean += x[i];
    mean /= BE_WINDOW;
    for (int i = 0; i < BE_WINDOW; i++) x[i] -= mean;

    Result r;
    r.t = winEnd[w];
    be_features(x, r.f);
    float prob[BE_N_CLASS];
    r.label = be_predict(r.f, prob);
    r.conf = prob[r.label];
    if (SEND_RAW && mqtt.connected()) publishRaw(x, r.t);  // raw data is not kept while offline: too big
    xQueueSend(freeQ, &w, 0);
    keep(r);
  }

  // send oldest first; at most 20 per pass so OTA and MQTT keep-alive still get time
  for (int i = 0; i < 20 && count && mqtt.connected() && publishResult(backlog[head]); i++) {
    head = (head + 1) % BACKLOG;
    count--;
  }

  static uint32_t lastLog = 0;
  if (millis() - lastLog > 10000) {
    lastLog = millis();
    Serial.printf("mqtt %s, backlog %d, results lost %u, windows dropped %u\n",
                  mqtt.connected() ? "up" : "down", count, resultsLost, windowsDropped);
  }
}
