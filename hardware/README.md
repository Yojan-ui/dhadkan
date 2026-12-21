# Hardware

| path | what | status |
|---|---|---|
| phone microphone | 10 s readings, scored on the phone (`edge/runtime.py`, `.tflite`) | no Android app yet; laptop timings only |
| `esp32_vibration/` | ESP32 + MPU6050: 2 s of Z-axis vibration at ~1 kHz every 10 min, offline queue, sequence numbers, HMAC-signed posts (NTP time) | **not tested on hardware**; server side tested with the simulated device |
| `esp32_contact/` | ESP32-S3 (PSRAM) + a piezo contact pickup or an analog accelerometer on the bearing housing: 2 s at 16 kHz, same signing and queue. Feels one machine through the metal, so shed noise barely reaches it ([docs/NOISE.md](../docs/NOISE.md)) | **not built, not tested on hardware** |
| `tools/sim_device.py` | a simulated device that posts recordings or synthetic vibration to `/api/ingest/reading`, labelled `simulated` | tested (`tests/test_ingest.py`, `tests/test_ingest_auth.py`) |

Every reading is stored with its source: `live` (a device in a shed), `upload` (a recording someone
sent) or `simulated`. The dashboard shows the label. Inference latency and memory on a phone or an
ESP32 have **not** been measured; docs/RESULTS.md has the laptop numbers and says so.

**Every reading is signed.** `/api/ingest/register` and `/api/ingest/reading` refuse a post without a valid
HMAC (401, nothing stored). Make a key with `make device-key NAME=<device>` (Windows: `.\dev.ps1 device-key
<device>`), add the printed line to `DHADKAN_DEVICE_KEYS` in `.env`, and put the same hex key in the sketch
(`DEVICE_KEY_HEX`) or pass it to `tools/sim_device.py --key`. Details: `server/devicekeys.py`. The browser
recorder gets a session key from `/api/ingest/live/start`; with owner tokens configured only the owner can
start it.

