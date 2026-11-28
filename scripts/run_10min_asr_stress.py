#!/usr/bin/env python3
"""Run a 10-minute continuous ASR stress test on Jetson Nano and monitor hardware resources."""

import os
import subprocess
import time

SHERPA_BIN = "/home/jetbot/CYJ/.references/sherpa_test/sherpa-onnx-v1.10.45-linux-aarch64-shared-cpu/bin/sherpa-onnx-offline"
MODEL_DIR = "/home/jetbot/CYJ/models/zipformer_vi"
TOKENS = os.path.join(MODEL_DIR, "tokens.txt")
ENCODER = os.path.join(MODEL_DIR, "encoder.int8.onnx")
DECODER = os.path.join(MODEL_DIR, "decoder.onnx")
JOINER = os.path.join(MODEL_DIR, "joiner.int8.onnx")
TEST_WAV = os.path.join(MODEL_DIR, "test_wavs/0.wav")
REPORT_FILE = "/home/jetbot/CYJ/data/zipformer_10min_stress_report.txt"

DURATION_SECONDS = 600  # 10 minutes

cmd = [
    SHERPA_BIN,
    "--tokens=" + TOKENS,
    "--encoder=" + ENCODER,
    "--decoder=" + DECODER,
    "--joiner=" + JOINER,
    "--num-threads=2",
    "--decoding-method=greedy_search",
    TEST_WAV,
]

print(f"Starting 10-minute continuous inference stress test ({DURATION_SECONDS}s)...", flush=True)

# Start tegrastats in background
stats_log = "/home/jetbot/CYJ/data/tegrastats_10min.log"
stats_proc = subprocess.Popen(["tegrastats", "--interval", "2000", "--logfile", stats_log])

t_start = time.time()
iterations = 0
latencies = []

try:
    while time.time() - t_start < DURATION_SECONDS:
        t0 = time.time()
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        latency = time.time() - t0
        latencies.append(latency)
        iterations += 1
        elapsed = int(time.time() - t_start)
        if iterations % 20 == 0:
            print(f"[{elapsed}s / {DURATION_SECONDS}s] Completed {iterations} inferences. Latency: {latency:.3f}s", flush=True)
        # Small sleep of 0.2s to simulate real-world audio interval
        time.sleep(0.2)
finally:
    stats_proc.terminate()
    try:
        stats_proc.wait(timeout=3)
    except Exception:
        stats_proc.kill()

total_time = time.time() - t_start
avg_latency = sum(latencies) / len(latencies) if latencies else 0
min_latency = min(latencies) if latencies else 0
max_latency = max(latencies) if latencies else 0

summary = f"""==========================================================
ASR ZIPFORMER VIETNAMESE (30M INT8) - 10-MINUTE STRESS TEST
==========================================================
Total Test Duration : {total_time:.1f} s ({total_time / 60:.1f} min)
Total Inferences    : {iterations}
Audio Clip Duration : 3.74 s (test_wavs/0.wav)
Inference Latency:
  - Mean : {avg_latency:.3f} s (RTF ~ {avg_latency/3.74:.3f}x real-time)
  - Min  : {min_latency:.3f} s
  - Max  : {max_latency:.3f} s
Tegrastats Log File : {stats_log}
==========================================================
"""

print(summary, flush=True)
with open(REPORT_FILE, "w") as f:
    f.write(summary)
