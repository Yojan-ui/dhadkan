// Dhadkan CONTACT node: ESP32-S3 (with PSRAM) + a piezo contact pickup or an analog accelerometer, pressed
// against the machine's bearing housing -> POST /api/ingest/reading (kind "vibration", 16 kHz).
//
// NOT TESTED ON HARDWARE. Written against the Arduino-ESP32 core 3.x. The server side is the same as for
// hardware/esp32_vibration (tested with tools/sim_device.py).
//
// Why this node: a shed is 75-120 dB. A microphone hears the whole shed; a sensor pressed onto the metal of
// ONE machine mostly feels that machine (structure-borne), and airborne shed noise barely couples into it.
// The old node (MPU6050 at ~1 kHz, 184 Hz filter) is too slow for bearing faults, which ring at 1.5-5 kHz.
// This node samples at 16 kHz, the same rate as the sound pipeline, so the same per-machine detectors learn it.
//
// Parts (confirm local prices; no part here is endorsed):
//   * ESP32-S3 dev board with PSRAM (an "N8R8"-type module): 2 s at 16 kHz is 64 KB, too much for plain RAM
//     next to Wi-Fi.
//   * Sensor, either:
//       a) a 27 mm piezo disc glued (epoxy) to a steel washer on a strong magnet, with a buffer: an op-amp
//          (rail-to-rail, e.g. MCP6002) wired as a voltage follower, 1 MOhm from its input to mid-rail
//          (two 100 kOhm resistors from 3.3 V to GND), piezo between input and mid-rail. Cheapest.
//       b) an analog MEMS accelerometer breakout with >= 5 kHz bandwidth (ADXL1002-class), on a magnet.
//          Better repeatability, costs more.
//   * Output to SENSOR_PIN (an ADC1 pin: ADC2 does not work while Wi-Fi is on). Keep the cable short and
//     shielded; tie the shield to GND at the board only.
// Mounting: on the bearing housing, same spot every time (paint a mark), magnet on clean flat metal. Not on a
// guard or a cover: they rattle on their own.
//
// What it does every READ_EVERY_S seconds:
//   1. samples SENSOR_PIN at 16 kHz for 2 s (busy-wait timing, the same way as the MPU6050 node)
//   2. removes the DC offset (the mid-rail bias) and scales to int16
//   3. sends it signed (HMAC, NTP time) with a sequence number; offline: keeps QUEUE_N readings in PSRAM

#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <time.h>
#include "mbedtls/base64.h"
#include "mbedtls/md.h"

const char* WIFI_SSID = "your-shed-wifi";        // edit
const char* WIFI_PASS = "your-password";         // edit
const char* SERVER    = "http://192.168.1.10:8600/api/ingest/reading";  // the shed PC running make serve
const char* DEVICE    = "esp32-contact-1";
const char* MACHINE   = "chakki-1";
const char* DEVICE_KEY_HEX = "paste-the-64-hex-characters-from-make-device-key";  // edit; keep it secret

const int   SENSOR_PIN   = 4;      // ADC1 channel on most ESP32-S3 boards; check yours
const int   SR_HZ        = 16000;
const int   N_SAMPLES    = 32000;  // 2 s
const int   GAIN         = 8;      // ADC counts -> int16; raise if readings are tiny, lower if they clip
const int   READ_EVERY_S = 600;    // one reading every 10 minutes
const int   QUEUE_N      = 3;

RTC_DATA_ATTR uint32_t seq = 0;
int16_t* samples = nullptr;        // in PSRAM

struct Pending { uint32_t seq; String b64; };
Pending queue[QUEUE_N];
int qlen = 0;

void sample() {
  const uint32_t period_us = 1000000UL / SR_HZ;   // 62.5 us rounds to 62: about 16.1 kHz, sent as SR_HZ
  uint32_t next = micros();
  for (int i = 0; i < N_SAMPLES; i++) {            // raw 12-bit counts straight into the PSRAM buffer
    while ((int32_t)(micros() - next) < 0) {}
    samples[i] = (int16_t)analogRead(SENSOR_PIN);
    next += period_us;
  }
  int64_t sum = 0;
  for (int i = 0; i < N_SAMPLES; i++) sum += samples[i];
  const int32_t mid = (int32_t)(sum / N_SAMPLES);  // DC offset: the bias point
  for (int i = 0; i < N_SAMPLES; i++) {
    int32_t v = ((int32_t)samples[i] - mid) * GAIN;
    samples[i] = (int16_t)constrain(v, -32768, 32767);
  }
}

