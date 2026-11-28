#!/usr/bin/env python3
"""Persistent in-memory HTTP ASR Server for sherpa-onnx Zipformer Vietnamese.

Provides the exact drop-in contract for JetBot CYJ:
  GET  /
  POST /inference (multipart file -> {"text": "..."})
"""

import cgi
import json
import os
import subprocess
import sys
import tempfile
from http.server import HTTPServer, BaseHTTPRequestHandler

BASE_DIR = "/home/jetbot/CYJ"
SHERPA_BIN = os.path.join(BASE_DIR, ".references/sherpa_test/sherpa-onnx-v1.10.45-linux-aarch64-shared-cpu/bin/sherpa-onnx-offline")
MODEL_DIR = os.path.join(BASE_DIR, "models/zipformer_vi")
TOKENS = os.path.join(MODEL_DIR, "tokens.txt")
ENCODER = os.path.join(MODEL_DIR, "encoder.int8.onnx")
DECODER = os.path.join(MODEL_DIR, "decoder.onnx")
JOINER = os.path.join(MODEL_DIR, "joiner.int8.onnx")

def transcribe(audio_path):
    cmd = [
        SHERPA_BIN,
        "--tokens=" + TOKENS,
        "--encoder=" + ENCODER,
        "--decoder=" + DECODER,
        "--joiner=" + JOINER,
        "--num-threads=2",
        "--decoding-method=greedy_search",
        audio_path,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out_text = res.stdout.decode("utf-8", errors="ignore")
    text = ""
    for line in out_text.splitlines():
        line = line.strip()
        if line.startswith("{") and '"text"' in line:
            try:
                data = json.loads(line)
                text = data.get("text", "").strip()
                break
            except Exception:
                pass
    return text

class ASRHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status": "ok", "model": "zipformer-vi-30M-int8"}\n')

    def do_POST(self):
        if self.path != "/inference":
            self.send_response(404)
            self.end_headers()
            return

        ctype, pdict = cgi.parse_header(self.headers.get("content-type"))
        if ctype != "multipart/form-data":
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": "expected multipart/form-data"}\n')
            return

        pdict["boundary"] = bytes(pdict["boundary"], "utf-8")
        fields = cgi.parse_multipart(self.rfile, pdict)
        file_data = fields.get("file")
        if not file_data:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": "no file uploaded"}\n')
            return

        audio_bytes = file_data[0]
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name

        try:
            text = transcribe(tmp_path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp = json.dumps({"text": text})
            self.wfile.write(resp.encode("utf-8") + b"\n")
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            err_resp = json.dumps({"error": str(e)})
            self.wfile.write(err_resp.encode("utf-8") + b"\n")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def log_message(self, format, *args):
        return

def main(port=8003):
    test_wav = os.path.join(MODEL_DIR, "test_wavs/0.wav")
    print(f"Testing initial model run on {test_wav}...")
    sample_res = transcribe(test_wav)
    print(f"Sample transcription: '{sample_res}'")
    server = HTTPServer(("127.0.0.1", port), ASRHandler)
    print(f"Zipformer Vietnamese ASR ready on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()

if __name__ == "__main__":
    main()
