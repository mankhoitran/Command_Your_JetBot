#!/bin/sh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIDFILE="${WHISPER_PIDFILE:-$ROOT/data/whisper-server.pid}"
if [ ! -f "$PIDFILE" ]; then
    echo "whisper.cpp not running (no pidfile)"
    exit 0
fi
pid="$(cat "$PIDFILE" 2>/dev/null || true)"
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    i=0
    while [ "$i" -lt 10 ] && kill -0 "$pid" 2>/dev/null; do
        sleep 0.2
        i=$((i + 1))
    done
    if kill -0 "$pid" 2>/dev/null; then
        kill -9 "$pid" 2>/dev/null || true
    fi
    echo "stopped whisper.cpp pid=$pid"
else
    echo "stale pidfile (process gone)"
fi
rm -f "$PIDFILE"
