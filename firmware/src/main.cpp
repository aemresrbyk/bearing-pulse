// Bearing Pulse sensor node.
// ADXL345 over SPI at 3200 Hz -> 1024-sample windows -> features + Random Forest on the ESP32
// -> MQTT over TLS, in the same JSON format as sim/node_sim.py (so bridge and Grafana stay unchanged).
// Wiring: hardware/02-wiring.svg
//
// Three tasks, so that nothing slow can stop the sampling:
//   sampler  core 1, highest priority   sensor FIFO -> window
//   loop()   core 1                     window -> features -> label -> backlog
//   network  core 0                     Wi-Fi, MQTT, OTA, sends the backlog. May block for seconds
#include <Arduino.h>
#include <SPI.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <ArduinoOTA.h>
#include <esp_task_wdt.h>
#include <esp_timer.h>
#include <inttypes.h>
#include <sys/time.h>
#include "bearing_edge.h"
#include "node_core.h"
#ifdef EMULATOR
#include "emulator.h"       // virtual Ethernet instead of Wi-Fi, see tests/test_emulator.py
#else
#include "secrets.h"
#endif

#define NODE     "node1"
#define AXIS     0      // 0 = X, 1 = Y, 2 = Z: mount so this axis is radial to the fan shaft, like CWRU's sensor
#ifndef SEND_RAW
#define SEND_RAW 0      // 1 = also publish raw samples (~27 kB/s) for src/record.py: pio run -e record -t upload
#endif

#ifndef FAKE_SENSOR
#define FAKE_SENSOR 0   // 1 = made-up signal instead of the ADXL345: pio run -e nosensor -t upload
#endif

const int PIN_SCK = 18, PIN_MISO = 19, PIN_MOSI = 23, PIN_CS = 5, PIN_INT1 = 4;
const uint32_t FS = 3200;
const uint32_t WATCHDOG_MS = 60000;   // a task that hangs this long restarts the node

// ---------- ADXL345 (register numbers from the datasheet) ----------
enum : uint8_t {
  DEVID = 0x00, BW_RATE = 0x2C, POWER_CTL = 0x2D, INT_ENABLE = 0x2E, INT_MAP = 0x2F,
  DATA_FORMAT = 0x31, DATAX0 = 0x32, FIFO_CTL = 0x38, FIFO_STATUS = 0x39
};
const float G_PER_LSB = 0.0039f;  // full resolution. At 3200 Hz the lowest bit is always 0: real steps are 7.8 mg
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

// ---------- sampler ----------
static float win[2][BE_WINDOW];      // double buffer: one filling, one being processed
static int64_t winEnd[2];            // esp_timer time of the last sample in each window
static QueueHandle_t fullQ, freeQ;   // buffer indexes: filled windows -> loop(), processed -> sampler
static SemaphoreHandle_t dataReady;
static volatile uint32_t windowsDropped = 0, sensorRestarts = 0;

static volatile uint32_t fifoOverflows = 0;

#if FAKE_SENSOR
// 50 Hz, 0.05 g plus noise and gravity, delivered at 3200 Hz. It never overflows.
// Lets the board, Wi-Fi and dashboard be tried before the sensor is soldered. The label means nothing.
static int64_t fakeRead = 0;
bool sensorBegin() { fakeRead = esp_timer_get_time() * FS / 1000000; return true; }
int sensorWaiting() {
  int64_t behind = esp_timer_get_time() * FS / 1000000 - fakeRead;
  return behind > 31 ? 31 : (int)behind;
}
float sensorSample() {
  float t = (fakeRead++ % FS) / (float)FS;
  return 1.0f + 0.05f * sinf(2 * (float)M_PI * 50 * t) + ((int32_t)(esp_random() % 2001) - 1000) * 2e-5f;
}
#else
bool sensorBegin() { return adxlBegin(); }
int sensorWaiting() {
  uint8_t status;
  adxlRead(FIFO_STATUS, &status, 1);
  int n = status & 0x3F;
  return n > 33 ? 0 : n;      // 32 in the FIFO + 1 in the registers. More means a loose wire (0xFF)
}
float sensorSample() {
  uint8_t b[6];
  adxlRead(DATAX0, b, 6);     // reading all 6 data bytes pops one sample from the FIFO
  delayMicroseconds(5);       // datasheet: 5 us between FIFO reads
  return (int16_t)(b[2 * AXIS] | (b[2 * AXIS + 1] << 8)) * G_PER_LSB;
}
#endif

