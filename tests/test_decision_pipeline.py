from __future__ import print_function
import unittest
from jetbot_core.vn_normalizer import analyze_utterance as analyze

class TestVnNormalizer(unittest.TestCase):
    def test_emergency(self):
        for t in ['khoan dừng lại', 'đứng im', 'đừng đi nữa', 'stop']:
            self.assertTrue(analyze(t)['is_emergency_stop'])
    def test_sequence_stop(self):
        a = analyze('tiến lên hai giây rồi dừng lại')
        self.assertFalse(a['is_emergency_stop'])
        self.assertEqual(a['offline_steps'], [{'act':'forward','duration':2.0}, {'act':'stop'}])
    def test_three(self):
        self.assertEqual([s['act'] for s in analyze('đi thẳng một giây rưỡi rồi rẽ trái sau đó quét phòng')['offline_steps']], ['forward','left','scan'])
    def test_half(self): self.assertEqual(analyze('đi nửa giây')['offline_steps'][0]['duration'], .5)
    def test_decimal_words(self): self.assertFalse(analyze('đi không phẩy năm giây')['has_negation'])
    def test_suffix(self): self.assertEqual(analyze('rẽ trái đi')['offline_steps'], [{'act':'left','duration':.6}])
    def test_negation(self): self.assertEqual(analyze('đừng rẽ trái')['offline_steps'], [])
    def test_correction(self): self.assertTrue(analyze('đi thẳng à không rẽ phải đi')['has_negation'])
    def test_unknown_tail(self): self.assertFalse(analyze('đi tới chỗ ghế')['offline_complete'])
    def test_angle(self): self.assertAlmostEqual(analyze('rẽ trái chín mươi độ')['offline_steps'][0]['duration'], .65)
    def test_unicode(self):
        import unicodedata
        self.assertTrue(analyze(unicodedata.normalize('NFD','rẽ trái'))['offline_complete'])
    def test_clamp(self): self.assertEqual(analyze('đi 99 giây')['offline_steps'][0]['duration'], 4)


class TestPlannerCompletion(unittest.TestCase):
    def test_planner_emits_step_completed(self):
        from jetbot_core.navigation import LocalPlanner
        from jetbot_core.events import EventBus, EventType
        from jetbot_core.world import WorldState
        import time
        bus = EventBus()
        world = WorldState()
        planner = LocalPlanner({}, world, None, bus)
        events = []
        bus.subscribe(EventType.STEP_COMPLETED, events.append)
        planner.set_mode('left', .001, step_id='test')
        time.sleep(.003)
        planner._compute()
        self.assertEqual(events[0].payload['step_id'], 'test')
        planner._compute()
        self.assertEqual(len(events), 1)

class SequencerFixture(object):
    def setUp(self):
        import time
        from jetbot_core.events import EventBus
        from jetbot_core.world import WorldState
        from jetbot_core.task import TaskManager
        from jetbot_core.sequencer import ActionSequencer
        from types import SimpleNamespace
        self.bus, self.world = EventBus(), WorldState()
        self.planner = SimpleNamespace(mode='idle', target=None)
        self.planner.halt = lambda: setattr(self.planner,'mode','idle')
        self.safety = SimpleNamespace(allow_motion=True, estop=False)
        self.calls = []
        def dispatch(name,args):
            self.calls.append((name,dict(args),time.monotonic()))
            self.planner.mode = name.split('.')[-1]
            if name == 'nav.go_to':
                self.assertEqual(self.tools.resolve_object(args['target']), 'chair_1')
                self.planner.mode = 'follow'
            return {'ok':True}
        self.objects = {}
        self.tools = SimpleNamespace(dispatch=dispatch, _scanning=True, resolve_object=lambda ref:self.objects.get(ref))
        self.tasks = TaskManager(self.world,self.bus)
        self.seq = ActionSequencer({},self.world,self.bus,self.tools,self.planner,self.tasks,self.safety)
    def advance(self):
        from jetbot_core.events import EventType
        a = self.seq._active
        self.planner.mode = 'idle'
        self.bus.emit(EventType.STEP_COMPLETED,'test',{'step_id':a['sid']})
        self.seq._tick()
