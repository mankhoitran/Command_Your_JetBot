from __future__ import print_function

import logging
import threading
import time
import uuid
from .events import EventType
from .task import COMPLETED, FAILED

log = logging.getLogger('jetbot.sequencer')
TIMED = ('forward', 'backward', 'left', 'right', 'explore')

def validate_steps(steps, max_steps=6):
    import math
    if not isinstance(steps, list) or len(steps) > max_steps:
        raise ValueError('invalid step count')
    clean = []
    for row in steps:
        if not isinstance(row, dict) or row.get('act') not in TIMED + ('stop','scan','inspect','go_to','follow','forward_until_obstacle','search_object','status','none'):
            raise ValueError('invalid action')
        act = row['act']
        step = {'act':act}
        if act in TIMED + ('forward_until_obstacle',):
            d = float(row.get('duration',4. if act=='forward_until_obstacle' else (1. if act=='forward' else .6)))
            if not math.isfinite(d): raise ValueError('non-finite duration')
            step['duration'] = max(.2,min(4.,d))
        if act in ('inspect','go_to','follow','search_object'):
            target = row.get('target')
            if not isinstance(target,str) or not target.strip(): raise ValueError('missing target')
            step['target'] = target.strip()[:80]
        if act == 'forward_until_obstacle':
            stop = float(row.get('stop_m',.35))
            if not math.isfinite(stop): raise ValueError('non-finite stop distance')
            step['stop_m'] = max(.25,min(.8,stop))
        clean.append(step)
    return clean

