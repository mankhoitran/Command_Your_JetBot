# Development

## Hardware / OS

- Jetson Nano 4GB, L4T R32.5.0 / JetPack 4.5, Ubuntu 18.04
- System Python **3.6.9** (no pip on PATH)
- Available: numpy 1.13, OpenCV 4.1.1 + GStreamer, TensorRT 7.1, PyYAML, requests
- Not available: PyTorch, Flask, FastAPI, pydantic, pytest, jetson-inference, Adafruit_MotorHAT

Do not introduce 3.7-only syntax (`dataclasses`, `list[str]`, f-strings are OK in 3.6? **No** — this code avoids f-strings).

## Run

```
cd /home/jetbot/CYJ
python3 run.py --config /home/jetbot/CYJ/config.yaml
```

Console: `https://<nano-ip>:8080` (SSL on; self-signed — accept the warning)  
Monitor: `https://<nano-ip>:8090`  
Find the IP with `hostname -I`. Do **not** use `http://` — the port is HTTPS-only and HTTP is reset. `0.0.0.0` in the log is the bind address, not a URL.

E-STOP is the red button and `POST /api/estop`. It does not wait for the LLM.

## Configuration

`config.yaml` plus env:

| Env | Meaning |
|---|---|
| `JETBOT_WEB_PORT` | HTTP port |
| `JETBOT_LLM_URL` | OpenAI-compatible base, default `http://192.168.20.150:8008/v1` |
| `JETBOT_WHISPER_URL` | whisper.cpp HTTP, default `http://127.0.0.1:8003` (local `scripts/run_whisper.sh`) |
| `OPENROUTER_API_KEY` | OpenRouter key for Jev (`~typesafe/jev-latest`) |
| `TYPESAFE_API_KEY` | alias of OpenRouter key (legacy name) |
| `JETBOT_SIMULATE` | force simulate-if-missing |
| `JETBOT_ALLOW_MOTION` | `1` to unlock wheels on boot (default locked while charging) |

`config.yaml` `servo.enabled` is **false**. The CSI camera is bolted to the
chassis. Leave it false until a PCA9685 pan/tilt is on the bus, then set
`enabled: true` and confirm health shows `pca9685` (not simulated pan).

Runtime unlock without restart: console **UNLOCK WHEELS**, click the
MOTION pill, or `POST /api/motion` with `{"allow": true}`. Hold **MIC**
on the command bar to talk; audio is sent to `/api/whisper`.

Remote LLM stays on `.150` unless you change it on purpose. Whisper is local
(`127.0.0.1:8003`) via `scripts/setup_whisper.sh` + `scripts/run_whisper.sh`.
That process is CPU-only tiny-q5_1 and is **not** part of the 20 Hz safety loop.
If it is down, voice fails with `WhisperUnavailable`; pad / STOP still work.

## Tests

```
cd /home/jetbot/CYJ
python3 tests/test_core.py
```

stdlib `unittest`, hardware mocked. No physical motion.

## Debugging

- `GET /api/status` — world, health, agent, motors backend
- `GET /api/events` — typed timeline
- `GET /api/memory` — A-MEM-like notes
- `GET /video` — MJPEG (overlay if perception has run)
- Monitor `https://<nano-ip>:8090` — Dashboard / Pipeline / Agent Trace
- `GET :8090/api/pipeline` — three-view JSON (loops, nodes, traces)
- `GET :8090/api/stream` — SSE of the same payload
- `GET :8090/api/motor` — requested / accepted / applied / rejected
- Logs: stderr from `run.py` (`--log-level DEBUG`)

If the camera is synthetic, CSI failed to open (often because another process
holds nvargus). Stop Jupyter camera notebooks and retry.

If motors show `simulated`, I2C 0x60 was empty. Power the MotorHAT and restart.

## Resource notes

Keep perception at 160×120. Do not add a second heavyweight network while
the geometric depth + contour detector are running. TensorRT SSD is optional
via `perception.ssd_engine` when an engine file exists.

LLM `max_tokens` is 400. Gemma-IT thinking is off (`enable_thinking: false`) so the JSON plan is not truncated. Do not send images.
---