void IRAM_ATTR onInt1() {
  BaseType_t woke = pdFALSE;
  xSemaphoreGiveFromISR(dataReady, &woke);
  if (woke) portYIELD_FROM_ISR();
}

void sampler(void *) {
  esp_task_wdt_add(nullptr);
  while (!sensorBegin()) { esp_task_wdt_reset(); delay(2000); }
  int w = 0, n = 0;
  uint32_t lastSample = millis();
  for (;;) {
    esp_task_wdt_reset();
    // INT1 comes every 5 ms. If one edge is missed, look anyway, well before the FIFO is full (10 ms)
    xSemaphoreTake(dataReady, pdMS_TO_TICKS(6));
    int waiting = sensorWaiting();
    if (waiting >= 32) {                  // full: samples were lost. A gap inside a window looks like an impact
      fifoOverflows = fifoOverflows + 1;
      n = 0;
    }
    if (waiting) lastSample = millis();
    if (millis() - lastSample > 1000) {   // unplugged, or it lost power and forgot its settings
      n = 0;                              // never join samples from before and after the gap
      if (sensorBegin()) { sensorRestarts = sensorRestarts + 1; lastSample = millis(); }
      else delay(1000);
      continue;
    }
    for (int k = waiting; k > 0; k--) {
      win[w][n++] = sensorSample();
      if (n == BE_WINDOW) {
        winEnd[w] = esp_timer_get_time();
        int next;
        if (xQueueReceive(freeQ, &next, 0) == pdTRUE) {  // loop() has a free buffer: hand this one over
          xQueueSend(fullQ, &w, 0);
          w = next;
        } else {
          windowsDropped = windowsDropped + 1;           // loop() still busy: overwrite this window
        }
        n = 0;
      }
    }
  }
}

// ---------- shared between loop() and the network task ----------
static Backlog backlog;                 // results not yet confirmed, guarded by backlogLock
static Sender sender;                   // network task only
static uint32_t bootId;
static SemaphoreHandle_t backlogLock;
static volatile uint32_t analysisUs = 0;
struct RawWindow { int64_t us; float x[BE_WINDOW]; };
static QueueHandle_t rawQ;              // record build only

// ---------- network ----------
#ifndef EMULATOR
void linkBegin() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // Wi-Fi power saving adds send delays; this node is mains powered
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}
bool linkUp() { return WiFi.status() == WL_CONNECTED; }
void linkRetry() { WiFi.reconnect(); }
int linkRssi() { return WiFi.RSSI(); }
#endif

WiFiClientSecure net;
PubSubClient mqtt(net);

// Wall-clock time of boot. Results carry the time since boot and get their real time when they are sent,
// so the node can start measuring before it has ever reached a time server.
int64_t bootNs() {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (int64_t)tv.tv_sec * 1000000000LL + (int64_t)tv.tv_usec * 1000 - esp_timer_get_time() * 1000;
}
bool clockSet() { return time(nullptr) > 1700000000; }

void publishRaw(const RawWindow &r) {  // 4 packets of 256 samples, like the simulator
  static char msg[4096];
  int64_t end = bootNs() + r.us * 1000;
  for (int s = 0; s < BE_WINDOW; s += 256) {
    int64_t t0 = end - (int64_t)(BE_WINDOW - 1 - s) * 1000000000LL / FS;
    int p = snprintf(msg, sizeof msg, "{\"t0\":%lld,\"fs\":%" PRIu32 ",\"x\":[", (long long)t0, FS);
    for (int i = 0; i < 256; i++) p += snprintf(msg + p, sizeof msg - p, i ? ",%.4f" : "%.4f", r.x[s + i]);
    snprintf(msg + p, sizeof msg - p, "]}");
    mqtt.publish("bearingpulse/" NODE "/raw", msg);
  }
}

