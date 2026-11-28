from __future__ import print_function

import argparse
import json
import os
import ssl
import sys
import time
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jetbot_core.config import load_config
from jetbot_core.typesafe_client import TypeSafeClient


def main():
    parser = argparse.ArgumentParser(description='Decision-model checks; optional locked runtime/audio bench. Never unlocks motors.')
    parser.add_argument('--bench', action='store_true')
    parser.add_argument('--audio', help='Existing WAV to submit through Web ASR')
    args = parser.parse_args()
    client = TypeSafeClient(load_config('config.yaml'))
    world = dict(motion_locked=True, estop=False, blocked=False, front_m=.9, free_side='center', visible_objects=[])
    cases = [
        ('đừng rẽ trái', 'none', []),
        ('đi thẳng à không rẽ phải đi', 'action', ['right']),
        ('đi thẳng hai giây rồi rẽ trái xong quét phòng', 'action', ['forward','left','scan']),
        ('quét phòng rồi đi tới ghế', 'action', ['scan','go_to']),
        ('tìm cái chai', 'action', None),
        ('đi thẳng cho tới khi gặp vật cản', 'action', ['forward_until_obstacle']),
        ('báo cáo trạng thái', 'status', []),
        ('Thủ đô Việt Nam là gì?', 'open_qa', []),
    ]
    rows = []
    for text, kind, acts in cases:
        result = client.decide(text, world)
        assert result is not None, (text, client.last_error)
        assert result['kind'] == kind, (text, result)
        if acts is not None:
            assert [s['act'] for s in result['steps']] == acts, (text,result)
        if 'ghế' in text:
            assert result['steps'][-1]['target'] == 'chair', result
        if 'chai' in text:
            assert any(s['act']=='search_object' and s['target']=='bottle' for s in result['steps']), result
        if text.startswith('đi thẳng hai'):
            assert result['steps'][0]['duration'] == 2., result
        rows.append(dict(text=text,result=result,latency_s=client.last_latency_s))
        print(json.dumps(rows[-1],ensure_ascii=False),flush=True)
    if args.bench or args.audio:
        ctx = ssl._create_unverified_context()
        def call(path, body=None, port=8080, content_type='application/json'):
            data = json.dumps(body).encode('utf8') if body is not None and not isinstance(body,bytes) else body
            req = Request('https://127.0.0.1:%d%s'%(port,path),data=data,headers={'Content-Type':content_type})
            return json.loads(urlopen(req,context=ctx,timeout=45).read().decode())
        def locked():
            state = call('/api/status')
            assert state['allow_motion'] is False, 'Bench requires locked wheels'
            return state
        locked()
        for text, expected in [('đi thẳng hai giây rồi rẽ trái','motion_locked'),
                               ('đi thẳng à không rẽ phải đi','motion_locked'),
                               ('đừng rẽ trái','none')]:
            call('/api/command', {'text':text})
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                state=locked()
                if state['task'].get('goal') == text and not state['agent']['busy'] and not state['agent']['pending']:
                    break
                time.sleep(.05)
            if expected=='motion_locked':
                assert state['task']['failure_reason']=='motion_locked',state['task']
            else:
                assert state['task']['state']=='COMPLETED',state['task']
            print('BENCH',text,state['task']['state'],flush=True)
        call('/api/command',{'text':'khoan dừng lại'})
        assert locked()['task']['state']=='COMPLETED'
        call('/api/manual',{'action':'stop'})
        assert not locked()['sequencer']['queued_steps']
        monitor=call('/api/pipeline',port=8090)
        assert 'sequencer' in monitor
        if args.audio:
            with open(args.audio,'rb') as f: audio=f.read()
            response=call('/api/whisper',audio,content_type='audio/wav')
            assert response['ok'] and response['text'],response
            print('AUDIO',json.dumps(response,ensure_ascii=False),flush=True)
            deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                state=locked()
                if not state['agent']['busy'] and not state['agent']['pending']: break
                time.sleep(.1)
            assert not state['agent']['busy'] and not state['agent']['pending']
            call('/api/command',{'text':'dừng lại'})
            assert locked()['task']['state']=='COMPLETED'
    with open('data/decision-pipeline-smoke.json','w') as f:
        json.dump(dict(cases=rows,bench=args.bench,audio=args.audio),f,ensure_ascii=False,indent=2)
    print('SMOKE OK; no unlock requested')

if __name__ == '__main__':
    main()
