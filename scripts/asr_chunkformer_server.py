#!/usr/bin/env python3
"""ChunkFormer epoch24 INT8 CPU server. Uses CYJ's /inference contract."""
import argparse
import cgi
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import numpy as np
import onnxruntime as ort
import kaldi_native_fbank as knf

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'models/chunkformer_epoch24_int8.onnx'
VOCAB = ROOT / 'models/chunkformer_epoch24/vocab.txt'

class ASR:
    def __init__(self, threads=2):
        self.lock = threading.Lock()
        self.vocab = {}
        for line in VOCAB.read_text().splitlines():
            token, idx = line.rsplit(' ', 1)
            self.vocab[int(idx)] = token
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(MODEL), sess_options=opts,
                                            providers=['CPUExecutionProvider'])
        size = self.session.get_outputs()[0].shape[-1]
        if set(self.vocab) != set(range(size)):
            raise ValueError('Vocabulary does not match model output size')
        print('Loaded %s; %s tokens; CPU threads=%s' % (MODEL.name, size, threads), flush=True)

    def transcribe(self, audio):
        started = time.monotonic()
        p = subprocess.run(['ffmpeg', '-v', 'error', '-i', 'pipe:0', '-t', '30.1',
                            '-ar', '16000', '-ac', '1', '-f', 's16le', 'pipe:1'],
                           input=audio, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=25)
        if p.returncode:
            raise ValueError('Invalid audio: ' + p.stderr.decode(errors='replace')[:200])
        samples = np.frombuffer(p.stdout, dtype='<i2').astype(np.float32)
        duration = len(samples) / 16000
        if duration < .1 or duration > 30:
            raise ValueError('Audio duration must be between 0.1 and 30 seconds')
        options = knf.FbankOptions()
        options.frame_opts.samp_freq = 16000
        options.frame_opts.dither = 0
        options.mel_opts.num_bins = 80
        options.mel_opts.is_librosa = False
        options.mel_opts.use_slaney_mel_scale = False
        options.energy_floor = 0
        fbank = knf.OnlineFbank(options)
        fbank.accept_waveform(16000, samples.tolist())
        fbank.input_finished()
        feats = np.stack([fbank.get_frame(i) for i in range(fbank.num_frames_ready)])
        with self.lock:
            t = time.monotonic()
            probs, lengths = self.session.run(None, {'x': feats[None].astype(np.float32),
                          'x_lens': np.array([len(feats)], dtype=np.int64)})
            inference_s = time.monotonic() - t
        ids = probs[0, :int(lengths[0])].argmax(axis=-1).tolist()
        tokens = []
        prev = None
        for idx in ids:
            if idx != prev and idx not in (0, 6991):
                tokens.append(idx)
            prev = idx
        pieces = [self.vocab[i] for i in tokens]
        text = ''.join(pieces).replace('▁', ' ').strip()
        return {'text': text, 'model': MODEL.name, 'duration_s': round(duration, 3),
                'inference_s': round(inference_s, 3),
                'elapsed_s': round(time.monotonic()-started, 3),
                'rtf': round(inference_s/duration, 3)}

class Handler(BaseHTTPRequestHandler):
    def respond(self, status, body):
        data = (json.dumps(body, ensure_ascii=False) + '\n').encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path not in ('/', '/health'):
            return self.respond(404, {'error': 'not found'})
        self.respond(200, {'status': 'ok', 'model': MODEL.name, 'provider': 'CPUExecutionProvider'})

    def do_POST(self):
        if self.path != '/inference':
            return self.respond(404, {'error': 'not found'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 10*1024*1024:
                return self.respond(413, {'error': 'Upload must be 1 byte to 10 MiB'})
            if not self.headers.get('Content-Type', '').startswith('multipart/form-data'):
                return self.respond(400, {'error': 'expected multipart/form-data'})
            self.connection.settimeout(30)
            raw = self.rfile.read(length)
            form = cgi.FieldStorage(fp=io.BytesIO(raw), headers=self.headers,
                       environ={'REQUEST_METHOD': 'POST', 'CONTENT_TYPE': self.headers['Content-Type'],
                                'CONTENT_LENGTH': str(length)})
            if 'file' not in form or not getattr(form['file'], 'file', None):
                return self.respond(400, {'error': 'missing file'})
            result = self.server.asr.transcribe(form['file'].file.read())
            print(json.dumps(result, ensure_ascii=False), flush=True)
            self.respond(200, result)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            self.respond(400, {'error': str(exc)})
        except Exception as exc:
            self.respond(500, {'error': str(exc)})

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=8003)
    parser.add_argument('--threads', type=int, default=2)
    parser.add_argument('--audio', help='Transcribe one file and exit')
    args = parser.parse_args()
    asr = ASR(args.threads)
    if args.audio:
        print(json.dumps(asr.transcribe(Path(args.audio).read_bytes()), ensure_ascii=False), flush=True)
    else:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
        server.asr = asr
        print('Ready on http://%s:%s' % (args.host, args.port), flush=True)
        server.serve_forever()
