from __future__ import print_function

import argparse
import json
import os
import ssl
import sys
import threading
import time
from types import SimpleNamespace
from urllib.request import urlopen

sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jetbot_core.agent import Agent
from jetbot_core.config import load_config
from jetbot_core.events import EventBus, EventType
from jetbot_core.navigation import LocalPlanner
from jetbot_core.sequencer import ActionSequencer
from jetbot_core.task import TaskManager
from jetbot_core.tools import ToolRouter
from jetbot_core.typesafe_client import TypeSafeClient, build_compact_world
from jetbot_core.world import WorldState, TrackedObject

class Simulation(object):
    def __init__(self,cfg):
        self.bus,self.world=EventBus(),WorldState()
        self.world.update_obstacles(.9,[.1]*5,False,'center',1.,'dry-run')
        self.commands=[]
        # No motor, camera, I2C or runtime constructors are used by this process.
        self.safety=SimpleNamespace(allow_motion=True,estop=False,request=self.commands.append)
        self.planner=LocalPlanner(cfg,self.world,self.safety,self.bus)
        self.tasks=TaskManager(self.world,self.bus)
        memory=SimpleNamespace(add_note=lambda *a,**kw:None,summary_for_llm=lambda *a:'')
        self.tools=ToolRouter(self.world,self.safety,self.planner,SimpleNamespace(enabled=False),memory,self.tasks,self.bus)
        self.client=TypeSafeClient(cfg)
        self.seq=ActionSequencer(cfg,self.world,self.bus,self.tools,self.planner,self.tasks,self.safety,self.client)
        self.agent=Agent(cfg,self.world,self.bus,SimpleNamespace(plan=lambda *a:(None,'disabled in dry-run')),
                         self.tools,self.tasks,memory,self.client,SimpleNamespace(set=lambda *a,**kw:None),
                         safety=self.safety,planner=self.planner,sequencer=self.seq)
        self.started=[]
        self.bus.subscribe(EventType.STEP_STARTED,lambda e:self.started.append(dict(e.payload)))
        self.planner.start();self.seq.start()
    def close(self):
        self.seq.stop();self.planner.stop()
    def wait(self,timeout=12):
        deadline=time.monotonic()+timeout
        while self.seq.is_running() and time.monotonic()<deadline:time.sleep(.01)
        if self.seq.is_running():raise AssertionError('sequence timeout')
    def inject(self,target):
        self.world.upsert_object(TrackedObject(target+'_1',target,[.4,.2,.6,.7],.95))

