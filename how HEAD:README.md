[1mdiff --git a/README.md b/README.md[m
[1mindex 8a158a1..5059f96 100644[m
[1m--- a/README.md[m
[1m+++ b/README.md[m
[36m@@ -1,18 +1,232 @@[m
[31m-# JetBot Cognitive Runtime[m
[32m+[m[32m# JetBot Cognitive Runtime (CYJ)[m
 [m
[31m-Event-driven control stack for this Jetson Nano 4GB. The LLM plans; it does not PWM the motors.[m
[32m+[m[32mEvent-driven control stack cho **Jetson Nano 4GB**. Nguyên tắc cốt lõi:[m
 [m
[31m-See:[m
[32m+[m[32m> **LLM lập kế hoạch, không điều khiển PWM trực tiếp.**[m
 [m
[31m-- `docs/gap_analysis.md` — audit of the stock kit vs this architecture[m
[31m-- `docs/architecture.md` — loops, safety boundary, world vs memory[m
[31m-- `docs/development.md` — how to run, test, and configure[m
[31m-- `jetbot_construct.md` — original design prompt[m
[32m+[m[32mMọi lệnh vận động đều phải qua `Navigation → Safety → Hardware`. E-STOP hoạt động ngay cả khi mất LLM / mất mạng / crash Agent.[m
 [m
[31m-```[m
[32m+[m[32m```bash[m
[32m+[m[32mcd /home/jetbot/CYJ[m
 python3 run.py[m
[32m+[m[32m# Console:  https://<nano-ip>:8080   (HTTPS self-signed, accept warning)[m
[32m+[m[32m# Monitor:  https://<nano-ip>:8090   (Dashboard / Pipeline / Agent Trace)[m
[32m+[m[32m# Tìm IP: hostname -I  — luôn dùng https://, http:// sẽ bị reset[m
[32m+[m[32m```[m
[32m+[m
[32m+[m[32m---[m
[32m+[m
[32m+[m[32m## 1. Kiến trúc tổng quan[m
[32m+[m
[32m+[m[32m```[m
[32m+[m[32m              HUMAN / INPUT[m
[32m+[m[32m        ┌─────────┼──────────┐[m
[32m+[m[32m      Voice      Web      Button/Pad/API[m
[32m+[m[32m        │         │            │[m
[32m+[m[32m     Whisper   /api/command  /api/manual[m
[32m+[m[32m        │         │            │[m
[32m+[m[32m        └────┬────┴────────────┘[m
[32m+[m[32m             ▼[m
[32m+[m[32m      ┌─────────────┐[m
[32m+[m[32m      │    AGENT    │◄── World summary + Spatial + Memory[m
[32m+[m[32m      │ TaskManager │    (không bao giờ đọc frame thô)[m
[32m+[m[32m      │ Keyword→    │[m
[32m+[m[32m      │ TypeSafe→LLM│[m
[32m+[m[32m      └──────┬──────┘[m
[32m+[m[32m             │ tools (tối đa 3 / plan)[m
[32m+[m[32m             ▼[m
[32m+[m[32m      ┌─────────────┐     ┌──────────────┐[m
[32m+[m[32m      │ NAVIGATION  │────►│    SAFETY    │────► Motors / Servo[m
[32m+[m[32m      │ LocalPlanner│ cmd │  Controller  │ 20Hz   (I2C 0x60 / sim)[m
[32m+[m[32m      └──────▲──────┘     └──────▲───────┘[m
[32m+[m[32m             │                  │[m
[32m+[m[32m      ┌──────┴──────┐    ┌──────┴────────┐[m
[32m+[m[32m      │ WORLD STATE │◄───│  PERCEPTION   │[m
[32m+[m[32m      │ operational │    │ RGB→Depth     │[m
[32m+[m[32m      │ truth (fast)│    │ RGB→Detect→   │[m
[32m+[m[32m      └──────┬──────┘    │ Track         │[m
[32m+[m[32m             │           └──────▲────────┘[m
[32m+[m[32m             │                  │ latest-frame[m
[32m+[m[32m      ┌──────┴──────┐    ┌──────┴────────┐[m
[32m+[m[32m      │ SPATIAL +   │    │    CAMERA     │[m
[32m+[m[32m      │ A-MEM memory│    │ nvargus/V4L2/ │[m
[32m+[m[32m      │ (semantic)  │    │ synthetic 15fps│[m
[32m+[m[32m      └─────────────┘    └───────────────┘[m
[32m+[m[32m```[m
[32m+[m
[32m+[m[32mThứ tự ưu tiên dữ liệu (realtime luôn thắng memory cũ):[m
[32m+[m
[32m+[m[32m```[m
[32m+[m[32mSENSOR OBSERVATION > WORLD STATE > SPATIAL MAP > SEMANTIC MEMORY[m
[32m+[m[32m```[m
[32m+[m
[32m+[m[32m## 2. Flow pipeline (3 vòng thời gian)[m
[32m+[m
[32m+[m[32m| Loop | Tần số | Việc làm | Không được làm |[m
[32m+[m[32m|---|---|---|---|[m
[32m+[m[32m| **FAST — Safety** | **20 Hz** (`loops.safety_hz`, `watchdog_hz: 20`) | Validate `MotionCommand` → clamp / stale-check / obstacle-check → `motors.set_speeds()` | Gọi LLM, network, memory, UI |[m
[32m+[m[32m| **MEDIUM — Perception + Nav** | **Nav 10 Hz**, Depth ~14 Hz (`0.07s`), Detect 5 Hz (`0.20s`), Camera capture 15 fps | Frame mới nhất → depth + detect/track → `WorldState` → `LocalPlanner` ra lệnh vi phân ngắn | Gọi LLM mỗi frame |[m
[32m+[m[32m| **SLOW — Cognition** | **Agent 4 Hz** + event-driven, LLM throttle **6 s** (`min_reason_interval_s`) | `submit(text)` → keyword → TypeSafe → LLM → `ToolRouter.dispatch` → Planner/Safety | PWM trực tiếp, tính geometry tay |[m
[32m+[m
[32m+[m[32m### 2.1. Đường đi chi tiết một lệnh[m
[32m+[m
[32m+[m[32m```[m
[32m+[m[32m1. INPUT[m
[32m+[m[32m   Web POST /api/command {text} ──► agent.submit(source=web)[m
[32m+[m[32m   Mic browser ──► POST /api/whisper ──► whisper.cpp ──► agent.submit(source=whisper)[m
[32m+[m[32m   Pad/Manual POST /api/manual ──► runtime.handle_manual (đi thẳng Safety/Planner, không tạo task)[m
[32m+[m
[32m+[m[32m2. PERCEPTION (chạy liên tục, không chờ lệnh)[m
[32m+[m[32m   Camera thread ──► LatestFrameBuffer (1 slot, drop frame cũ)[m
[32m+[m[32m      ├─► MJPEG ra UI (copy, jpeg q60, 12fps)[m
[32m+[m[32m      └─► Worker: resize 160×120[m
[32m+[m[32m            ├─ depth mỗi 0.07s ──► world.update_obstacles(bins, front_m, blocked)[m
[32m+[m[32m            └─ detect mỗi 0.20s ──► IoUTracker ──► world.upsert_object + events[m
[32m+[m[32m                OBJECT_DETECTED / OBSTACLE_DETECTED / WORLD_CHANGED ...[m
[32m+[m
[32m+[m[32m3. AGENT (agent.py:_handle)[m
[32m+[m[32m   bind corr_id → TaskManager.start/transition(PLANNING)[m
[32m+[m[32m      ├─ _needs_llm? / source==nav → bỏ qua local[m
[32m+[m[32m      ├─ keyword match (conf 0.9) → dispatch ngay[m
[32m+[m[32m      ├─ TypeSafe (conf ≥0.72, needs_confirm <0.7) → dispatch ngay[m
[32m+[m[32m      └─ LLM plan(world_summary + spatial + memory) → _ensure_usable_plan[m
[32m+[m[32m            → tools.dispatch từng tool (≤3) → Task EXECUTING/COMPLETED/OBSERVING/FAILED[m
[32m+[m
[32m+[m[32m4. NAVIGATION (navigation.py, 10 Hz)[m
[32m+[m[32m   set_mode(idle|forward|left|right|backup|scan|explore|follow|recovery)[m
[32m+[m[32m      → _compute(): corridor follow / bám bbox.cx / quay recovery tại chỗ[m
[32m+[m[32m      → MotionCommand(left, right, source, duration, corr_id) ──► Safety.request()[m
[32m+[m
[32m+[m[32m5. SAFETY (safety.py — hard boundary)[m
[32m+[m[32m   request() → validate() → latch → loop 20Hz apply[m
[32m+[m[32m   Reject nếu: estop | motion_locked | stale (>0.90s) | obstacle | timeout (1.20s)[m
[32m+[m[32m   Clamp: max_speed 0.25, max_turn 0.35, deadband 0.05, slow-scale khi front < 0.36m[m
[32m+[m[32m      → motors.set_speeds() (jetbot lib → MotorHAT 0x60 → simulated)[m
[32m+[m[32m      → world.update_robot + MotorLedger(requested/accepted/applied/rejected)[m
[32m+[m
[32m+[m[32m6. MEMORY (chỉ sự kiện đáng nhớ)[m
[32m+[m[32m   new object / scan_complete / nav failure / user note[m
[32m+[m[32m      → SemanticMemory.add_note → amem.json (link/evolve, dedup 120s)[m
[32m+[m[32m      → Agent lần sau retrieve lexical (overlap + recency + confidence)[m
[32m+[m[32m   Frame thô KHÔNG BAO GIỜ vào 