class TestSequencer(SequencerFixture, unittest.TestCase):
    def test_sequencer_no_overwrite(self):
        import time
        self.seq.enqueue([{'act':a,'duration':.25} for a in ['forward','left','backward']])
        start = time.monotonic()
        for i in range(3):
            self.seq._tick()
            self.seq._tick()
            self.assertEqual(len(self.calls),i+1)
            time.sleep(.25)
            self.advance()
        self.assertGreaterEqual(time.monotonic()-start,.7)
        self.assertEqual(self.tasks.state,'COMPLETED')
    def test_late_target_binding_after_scan(self):
        from jetbot_core.events import EventType
        self.seq.enqueue([{'act':'scan'},{'act':'go_to','target':'chair'}])
        self.seq._tick()
        self.assertEqual(len(self.calls),1)
        self.objects['chair'] = 'chair_1'
        self.bus.emit(EventType.SCAN_COMPLETED,'test',{})
        self.seq._tick(); self.seq._tick()
        self.assertEqual(self.planner.mode,'follow')
    def test_barge_in_preemption(self):
        self.seq.enqueue([{'act':'forward','duration':2},{'act':'left'}])
        self.seq._tick()
        self.seq.enqueue([{'act':'right'}]); self.seq._tick()
        self.assertEqual([r[0] for r in self.calls],['motion.forward','motion.right'])
    def test_motion_locked_aborts_remaining_queue(self):
        self.safety.allow_motion=False
        self.seq.enqueue([{'act':'forward'},{'act':'left'}]); self.seq._tick()
        self.assertFalse(self.seq.is_running())
        self.assertEqual(self.tasks.failure_reason,'motion_locked')
        self.assertEqual(self.calls,[])
    def test_estop_clears_queue_synchronously(self):
        from jetbot_core.events import EventType
        self.seq.enqueue([{'act':'left'},{'act':'right'}]); self.seq._tick()
        self.bus.emit(EventType.EMERGENCY_STOP,'test',{})
        self.assertFalse(self.seq.is_running())
    def test_stale_completion_ignored(self):
        from jetbot_core.events import EventType
        self.seq.enqueue([{'act':'left'},{'act':'right'}]); self.seq._tick()
        self.bus.emit(EventType.STEP_COMPLETED,'test',{'step_id':'stale'})
        self.seq._tick()
        self.assertEqual(len(self.calls),1)
    def test_deadline_fails_closed(self):
        self.seq.enqueue([{'act':'left'},{'act':'right'}]); self.seq._tick()
        self.seq._active['deadline']=0
        self.seq._tick()
        self.assertEqual(self.tasks.failure_reason,'step_timeout')

class TestDecisionClient(unittest.TestCase):
    def setUp(self):
        import threading
        from http.server import HTTPServer, BaseHTTPRequestHandler
        from socketserver import ThreadingMixIn
        import json, time
        owner = self
        self.fallback, self.slow, self.invalid, self.formats = False, False, False, []
        self.reply = None
        class Server(ThreadingMixIn, HTTPServer): daemon_threads=True
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])).decode())
                fmt=body['response_format']['type']; owner.formats.append(fmt)
                if owner.fallback and fmt=='json_schema':
                    self.send_response(400); self.end_headers(); return
                if owner.slow: time.sleep(.15)
                result=dict(say='ok',kind='action',needs_confirm=False,steps=[{'act':a,'duration':99} for a in ['forward','left','backward']])
                if owner.invalid: result['steps'][1]['act']='fly'
                if owner.reply is not None: result = owner.reply
                data=json.dumps({'choices':[{'message':{'content':json.dumps(result)}}]}).encode()
                self.send_response(200); self.end_headers()
                try: self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError): pass
        self.server=Server(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01})
        self.thread.daemon=True; self.thread.start()
        from jetbot_core.typesafe_client import TypeSafeClient
        self.client=TypeSafeClient({'typesafe':{'enabled':True,'provider':'openai_compat','api_url':'http://127.0.0.1:%d/v1'%self.server.server_port,'timeout_s':.05}})
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def test_multistep(self):
        result=self.client.decide('test')
        self.assertEqual(len(result['steps']),3)
        self.assertEqual(result['steps'][0]['duration'],4.)
    def test_schema_fallback(self):
        self.fallback=True
        self.assertIsNotNone(self.client.decide('test'))
        self.assertEqual(self.formats,['json_schema','json_object'])
    def test_timeout(self):
        self.slow=True
        self.assertIsNone(self.client.decide('test'))
    def test_rejects_whole_invalid_plan(self):
        self.invalid=True
        self.assertIsNone(self.client.decide('test'))

    def test_rejects_negated_motion_even_if_schema_valid(self):
        self.reply=dict(say='go',kind='action',needs_confirm=False,steps=[{'act':'left','duration':.6}])
        self.assertIsNone(self.client.decide('đừng rẽ trái'))
        self.assertIn('prohibited',self.client.last_error)
    def test_rejects_wrong_self_correction(self):
        self.reply=dict(say='go',kind='action',needs_confirm=False,steps=[{'act':'forward','duration':1.}])
        self.assertIsNone(self.client.decide('đi thẳng à không rẽ phải đi'))
        self.assertIn('self-correction',self.client.last_error)
    def test_accepts_final_corrected_action(self):
        self.reply=dict(say='right',kind='action',needs_confirm=False,steps=[{'act':'right','duration':.6}])
        self.assertEqual(self.client.decide('đi thẳng à không rẽ phải đi')['steps'],self.reply['steps'])