def main():
    parser=argparse.ArgumentParser(description='Run CYJ with simulated actuation only; real Decision HTTP is optional.')
    parser.add_argument('--dry-run',action='store_true',required=True)
    parser.add_argument('--output',default='data/decision-pipeline-dry-run.json')
    args=parser.parse_args()
    cfg=load_config('config.yaml')
    cfg['llm']['enable_open_qa']=False
    cfg['llm']['enabled_for_control']=False
    ctx=ssl._create_unverified_context()
    def physical_locked():
        status=json.loads(urlopen('https://127.0.0.1:8080/api/status',context=ctx,timeout=3).read().decode())
        assert status['allow_motion'] is False,'Physical runtime is unlocked; refusing test'
        return status['allow_motion']
    physical_locked()
    rows=[]
    def run(name,fn):
        sim=Simulation(cfg);start=time.monotonic()
        try:
            details=fn(sim) or {}
            rows.append(dict(name=name,passed=True,elapsed_s=round(time.monotonic()-start,3),
                             steps=[s['act'] for s in sim.started],task_state=sim.tasks.state,**details))
        except Exception as exc:
            rows.append(dict(name=name,passed=False,elapsed_s=round(time.monotonic()-start,3),
                             steps=[s['act'] for s in sim.started],task_state=sim.tasks.state,error=str(exc)))
        finally:sim.close()
        print(json.dumps(rows[-1],ensure_ascii=False),flush=True)
    def command(text,acts,inject=None):
        def check(sim):
            timer=None
            if inject:
                timer=threading.Timer(1.,lambda:sim.inject(inject));timer.start()
            try:
                sim.agent._handle(dict(text=text,source='dry-run'))
                sim.wait()
                actual=[s['act'] for s in sim.started]
                assert actual==acts,(actual,acts,sim.agent.last_say)
                assert sim.tasks.state=='COMPLETED',(sim.tasks.state,sim.tasks.failure_reason)
                return dict(text=text,decision_latency_s=getattr(sim.client,'last_latency_s',None))
            finally:
                if timer:timer.cancel();timer.join()
        return check
    cases=[
        ('forward','đi thẳng 0.25 giây',['forward']),
        ('backward','đi lùi 0.25 giây',['backward']),
        ('left','rẽ trái 0.25 giây',['left']),
        ('right','rẽ phải 0.25 giây',['right']),
        ('three_steps','đi thẳng 0.25 giây rồi rẽ trái 0.25 giây xong lùi 0.25 giây',['forward','left','backward']),
        ('explicit_two_seconds','đi thẳng hai giây rồi rẽ trái',['forward','left']),
        ('half_second_then_stop','đi nửa giây rồi dừng lại',['forward','stop']),
        ('negation','đừng rẽ trái',[]),
        ('self_correction','đi thẳng à không rẽ phải đi',['right']),
        ('status','báo cáo trạng thái',[]),
    ]
    for name,text,acts in cases:run(name,command(text,acts))
    run('late_chair_after_scan',command('quét phòng rồi đi tới ghế',['scan','go_to'],'chair'))
    def preempt(sim):
        sim.seq.enqueue([{'act':'forward','duration':2.},{'act':'left'}])
        time.sleep(.15)
        sim.agent.submit('rẽ phải')
        with sim.agent._lock:item=sim.agent._pending.pop()
        sim.agent._handle(item);sim.wait()
        assert [s['act'] for s in sim.started]==['forward','right'],sim.started
    run('barge_in',preempt)
    def emergency(sim):
        sim.seq.enqueue([{'act':'forward','duration':2.},{'act':'left'}]);time.sleep(.15)
        start=time.perf_counter();sim.agent.submit('khoan dừng lại');latency=(time.perf_counter()-start)*1000
        assert not sim.seq.is_running()
        assert sim.tasks.state=='COMPLETED'
        assert [s['act'] for s in sim.started]==['forward'],sim.started
        return dict(stop_submit_ms=latency)
    run('voice_stop',emergency)
    def macro(sim):
        sim.seq.enqueue([{'act':'forward_until_obstacle','duration':2.,'stop_m':.35}]);time.sleep(.2)
        sim.world.update_obstacles(.3,[.2]*5,False,'center',1.,'dry-run');sim.wait()
        assert sim.tasks.state=='COMPLETED'
    run('obstacle_macro',macro)
    def locked(sim):
        sim.safety.allow_motion=False
        sim.agent._handle(dict(text='đi thẳng rồi rẽ trái',source='dry-run'));sim.wait()
        assert sim.tasks.failure_reason=='motion_locked'
        assert not sim.started
    run('motion_locked',locked)
    for name,bins,side in [('left_blocked',[.95,.85,.5,.05,.02],'right'),('right_blocked',[.02,.05,.5,.85,.95],'left'),('half_mean',[.95,0.,.5,.6,.6],'left'),('balanced',[.1,.1,1.,.1,.1],'center')]:
        def check(sim,bins=bins,side=side):
            sim.world.update_obstacles(.2,bins,True,'center',1.,'dry-run')
            compact=build_compact_world(sim.world,sim.safety)
            assert compact['free_side']==side,compact
            return dict(bins=bins,expected_free_side=side,actual_free_side=compact['free_side'])
        run(name,check)
    for side,bins in [('right',[.95,.85,.5,.05,.02]),('left',[.02,.05,.5,.85,.95])]:
        def recovery(sim,side=side,bins=bins):
            seen=[]
            original=sim.client.decide
            def record(*a,**kw):
                result=original(*a,**kw);seen.append(dict(world=a[1],decision=result,error=sim.client.last_error));return result
            sim.client.decide=record
            sim.seq.enqueue([{'act':'forward','duration':3.},{'act':'stop'}]);time.sleep(.15)
            sim.world.update_obstacles(.2,bins,True,'center',1.,'dry-run')
            sim.bus.emit(EventType.NAVIGATION_RECOVERY_FAILED,'dry-run',{})
            deadline=time.monotonic()+6
            while not seen and time.monotonic()<deadline:time.sleep(.02)
            assert seen,'No Decision request'
            assert seen[0]['world']['free_side']==side,seen
            plan=seen[0]['decision']
            assert plan and not plan['needs_confirm'],seen
            acts=[s['act'] for s in plan['steps']]
            assert side in acts and ('left' if side=='right' else 'right') not in acts,acts
            sim.wait()
            assert sim.tasks.state=='COMPLETED',(sim.tasks.state,sim.tasks.failure_reason)
            actual=[step['act'] for step in sim.started]
            assert side in actual and actual[-1]=='stop',actual
            return dict(expected_free_side=side,redecision=seen[0])
        run('redecision_'+side,recovery)
    physical_locked()
    report=dict(dry_run=True,physical_allow_motion=False,actuator='in-memory recording only',
                passed=sum(r['passed'] for r in rows),total=len(rows),cases=rows)
    with open(args.output,'w') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print('RESULT %d/%d PASS'%(report['passed'],report['total']))
    return 0 if report['passed']==report['total'] else 1

if __name__=='__main__':sys.exit(main())
