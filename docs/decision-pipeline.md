# Decision-centric pipeline: implementation and acceptance

Branch: `feat/decision-centric-pipeline`. Original working-tree snapshot:
`e0d2cc2`. Target: JetBot Python 3.6.9. Wheels remain locked.

## Implementation gates

- Stage 0: baseline 67 tests passed; existing changes preserved in snapshot.
- Stage 1: Vietnamese/English bounded grammar, NFC, numeric normalization,
  negation and compound clauses implemented. Overlapping phrases such as
  `đi lùi` and `scan the room` have regression coverage.
- Stage 2: correlated planner completion events and public object resolution.
- Stage 3: threaded sequencer with completion gates, deadlines, preemption,
  late target binding, search/obstacle macros and bounded re-decision.
  Callbacks use a separate short event lock and remain responsive while a tool
  is busy. Scan completion IDs reject old scans. Scan workers cancel on stop.
- Stage 4: OpenAI-compatible structured decisions, schema fallback, strict
  validation, local health, legacy provider compatibility, telemetry and tracing.
  Live model exposed through SSH tunnel at `http://127.0.0.1:8777/v1`.
  Thinking is disabled. Explicit self-corrections route only the final clause
  through the model; contradictory responses and prohibited actions are rejected.
- Stage 5A: runtime wiring, manual stop/lock cancellation, task lifecycle,
  settings compatibility, Monitor sequencer payload and decision latency.
  Core suite: 67 passed. Full discovery: 117 passed (about 5 seconds).
  Test fixtures share setup without inheriting/repeating the same test cases.
- Stage 5B: locked bench tested through HTTPS APIs. Both offline compound and
  model-based corrected commands fail safely with `motion_locked`. Negations
  complete without movement. Stop completes its task and clears remaining steps.
  Existing recorded WAV traversed Web ASR -> ChunkFormer -> Agent successfully.
  Monitor responds with HTTP 200 and exposes sequencer state.

## Live semantic evaluation

Eight cases passed: prohibition, self-correction, three actions with explicit
2-second duration, scan then go_to chair, bottle search, obstacle macro, status,
and general-question routing. No model-generated plan in this evaluation was
sent to motors; runtime bench remained locked.

The stronger prompt was necessary: the first real-model evaluation returned an
incorrect self-correction and omitted object targets despite valid JSON.
Regression tests now reject schema-valid negated or contradictory motion.

Measured model latency: 0.69–1.30 seconds on the latest eight-case run.
**The spec's <400ms Decision Model acceptance criterion is not met.**
Normalizer warm-call p95: stop 0.285ms, three clauses 0.638ms, negation 0.335ms
(300 samples each, on JetBot). These timings measure analysis, not total HTTP
round-trip time or worst-case scheduler latency.

## Reproduce

```bash
python3 -m py_compile jetbot_core/*.py scripts/smoke_decision_pipeline.py
sh scripts/run_tests.sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 scripts/smoke_decision_pipeline.py --bench
python3 scripts/smoke_decision_pipeline.py --bench --audio /path/to/existing.wav
```

The smoke script never unlocks motion and refuses bench testing if wheels are
unlocked. Reports are written to `data/decision-pipeline-smoke.json` (untracked).
Use `bash scripts/run_chunkformer.sh` because this script requires Bash.
Runtime: `JETBOT_ALLOW_MOTION=0 python3 run.py`.
Logs: `data/chunkformer-server.log`, `data/decision-pipeline-runtime.log`.
Overrides: `JETBOT_DECISION_URL`, `JETBOT_DECISION_MODEL`,
`JETBOT_DECISION_PROVIDER`, `TYPESAFE_ENABLED`.
For legacy OpenRouter, configure provider, URL, model and API key together.

## Outstanding operator acceptance

- Browser microphone capture and a live spoken command have not been tested;
  the audio bench used an existing WAV. Its ASR text differed from the reference
  (`thôi dừng lại cho việc sạc đi`), so this proves transport rather than perfect ASR.
- Floor trial: actual three-step motion, voice barge-in, obstacle braking and
  physical recovery. No wheels were unlocked for automated tests or this audit.
- Decision server performance must improve to meet the <400ms target.
  General-question routing is verified; the optional Gemma response service
  remains a separate dependency.

Existing unrelated edits and all ASR model/evaluation data remain intact.