class ActionSequencer(object):
    def __init__(self, cfg, world, bus, tools, planner, tasks, safety, decision_client=None, tracer=None):
        self.cfg, self.world, self.bus = cfg, world, bus
        self.tools, self.planner, self.tasks, self.safety = tools, planner, tasks, safety
        self.decision_client, self.tracer = decision_client, tracer
        self._lock = threading.RLock()
        self._event_lock = threading.Lock()
        self._estop_seen = threading.Event()
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread = None
        self._queue, self._active, self._events = [], None, []
        self._generation, self._index, self._total, self._redecides = 0, 0, 0, 0
        self.reason, self.say, self.goal_text, self.corr_id = None, '', '', None
        for kind in (EventType.STEP_COMPLETED, EventType.SCAN_COMPLETED,
                     EventType.EMERGENCY_STOP, EventType.NAVIGATION_RECOVERY_FAILED):
            bus.subscribe(kind, self._on_event)

    def _on_event(self, event):
        # Never dispatch tools or perform I/O on the emitting navigation/safety thread.
        if event.type == EventType.EMERGENCY_STOP:
            self._estop_seen.set()
            if hasattr(self.tools, '_scan_cancel'):
                self.tools._scan_cancel.set()
        with self._event_lock:
            self._events.append(event)
            self._events = self._events[-32:]
        self._wake.set()

    def start(self):
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name='sequencer')
            self._thread.daemon = True
            self._thread.start()

    def stop(self):
        self._stop.set()
        self.cancel('shutdown')
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=6)
            self._thread = None

    def cancel(self, reason='preempted', halt_planner=True):
        with self._lock:
            was_running = bool(self._active or self._queue)
            self._generation += 1
            self._queue, self._active = [], None
            with self._event_lock:
                self._events = []
            self.reason = reason
            if halt_planner:
                if hasattr(self.tools, "cancel_scan"):
                    self.tools.cancel_scan()
                self.planner.halt()
        if was_running:
            self.tasks.cancel(reason)
            self.bus.emit(EventType.SEQUENCE_PREEMPTED, 'sequencer', {'reason': reason})
        self._wake.set()

    def enqueue(self, steps, say='', goal_text='', corr_id=None):
        steps = validate_steps(steps, int(self.cfg.get('sequencer', {}).get('max_steps', 6)))
        self.cancel('preempted')
        with self._lock:
            if self.safety.estop:
                self.reason = 'estop'
                return
            self._estop_seen.clear()
            self.goal_text, self.say, self.corr_id = goal_text, say, corr_id
            self.reason = None
            self._queue = steps
            self._index, self._total, self._redecides = 0, len(steps), 0
            self.tasks.start(goal_text or 'sequence', goal=goal_text)
            if not steps:
                self.tasks.transition(COMPLETED, action='sequence', progress=1.)
        self._wake.set()

    def is_running(self):
        if self._estop_seen.is_set():
            return False
        with self._lock:
            return bool(self._active or self._queue)

    def snapshot(self):
        with self._lock:
            if self._estop_seen.is_set():
                return dict(active_step=None, queued_steps=[], step_index=self._index, total_steps=self._total, reason='estop', say='Emergency stop is active.', state='IDLE')
            return dict(active_step=dict(self._active['step']) if self._active else None,
                        queued_steps=[dict(s) for s in self._queue], step_index=self._index,
                        total_steps=self._total, reason=self.reason, say=self.say,
                        state='REDECIDING' if self._active and self._active.get('redeciding') else ('RUNNING' if self._active or self._queue else 'IDLE'))

    def _finish(self, error=None):
        if error and hasattr(self.tools,"cancel_scan"):
            self.tools.cancel_scan()
        self.planner.halt()
        self._active = None
        if error:
            self._queue = []
            self.reason = error
            self.say = 'Motion is currently locked.' if error == 'motion_locked' else error
            self.tools.last_say = self.say
            if self.tasks.state not in ('CANCELLED', 'COMPLETED', 'FAILED', 'IDLE'):
                self.tasks.transition(FAILED, failure=error)
        elif not self._queue:
            self.tasks.transition(COMPLETED, action='sequence', progress=1.)

    def _loop(self):
        period = 1. / max(1., float(self.cfg.get('sequencer', {}).get('tick_hz', 10)))
        while not self._stop.is_set():
            self._wake.wait(period)
            self._wake.clear()
            try:
                self._tick()
            except Exception:
                log.exception('sequence failed')
                with self._lock:
                    self._finish('sequence_error')

    def _tick(self):
        retry = None
        with self._lock:
            with self._event_lock:
                events, self._events = self._events, []
            if not (self._active or self._queue):
                return
            if self.safety.estop or self._estop_seen.is_set():
                self._finish('estop')
                return
            if self._active is None:
                step = self._queue.pop(0)
                act = step['act']
                self._index += 1
                sid = uuid.uuid4().hex
                now = time.monotonic()
                d = step.get('duration', 4. if act == 'forward_until_obstacle' else (1. if act == 'forward' else .6))
                timeout = d + float(self.cfg.get('sequencer', {}).get('step_grace_timeout_s', 1.5))
                timeout = {'scan': float(self.cfg.get('sequencer', {}).get('scan_timeout_s', 6)), 'inspect':1., 'go_to':5., 'follow':5., 'search_object':5.5, 'stop':.2}.get(act, timeout)
                if act == 'forward_until_obstacle':
                    timeout = d + 1.
                self._active = dict(step=step, sid=sid, start=now, deadline=now+timeout, next_sweep=now, sweeps=0)
                if act not in ('stop', 'status', 'none') and not self.safety.allow_motion:
                    self._finish('motion_locked')
                    return
                args = dict(step, step_id=sid)
                if act == 'inspect':
                    resolved = self.tools.resolve_object(step['target'])
                    if resolved is None:
                        self._finish('unknown_target'); return
                    args['target'] = resolved
                if act in TIMED:
                    name = 'motion.' + act
                else:
                    name = {'scan':'camera.scan_environment', 'inspect':'camera.inspect', 'go_to':'nav.go_to', 'follow':'nav.follow', 'stop':'motion.stop', 'forward_until_obstacle':'motion.forward'}.get(act)
                if act == 'forward_until_obstacle':
                    front = (self.world.obstacles_view().get('obstacles') or {}).get('front_m')
                    if front is not None and front <= step.get('stop_m', .35):
                        self.tasks.ensure_executing(action=act)
                        self._finish(); return
                    args['duration'] = step.get('duration',4.)
                if name:
                    from .telemetry import bind_corr_id, clear_corr_id
                    bind_corr_id(self.corr_id)
                    try:
                        result = self.tools.dispatch(name, args)
                    finally:
                        clear_corr_id()
                    if not result.get('ok'):
                        self._finish(result.get('error','tool_failed'))
                        return
                self.tasks.ensure_executing(action=act)
                self.bus.emit(EventType.STEP_STARTED, 'sequencer', dict(step, step_id=sid), corr_id=self.corr_id)
                return
            a = self._active
            step, now = a['step'], time.monotonic()
            act, elapsed = step['act'], now-a['start']
            obs = self.world.obstacles_view().get('obstacles') or {}
            front = obs.get('front_m')
            failed = any(e.type == EventType.NAVIGATION_RECOVERY_FAILED for e in events)
            if failed and act in ('forward','explore'):
                self.planner.halt()
                limit = int(self.cfg.get('sequencer',{}).get('max_redecide_per_task',2))
                if not self.cfg.get('typesafe',{}).get('redecide_on_block',True) or self._redecides >= limit or not getattr(self.decision_client,'enabled',False):
                    self._finish('obstacle_blocked')
                    return
                self._redecides += 1
                a['redeciding'] = True
                retry = (self._generation, list(self._queue))
            else:
                done = any(e.type == EventType.STEP_COMPLETED and e.payload.get('step_id') == a['sid'] for e in events)
                if act in TIMED:
                    done = done or (elapsed >= step.get('duration',1. if act=='forward' else .6) and self.planner.mode == 'idle')
                elif act == 'scan':
                    done = any(e.type == EventType.SCAN_COMPLETED and e.payload.get('step_id', a['sid']) == a['sid'] for e in events) or (elapsed >= .3 and not self.tools._scanning)
                elif act == 'inspect': done = elapsed >= .45
                elif act in ('go_to','follow'):
                    target = self.world.objects_view().get(self.planner.target) or {}
                    bbox = target.get('bbox') or [0,0,0,0]
                    done = elapsed >= 4 or (front is not None and front <= self.cfg.get('navigation',{}).get('goal_reach_m',.45) and abs((bbox[0]+bbox[2])*.5-.5) < .15)
                elif act == 'forward_until_obstacle':
                    done = done or (front is not None and front <= step.get('stop_m',.35)) or elapsed >= step.get('duration',4.)
                elif act == 'search_object':
                    done = self.tools.resolve_object(step['target']) is not None
                    if not done and now >= a['next_sweep']:
                        if a['sweeps'] >= 4:
                            self._finish('target_not_found'); return
                        result = self.tools.dispatch('motion.left', {'duration':.4, 'step_id':a['sid']})
                        if not result.get('ok'):
                            self._finish(result.get('error','tool_failed')); return
                        a['sweeps'] += 1
                        a['next_sweep'] = now+.75
                else: done = elapsed >= .05
                if done:
                    self._finish()
                elif now >= a['deadline']:
                    self._finish('step_timeout')
        if retry:
            from .typesafe_client import build_compact_world
            generation, remaining = retry
            plan = self.decision_client.decide('Obstacle ahead; output up to two bypass steps only.', build_compact_world(self.world,self.safety), remaining)
            with self._lock:
                if generation != self._generation or self._estop_seen.is_set() or self.safety.estop: return
                if plan and plan.get('kind') == 'action' and not plan.get('needs_confirm') and plan.get('steps'):
                    self._queue = plan['steps'][:2] + remaining
                    self._active = None
                    self._total = self._index + len(self._queue)
                else: self._finish('obstacle_blocked')
            self._wake.set()