void publishStatus() {
  char msg[384];
  xSemaphoreTake(backlogLock, portMAX_DELAY);
  int waiting = backlog.size();
  uint32_t lost = backlog.lost;
  xSemaphoreGive(backlogLock);
  snprintf(msg, sizeof msg,
           "{\"t\":%lld,\"uptime_s\":%lld,\"backlog\":%d,\"results_lost\":%" PRIu32 ",\"windows_dropped\":%" PRIu32
           ",\"fifo_overflows\":%" PRIu32 ",\"sensor_restarts\":%" PRIu32 ",\"analysis_ms\":%.1f,\"rssi_dbm\":%d,\"heap_min\":%" PRIu32 "}",
           (long long)(bootNs() + esp_timer_get_time() * 1000), (long long)(esp_timer_get_time() / 1000000), waiting,
           lost, (uint32_t)windowsDropped, (uint32_t)fifoOverflows, (uint32_t)sensorRestarts, analysisUs / 1000.0, linkRssi(),
           (uint32_t)ESP.getMinFreeHeap());
  Serial.println(msg);
  if (mqtt.connected()) mqtt.publish("bearingpulse/" NODE "/status", msg);
}

// The bridge confirms what is in the database: {"boot":1,"seq":2}
void onAck(char *, uint8_t *payload, unsigned length) {
  char text[64];
  unsigned long boot, seq;
  snprintf(text, sizeof text, "%.*s", (int)length, (const char *)payload);
  if (sscanf(text, "{\"boot\": %lu, \"seq\": %lu}", &boot, &seq) != 2 || boot != bootId) return;
  xSemaphoreTake(backlogLock, portMAX_DELAY);
  uint32_t before = backlog.oldest();
  backlog.confirm(seq);
  if (backlog.oldest() != before) sender.confirmed(millis());
  xSemaphoreGive(backlogLock);
}

void sendBacklog() {  // at most 20 per pass so OTA and MQTT keep-alive still get time
  for (int i = 0; i < 20; i++) {
    char msg[512];
    uint32_t seq;
    xSemaphoreTake(backlogLock, portMAX_DELAY);
    bool any = sender.pick(backlog, millis(), &seq);
    if (any) {
      Result *r = backlog.get(seq);
      if (!r->ns) r->ns = bootNs() + r->us * 1000;
      resultJson(msg, sizeof msg, *r, bootId, seq, backlog.oldest());
    }
    xSemaphoreGive(backlogLock);
    if (!any || !mqtt.publish("bearingpulse/" NODE "/model", msg)) return;
    sender.sent();
  }
}

