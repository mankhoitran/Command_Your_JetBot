# Decision-centric pipeline

Implemented on branch `feat/decision-centric-pipeline`, with baseline snapshot
`e0d2cc2`. Target interpreter: Python 3.6.9. Motion remains locked by default.

The runtime routes bounded Vietnamese/English commands through `vn_normalizer`
and `ActionSequencer`. Ambiguous commands use the OpenAI-compatible decision
endpoint configured under `typesafe`; general questions can use the optional LLM.
The existing `typesafe` health and tracing interface remains available.

Sequencer status is exposed at `/api/status` and includes active/queued steps,
index, total, state and failure reason. Stop, lock, estop and new commands invalidate
previous sequences. Late network replies are discarded after cancellation.
Scan workers are cancelled on preemption to avoid overwriting subsequent motion.

Decision overrides: `JETBOT_DECISION_URL`, `JETBOT_DECISION_MODEL`,
`JETBOT_DECISION_PROVIDER`, `TYPESAFE_ENABLED`. For legacy OpenRouter configure
provider `openrouter_decisions`, its API URL, model and API key together.
`llm.enabled_for_control` defaults false; `llm.enable_open_qa` defaults true.

Verification on JetBot:

- Original baseline: 67 tests pass.
- Each implementation stage compiled and passed its gate before proceeding.
- Final `sh scripts/run_tests.sh` passes (67 tests).
- Final unittest discovery passes (115 tests, including inherited safety cases).
- All `jetbot_core/*.py` compile on Python 3.6.9.
- ChunkFormer `/health`: OK, CPUExecutionProvider.
- Locked bench command `đi thẳng hai giây rồi rẽ trái`: total_steps=2,
  task FAILED with motion_locked; no motion dispatched.
- Voice stop clears the queue; Monitor HTTPS :8090 returns 200.
- Decision `192.168.20.150:8777/v1/models` times out from JetBot.
  Live decision-model integration remains unverified until network/service access
  is restored. HTTP schema fallback and timeout behavior pass against a mock server.
- Floor motion and microphone/audio capture were not tested; wheels stayed locked.

Start ASR with `bash scripts/run_chunkformer.sh` (the script requires Bash).
Start runtime with `JETBOT_ALLOW_MOTION=0 python3 run.py`.
Logs: `data/chunkformer-server.log`, `data/decision-pipeline-runtime.log`.
No model weights, runtime environment or evaluation datasets were added to Git.