class TestPipelineIntegration(SequencerFixture, unittest.TestCase):
    def setUp(self):
        SequencerFixture.setUp(self)
        from jetbot_core.agent import Agent
        from types import SimpleNamespace
        self.network=[]
        self.decision=SimpleNamespace(decide=lambda *args:self.network.append(args))
        self.agent=Agent({},self.world,self.bus,None,self.tools,self.tasks,None,self.decision,None,
                         safety=self.safety,planner=self.planner,sequencer=self.seq)
    def test_offline_agent_no_network(self):
        self.agent._handle({'text':'đi thẳng hai giây rồi rẽ trái','source':'web'})
        self.assertEqual(self.network,[])
        self.assertEqual(len(self.seq.snapshot()['queued_steps']),2)
    def test_voice_stop_clears_immediately(self):
        self.seq.enqueue([{'act':'left'},{'act':'right'}]);self.seq._tick()
        self.agent.submit('khoan dừng lại')
        self.assertFalse(self.seq.is_running())
        self.assertEqual(self.agent._pending,[])
        self.assertEqual(self.network,[])
    def test_manual_stop_clears_sequence(self):
        from jetbot_core.runtime import JetBotRuntime
        from types import SimpleNamespace
        self.safety.request=lambda *args:None
        runtime=SimpleNamespace(agent=self.agent,sequencer=self.seq,planner=self.planner,safety=self.safety)
        self.seq.enqueue([{'act':'left'},{'act':'right'}]);self.seq._tick()
        JetBotRuntime._handle_manual(runtime,'stop',{})
        self.assertFalse(self.seq.is_running())
    def test_late_http_reply_after_stop_discarded(self):
        def decide(*args):
            self.agent.submit('dừng lại')
            return {'kind':'action','steps':[{'act':'forward'}],'needs_confirm':False}
        self.decision.decide=decide
        self.agent._handle({'text':'tìm cái ghế','source':'web'})
        self.assertFalse(self.seq.is_running())
    def test_negation_does_not_reach_keyword(self):
        self.agent.keyword_map=[(('rẽ trái',),'left')]
        self.agent._handle({'text':'đừng rẽ trái','source':'web'})
        self.assertEqual(len(self.network),1)
        self.assertEqual(self.calls,[])
    def test_locked_offline_agent(self):
        self.safety.allow_motion=False
        self.agent._handle({'text':'đi thẳng hai giây rồi rẽ trái','source':'web'})
        self.seq._tick()
        self.assertEqual(self.tasks.failure_reason,'motion_locked')