void network(void *) {
  esp_task_wdt_add(nullptr);
  linkBegin();
  configTime(0, 0, "pool.ntp.org", "time.google.com");   // also needed to check the certificate's dates

  net.setCACert(MQTT_CA_CERT);
  net.setHandshakeTimeout(10);   // seconds. The default (120) is longer than the watchdog
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onAck);
  mqtt.setSocketTimeout(5);      // seconds
  mqtt.setBufferSize(4096);      // default 256 bytes is too small for one raw packet

  ArduinoOTA.setHostname("bearing-" NODE);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.onProgress([](unsigned, unsigned) { esp_task_wdt_reset(); });
  bool otaStarted = false;
  uint32_t lastTry = 0, lastWifi = millis(), lastStatus = 0;

  for (;;) {
    esp_task_wdt_reset();
    if (linkUp()) {
      lastWifi = millis();
      if (!otaStarted) { ArduinoOTA.begin(); otaStarted = true; }
      ArduinoOTA.handle();
      if (!mqtt.connected() && clockSet() && millis() - lastTry > 5000) {
        if (mqtt.connect("bearing-" NODE, MQTT_USER, MQTT_PASSWORD)) {
          Serial.println("MQTT connected");
          mqtt.subscribe("bearingpulse/" NODE "/ack");
          xSemaphoreTake(backlogLock, portMAX_DELAY);
          sender.restart(backlog, millis());   // what was on the way may be gone
          xSemaphoreGive(backlogLock);
        }
        else Serial.printf("MQTT connect failed, state %d\n", mqtt.state());
        lastTry = millis();      // after the attempt, which can itself take seconds
      }
    } else if (millis() - lastWifi > 15000) {
      linkRetry();
      lastWifi = millis();
    }
    mqtt.loop();
    if (mqtt.connected()) sendBacklog();
    if (rawQ) {
      static RawWindow r;        // raw data is not kept while offline: too big
      while (xQueueReceive(rawQ, &r, 0) == pdTRUE)
        if (mqtt.connected()) { publishRaw(r); esp_task_wdt_reset(); }
    }
    if (millis() - lastStatus > 10000) { lastStatus = millis(); publishStatus(); }
    delay(10);
  }
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
  Serial.printf("\nbearing pulse " NODE ", reset reason %d\n", (int)esp_reset_reason());
  pinMode(PIN_CS, OUTPUT);
  digitalWrite(PIN_CS, HIGH);
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_CS);

  esp_task_wdt_config_t wdt = {};
  wdt.timeout_ms = WATCHDOG_MS;
  wdt.trigger_panic = true;                    // restart instead of only printing
  if (esp_task_wdt_reconfigure(&wdt) != ESP_OK) esp_task_wdt_init(&wdt);

  // 1024 results x 0.32 s = 5.5 min offline in 72 kB. Take less if the heap is short: TLS needs its share
  int cap = 1024;
  Result *memory;
  while (!(memory = (Result *)malloc(cap * sizeof(Result))) && cap > 16) cap /= 2;
  backlog.begin(memory, cap);
  Serial.printf("backlog: %d results, %.1f min\n", cap, cap * (float)BE_WINDOW / FS / 60);

  bootId = esp_random();
  backlogLock = xSemaphoreCreateMutex();
  dataReady = xSemaphoreCreateBinary();
  fullQ = xQueueCreate(1, sizeof(int));
  freeQ = xQueueCreate(1, sizeof(int));
  int spare = 1;
  xQueueSend(freeQ, &spare, 0);  // the sampler starts on buffer 0, buffer 1 is free
  if (SEND_RAW) rawQ = xQueueCreate(4, sizeof(RawWindow));   // 1.3 s of slack for a slow network

  attachInterrupt(PIN_INT1, onInt1, RISING);
  xTaskCreatePinnedToCore(sampler, "sampler", 4096, nullptr, configMAX_PRIORITIES - 1, nullptr, 1);
  xTaskCreatePinnedToCore(network, "network", 12288, nullptr, 1, nullptr, 0);
  esp_task_wdt_add(nullptr);     // loop() is watched too
}

void loop() {
  esp_task_wdt_reset();
  int w;
  if (xQueueReceive(fullQ, &w, pdMS_TO_TICKS(100)) != pdTRUE) return;
  int64_t start = esp_timer_get_time();
  float *x = win[w];
  // CWRU's sensor does not see gravity, the ADXL345 does (up to 1 g on one axis): remove the window mean
  float mean = 0;
  for (int i = 0; i < BE_WINDOW; i++) mean += x[i];
  mean /= BE_WINDOW;
  for (int i = 0; i < BE_WINDOW; i++) x[i] -= mean;

  Result r;
  r.us = winEnd[w];
  r.ns = 0;
  be_features(x, r.f);
  float prob[BE_N_CLASS];
  r.label = be_predict(r.f, prob);
  r.conf = prob[r.label];
  analysisUs = (uint32_t)(esp_timer_get_time() - start);

  if (rawQ) {
    static RawWindow raw;
    raw.us = r.us;
    memcpy(raw.x, x, sizeof raw.x);
    xQueueSend(rawQ, &raw, 0);     // full: this window is lost, record.py sees the gap
  }
  xQueueSend(freeQ, &w, 0);
  xSemaphoreTake(backlogLock, portMAX_DELAY);
  backlog.push(r);
  xSemaphoreGive(backlogLock);
}
