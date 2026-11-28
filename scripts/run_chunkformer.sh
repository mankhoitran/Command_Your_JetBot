#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="$PWD/.runtime/chunkformer/python/bin/python3"
if [ -f data/chunkformer-server.pid ]; then
    old_pid=$(cat data/chunkformer-server.pid)
    if [[ "$old_pid" =~ ^[0-9]+$ ]] && [ -r "/proc/$old_pid/cmdline" ] && tr '\0' ' ' < "/proc/$old_pid/cmdline" | grep -q 'scripts/asr_chunkformer_server.py'; then
        echo "ChunkFormer already running, PID=$old_pid"
        exit 0
    fi
fi
mkdir -p data
nohup env OPENBLAS_NUM_THREADS=1 "$python_bin" -u scripts/asr_chunkformer_server.py "$@" > data/chunkformer-server.log 2>&1 < /dev/null &
echo $! > data/chunkformer-server.pid
echo "ChunkFormer started, PID=$!; log: data/chunkformer-server.log"