class TestMacroSafety(SequencerFixture, unittest.TestCase):
    def test_obstacle_macro_success(self):
        self.world.update_obstacles(.3,[.3]*5,False,'center',1.,'test')
        self.seq.enqueue([{'act':'forward_until_obstacle','stop_m':.35}])
        self.seq._tick();self.seq._tick()
        self.assertEqual(self.tasks.state,'COMPLETED')
        self.assertEqual(self.planner.mode,'idle')
    def test_search_binds_after_detection(self):
        self.seq.enqueue([{'act':'search_object','target':'chair'},{'act':'go_to','target':'chair'}])
        self.seq._tick();self.seq._tick()
        self.objects['chair']='chair_1'
        self.seq._tick();self.seq._tick()
        self.assertEqual(self.planner.mode,'follow')
    def test_redecision_retains_remaining_steps(self):
        from types import SimpleNamespace
        from jetbot_core.events import EventType
        self.seq.decision_client=SimpleNamespace(enabled=True,decide=lambda *args:dict(kind='action',needs_confirm=False,steps=[{'act':'backward','duration':.5}]))
        self.seq.enqueue([{'act':'forward'},{'act':'right'}]); self.seq._tick()
        self.bus.emit(EventType.NAVIGATION_RECOVERY_FAILED,'test',{})
        self.seq._tick()
        self.assertEqual([s['act'] for s in self.seq.snapshot()['queued_steps']],['backward','right'])
    def test_redecision_reply_after_cancel_discarded(self):
        from types import SimpleNamespace
        from jetbot_core.events import EventType
        def decide(*args):
            self.seq.cancel('manual_override')
            return dict(kind='action',needs_confirm=False,steps=[{'act':'backward'}])
        self.seq.decision_client=SimpleNamespace(enabled=True,decide=decide)
        self.seq.enqueue([{'act':'forward'},{'act':'right'}]);self.seq._tick()
        self.bus.emit(EventType.NAVIGATION_RECOVERY_FAILED,'test',{})
        self.seq._tick()
        self.assertFalse(self.seq.is_running())


class TestNormalizerSpecEdges(unittest.TestCase):
    def test_longer_commands_are_not_shadowed(self):
        for text, act in [('đi lùi','backward'),('scan the room','scan'),('nhé rẽ trái','left')]:
            self.assertEqual(analyze(text)['offline_steps'][0]['act'],act)
    def test_spec_angles_and_duration(self):
        for text, expected in [('rẽ trái bốn mươi lăm độ',.35),('quay đầu',1.3),('nhích nhẹ',.4),('đi ba giây rưỡi',3.5)]:
            self.assertEqual(analyze(text)['offline_steps'][0]['duration'],expected)
    def test_unknown_clause_never_executes_partial_plan(self):
        self.assertFalse(analyze('đi thẳng rồi nếu có ghế rẽ trái')['offline_complete'])
        self.assertEqual(analyze('đi thẳng rồi nếu có ghế rẽ trái')['offline_steps'],[])

class TestEventIsolation(SequencerFixture, unittest.TestCase):
    def test_callback_does_not_wait_for_slow_tool(self):
        import threading, time
        from jetbot_core.events import EventType
        entered, release, delivered = threading.Event(), threading.Event(), threading.Event()
        original=self.tools.dispatch
        def slow(name,args):
            entered.set();release.wait(1.)
            return original(name,args)
        self.tools.dispatch=slow
        self.seq.enqueue([{'act':'left'}])
        worker=threading.Thread(target=self.seq._tick);worker.start()
        self.assertTrue(entered.wait(1))
        def emit():
            self.bus.emit(EventType.EMERGENCY_STOP,'test',{})
            delivered.set()
        emitter=threading.Thread(target=emit);emitter.start()
        try:
            self.assertTrue(delivered.wait(.1),'EventBus callback blocked behind tool dispatch')
            self.assertFalse(self.seq.is_running())
        finally:
            release.set();worker.join(1);emitter.join(1)
    def test_scan_completion_id_must_match(self):
        from jetbot_core.events import EventType
        self.seq.enqueue([{'act':'scan'},{'act':'left'}]);self.seq._tick()
        self.bus.emit(EventType.SCAN_COMPLETED,'test',{'step_id':'old-scan'})
        self.seq._tick()
        self.assertEqual(self.seq.snapshot()['active_step']['act'],'scan')
    def test_macro_does_not_start_when_already_at_stop_distance(self):
        self.world.update_obstacles(.3,[.3]*5,False,'center',1.,'test')
        self.seq.enqueue([{'act':'forward_until_obstacle'}]);self.seq._tick()
        self.assertEqual(self.calls,[])
        self.assertEqual(self.tasks.state,'COMPLETED')