String toBase64() {
  const size_t inLen = N_SAMPLES * sizeof(int16_t);
  const size_t cap = (inLen * 4) / 3 + 8;
  unsigned char* out = (unsigned char*)ps_malloc(cap);
  size_t outLen = 0;
  mbedtls_base64_encode(out, cap, &outLen, (const unsigned char*)samples, inLen);
  String s = String((const char*)out).substring(0, outLen);
  free(out);
  return s;
}

// hex HMAC-SHA256(key, ts + "\n" + body), the same as server/devicekeys.sign
String signBody(const String& ts, const String& body) {
  uint8_t key[32];
  for (int i = 0; i < 32; i++) key[i] = (uint8_t)strtoul(String(DEVICE_KEY_HEX).substring(2 * i, 2 * i + 2).c_str(), nullptr, 16);
  uint8_t mac[32];
  const mbedtls_md_info_t* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  mbedtls_md_context_t ctx;
  mbedtls_md_init(&ctx);
  mbedtls_md_setup(&ctx, md, 1);
  mbedtls_md_hmac_starts(&ctx, key, sizeof(key));
  String head = ts + "\n";
  mbedtls_md_hmac_update(&ctx, (const unsigned char*)head.c_str(), head.length());
  mbedtls_md_hmac_update(&ctx, (const unsigned char*)body.c_str(), body.length());
  mbedtls_md_hmac_finish(&ctx, mac);
  mbedtls_md_free(&ctx);
  char hex[65];
  for (int i = 0; i < 32; i++) sprintf(hex + 2 * i, "%02x", mac[i]);
  return String(hex);
}

bool post(uint32_t s, const String& b64) {
  if (WiFi.status() != WL_CONNECTED) return false;
  time_t now = time(nullptr);
  if (now < 1700000000) return false;             // clock not synced yet: the server would refuse it
  HTTPClient http;
  http.begin(SERVER);
  http.addHeader("Content-Type", "application/json");
  String body = String("{\"device\":\"") + DEVICE + "\",\"seq\":" + s + ",\"machine\":\"" + MACHINE +
                "\",\"kind\":\"vibration\",\"sr\":" + SR_HZ + ",\"source\":\"live\",\"samples_b64\":\"" + b64 + "\"}";
  String ts = String((uint32_t)now);
  http.addHeader("X-Dhadkan-Device", DEVICE);
  http.addHeader("X-Dhadkan-Ts", ts);
  http.addHeader("X-Dhadkan-Sig", signBody(ts, body));
  int code = http.POST(body);
  http.end();
  return code >= 200 && code < 300;   // 4xx means the server refused it; it would refuse a resend too
}

void flushQueue() {
  while (qlen > 0 && post(queue[0].seq, queue[0].b64)) {
    for (int i = 1; i < qlen; i++) queue[i - 1] = queue[i];
    qlen--;
  }
}

void setup() {
  Serial.begin(115200);
  if (!psramFound()) { Serial.println("no PSRAM: use an ESP32-S3 board with PSRAM"); while (true) delay(1000); }
  samples = (int16_t*)ps_malloc(N_SAMPLES * sizeof(int16_t));
  analogReadResolution(12);
  analogSetPinAttenuation(SENSOR_PIN, ADC_11db);  // ~0-3.1 V input range
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  configTime(0, 0, "pool.ntp.org", "time.google.com");  // UTC; signatures carry unix seconds
}

void loop() {
  sample();
  String b64 = toBase64();
  uint32_t s = seq++;
  flushQueue();
  if (qlen > 0 || !post(s, b64)) {
    if (qlen == QUEUE_N) {                       // full: drop the oldest, keep the newest
      for (int i = 1; i < QUEUE_N; i++) queue[i - 1] = queue[i];
      qlen--;
    }
    queue[qlen++] = {s, b64};
    Serial.printf("offline, queued %d\n", qlen);
  }
  delay((uint32_t)READ_EVERY_S * 1000UL);
}
