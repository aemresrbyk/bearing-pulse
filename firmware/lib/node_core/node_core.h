// The parts of the node that need no hardware: result buffer and message format.
// Plain C++11 without Arduino, so tests/test_node.py can compile and check them on the laptop.
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include "bearing_edge.h"

struct Result {
  int64_t us;              // esp_timer time of the last sample, microseconds since boot
  float f[BE_N_FEAT];
  float conf;
  int32_t label;
};

// Ring buffer that drops the oldest result when it is full.
class Backlog {
 public:
  void begin(Result *memory, int capacity) { buf = memory; cap = capacity; head = n = 0; }
  void push(const Result &r) {
    if (n == cap) { pop(); lost++; }
    buf[(head + n) % cap] = r;
    n++;
  }
  const Result &oldest() const { return buf[head]; }
  void pop() { head = (head + 1) % cap; n--; }
  int size() const { return n; }
  int capacity() const { return cap; }
  uint32_t lost = 0;

 private:
  Result *buf = nullptr;
  int cap = 0, head = 0, n = 0;
};

// Result -> the JSON that sim/node_sim.py also sends. bootNs: wall-clock time of boot, ns since 1970.
// Returns the length, or -1 if it did not fit.
inline int resultJson(char *out, int size, const Result &r, int64_t bootNs) {
  static const char *const NAMES[BE_N_FEAT] = {"rms", "peak", "crest", "kurtosis", "band0", "band1",
                                               "band2", "band3", "band4", "band5", "band6", "band7"};
  int p = snprintf(out, size, "{\"t\":%lld", (long long)(bootNs + r.us * 1000));
  for (int i = 0; i < BE_N_FEAT && p < size; i++)  // NaN is not valid JSON: send null, the bridge skips it
    p += isfinite(r.f[i]) ? snprintf(out + p, size - p, ",\"%s\":%.6g", NAMES[i], (double)r.f[i])
                          : snprintf(out + p, size - p, ",\"%s\":null", NAMES[i]);
  if (p < size)
    p += snprintf(out + p, size - p, ",\"label\":\"%s\",\"confidence\":%.3f}", be_class_names[r.label], (double)r.conf);
  return p < size ? p : -1;
}