class TestAgentSpecStates(SequencerFixture, unittest.TestCase):
    setUp = TestPipelineIntegration.setUp
    # Only the new cases are collected below; share construction without repeating parent tests.
    def test_stop_task_is_completed(self):
        self.agent.submit('dừng lại')
        self.assertEqual(self.tasks.state,'COMPLETED')
        self.assertEqual(self.tasks.action,'stop')
    def test_locked_failure_updates_agent_say(self):
        self.safety.allow_motion=False
        self.agent._handle({'text':'rẽ trái','source':'web'})
        self.seq._tick()
        self.assertEqual(self.agent.last_say,'Motion is currently locked.')
    def test_offline_status_reports_state(self):
        self.agent._handle({'text':'trạng thái','source':'web'})
        self.assertEqual(self.tasks.state,'COMPLETED')
        self.assertFalse(self.seq.is_running())
        self.assertEqual(self.network,[])
    def test_confirmation_never_dispatches(self):
        self.decision.decide=lambda *args:dict(kind='action',steps=[{'act':'left'}],needs_confirm=True)
        self.agent._handle({'text':'có nên quay sang trái không','source':'web'})
        self.assertEqual(self.calls,[])
        self.assertEqual(self.tasks.action,'waiting_confirmation')


class TestThreadedExecution(unittest.TestCase):
    def test_real_planner_and_sequencer_complete_in_order(self):
        import time
        from types import SimpleNamespace
        from jetbot_core.events import EventBus,EventType
        from jetbot_core.world import WorldState
        from jetbot_core.task import TaskManager
        from jetbot_core.navigation import LocalPlanner
        from jetbot_core.tools import ToolRouter
        from jetbot_core.sequencer import ActionSequencer
        bus,world=EventBus(),WorldState()
        safety=SimpleNamespace(allow_motion=True,estop=False,request=lambda cmd:None)
        planner=LocalPlanner({},world,safety,bus)
        tasks=TaskManager(world,bus)
        tools=ToolRouter(world,safety,planner,SimpleNamespace(enabled=False),None,tasks,bus)
        seq=ActionSequencer({},world,bus,tools,planner,tasks,safety)
        started=[]
        bus.subscribe(EventType.STEP_STARTED,lambda e:started.append(e.payload['act']))
        seq.enqueue([dict(act=a,duration=.25) for a in ('forward','left','backward')])
        t=time.monotonic()
        planner.start();seq.start()
        try:
            deadline=t+2.5
            while seq.is_running() and time.monotonic()<deadline: time.sleep(.01)
            self.assertEqual(tasks.state,'COMPLETED')
            self.assertEqual(started,['forward','left','backward'])
            self.assertGreaterEqual(time.monotonic()-t,.70)
        finally:
            seq.stop();planner.stop()

class TestCancellationLifecycle(SequencerFixture,unittest.TestCase):
    def test_manual_cancel_sets_task_cancelled(self):
        self.seq.enqueue([{'act':'left'},{'act':'right'}]);self.seq._tick()
        self.seq.cancel('manual_override')
        self.assertEqual(self.tasks.state,'CANCELLED')
        self.assertFalse(self.seq.is_running())
    def test_estop_after_agent_cancel_does_not_break_worker(self):
        from jetbot_core.events import EventType
        self.seq.enqueue([{'act':'left'}]);self.seq._tick()
        self.tasks.cancel('estop')
        self.bus.emit(EventType.EMERGENCY_STOP,'test',{})
        self.seq._tick()
        self.assertFalse(self.seq.is_running())
        self.assertEqual(self.tasks.state,'CANCELLED')


class TestCompactWorldOccupancy(unittest.TestCase):
    def side(self,bins):
        from types import SimpleNamespace
        from jetbot_core.world import WorldState
        from jetbot_core.typesafe_client import build_compact_world
        world=WorldState()
        world.update_obstacles(.2,bins,True,'center',1.,'test')
        return build_compact_world(world,SimpleNamespace(allow_motion=False,estop=False))['free_side']
    def test_left_blocked_right_open(self):
        self.assertEqual(self.side([.95,.85,.5,.05,.02]),'right')
    def test_right_blocked_left_open(self):
        self.assertEqual(self.side([.02,.05,.5,.85,.95]),'left')
    def test_uses_entire_half_not_edge(self):
        self.assertEqual(self.side([.95,0.,.5,.6,.6]),'left')
    def test_center_does_not_bias_sides(self):
        self.assertEqual(self.side([.1,.1,1.,.1,.1]),'center')
    def test_empty_and_single_center(self):
        self.assertEqual(self.side([]),'center')
        self.assertEqual(self.side([1.]),'center')
    def test_seven_bins(self):
        self.assertEqual(self.side([1.,1.,0.,.5,.1,.1,.1]),'right')
