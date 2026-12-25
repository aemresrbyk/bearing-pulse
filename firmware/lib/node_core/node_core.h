// The parts of the node that need no hardware: result buffer and message format.
// Plain C++11 without Arduino, so tests/test_node.py can compile and check them on the laptop.
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include "bearing_edge.h"

struct Result {
  int64_t us;              // esp_timer time of the last sample, microseconds since boot
  int64_t ns;              // wall-clock time, 0 until it is first sent. Fixed then, so a repeat is an exact copy
  float f[BE_N_FEAT];
  float conf;
  int32_t label;
};

// Results that are not yet known to be in the database. Every result has a sequence number. It leaves the buffer
// when the bridge confirms it, or when the buffer is full and it is the oldest (counted in `lost`).
class Backlog {
 public:
  void begin(Result *memory, int capacity) { buf = memory; cap = capacity; first = 0; n = 0; }
  void push(const Result &r) {
    if (n == cap) { first++; n--; lost++; }
    buf[(first + n) % cap] = r;
    n++;
  }
  // Everything up to and including seq is stored.
  void confirm(uint32_t seq) {
    while (n > 0 && first <= seq) { first++; n--; }
  }
  Result *get(uint32_t seq) { return seq >= first && seq < first + n ? &buf[seq % cap] : nullptr; }
  uint32_t oldest() const { return first; }
  int size() const { return (int)n; }
  uint32_t lost = 0;

 private:
  Result *buf = nullptr;
  uint32_t cap = 0, first = 0, n = 0;
};

// Decides which result goes out next. At most WINDOW are on the way; if the bridge confirms nothing for
// RETRY_MS, or the connection was new, sending starts again at the oldest.
class Sender {
 public:
  static const uint32_t WINDOW = 64, RETRY_MS = 10000;
  void restart(const Backlog &b, uint32_t now) { next = b.oldest(); progress = now; }
  bool pick(const Backlog &b, uint32_t now, uint32_t *seq) {
    if (next < b.oldest()) next = b.oldest();
    if (next == b.oldest()) progress = now;                       // nothing on the way
    else if (now - progress > RETRY_MS) restart(b, now);
    if (next >= b.oldest() + b.size() || next >= b.oldest() + WINDOW) return false;
    *seq = next;
    return true;
  }
  void sent() { next++; }
  void confirmed(uint32_t now) { progress = now; }

 private:
  uint32_t next = 0, progress = 0;
};

// Result -> the JSON that sim/node_sim.py also sends, plus what the bridge needs to confirm it:
// boot (random number per start), seq, and the oldest seq the node still has.
// Returns the length, or -1 if it did not fit.
inline int resultJson(char *out, int size, const Result &r, uint32_t boot, uint32_t seq, uint32_t oldest) {
  static const char *const NAMES[BE_N_FEAT] = {"rms", "peak", "crest", "kurtosis", "band0", "band1",
                                               "band2", "band3", "band4", "band5", "band6", "band7"};
  int p = snprintf(out, size, "{\"t\":%lld,\"boot\":%lu,\"seq\":%lu,\"oldest\":%lu", (long long)r.ns,
                   (unsigned long)boot, (unsigned long)seq, (unsigned long)oldest);
  for (int i = 0; i < BE_N_FEAT && p < size; i++)  // NaN is not valid JSON: send null, the bridge skips it
    p += isfinite(r.f[i]) ? snprintf(out + p, size - p, ",\"%s\":%.6g", NAMES[i], (double)r.f[i])
                          : snprintf(out + p, size - p, ",\"%s\":null", NAMES[i]);
  if (p < size)
    p += snprintf(out + p, size - p, ",\"label\":\"%s\",\"confidence\":%.3f}", be_class_names[r.label], (double)r.conf);
  return p < size ? p : -1;
}
