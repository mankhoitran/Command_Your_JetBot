#!/bin/sh
# Host whisper.cpp HTTP API on this Nano. Drop-in for the old .150:8003 service.
# Same contract: GET /  and  POST /inference  (multipart file + json).
#
# This is a SLOW / event-driven process. It is NOT the safety loop.
# If it hangs, the robot still stops via the 20 Hz watchdog.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${WHISPER_SRC:-$ROOT/.references/whisper.cpp}"
BIN="${WHISPER_BIN:-$SRC/server}"
MODEL_NAME="${WHISPER_MODEL:-ggml-tiny-q5_1.bin}"
MODEL="${WHISPER_MODEL_PATH:-$SRC/models/$MODEL_NAME}"
HOST="${WHISPER_HOST:-127.0.0.1}"
PORT="${WHISPER_PORT:-8003}"
THREADS="${WHISPER_THREADS:-2}"
LANG="${WHISPER_LANG:-auto}"
LOG="${WHISPER_LOG:-$ROOT/data/whisper-server.log}"
PIDFILE="${WHISPER_PIDFILE:-$ROOT/data/whisper-server.pid}"

if [ ! -x "$BIN" ] || [ ! -f "$MODEL" ]; then
    echo "whisper.cpp not built yet. Run: $ROOT/scripts/setup_whisper.sh" >&2
    exit 1
fi

if [ -f "$PIDFILE" ]; then
    old="$(cat "$PIDFILE" 2>/dev/null || true)"
    if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
        echo "whisper.cpp already running pid=$old (http://$HOST:$PORT)"
        exit 0
    fi
    rm -f "$PIDFILE"
fi

# ffmpeg is on PATH on this Nano; --convert accepts webm/ogg from browsers
# that skip the console's WAV encoder.
mkdir -p "$(dirname "$LOG")"
echo "starting whisper.cpp tiny-q5_1 on http://$HOST:$PORT (threads=$THREADS lang=$LANG)"
# Bind loopback by default so the ASR port is not a LAN attack surface.
# Use WHISPER_HOST=0.0.0.0 only if another machine must hit this Nano.
nohup "$BIN" \
    -m "$MODEL" \
    --host "$HOST" \
    --port "$PORT" \
    -t "$THREADS" \
    -l "$LANG" \
    -ng \
    --convert \
    >"$LOG" 2>&1 &
echo $! > "$PIDFILE"
# Model load on Nano allocates ~250 MB of CPU buffers; wait for bind.
i=0
while [ "$i" -lt 40 ]; do
    if ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
        echo "whisper.cpp failed to start; see $LOG" >&2
        tail -n 40 "$LOG" >&2 || true
        exit 1
    fi
    if command -v ss >/dev/null 2>&1; then
        if ss -lnt 2>/dev/null | grep -q ":$PORT"; then
            break
        fi
    else
        if curl -sS --max-time 1 "http://$HOST:$PORT/" >/dev/null 2>&1; then
            break
        fi
    fi
    i=$((i + 1))
    sleep 1
done
if ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "whisper.cpp failed to start; see $LOG" >&2
    tail -n 40 "$LOG" >&2 || true
    exit 1
fi
echo "pid=$(cat "$PIDFILE")  log=$LOG"
echo "health: curl -sS http://$HOST:$PORT/"
