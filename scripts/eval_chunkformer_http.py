#!/usr/bin/env python3
"""Evaluate every labeled WAV through the hosted ASR, with resumable JSONL results."""
import argparse,collections,json,os,re,time,unicodedata,wave
from pathlib import Path
import requests
ROOT=Path(__file__).resolve().parents[1]

def normalize(s):
    s=unicodedata.normalize('NFC',s).lower()
    s=''.join(' ' if unicodedata.category(c).startswith(('P','S')) else c for c in s)
    return ' '.join(s.split())

def distance(a,b):
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        row=[i]
        for j,y in enumerate(b,1):
            row.append(min(prev[j]+1,row[j-1]+1,prev[j-1]+(x!=y)))
        prev=row
    return prev[-1]

def load_items(base):
    items={}
    for line in (base/'train.jsonl').read_text().splitlines():
        r=json.loads(line)
        entries=[('main',r)]+[('history',h) for h in r.get('history',[]) if h.get('audio') and 'audio_text' in h]
        for group,x in entries:
            if x['audio'] in items:
                if items[x['audio']]['reference'] != x['audio_text']:
                    raise ValueError('Conflicting references: '+x['audio'])
                continue
            p=base/x['audio']
            with wave.open(str(p)) as w: duration=w.getnframes()/w.getframerate()
            items[x['audio']]={'id':r['id'],'group':group,'audio':x['audio'],'reference':x['audio_text'],'duration_s':duration}
    return sorted(items.values(),key=lambda x:(x['group']!='main',x['audio']))

def percentile(xs,p):
    xs=sorted(xs)
    return xs[min(len(xs)-1,int((len(xs)-1)*p))] if xs else None

def summarize(rows):
    ok=[r for r in rows if r.get('ok')]
    nwords=sum(r['ref_words'] for r in ok); nchars=sum(r['ref_chars'] for r in ok)
    duration=sum(r['duration_s'] for r in ok)
    total_latency=sum(r['http_s'] for r in ok)
    return {'samples':len(rows),'success':len(ok),'failures':len(rows)-len(ok),
      'wer_pct':round(100*sum(r['word_errors'] for r in ok)/nwords,3) if nwords else None,
      'cer_pct':round(100*sum(r['char_errors'] for r in ok)/nchars,3) if nchars else None,
      'word_errors':sum(r['word_errors'] for r in ok),'reference_words':nwords,
      'exact_matches':sum(r['exact'] for r in ok),
      'exact_pct':round(100*sum(r['exact'] for r in ok)/len(ok),3) if ok else None,
      'audio_seconds':round(duration,3),'total_http_seconds':round(total_latency,3),
      'http_rtf':round(total_latency/duration,4) if duration else None,
      'inference_rtf':round(sum(r['result'].get('inference_s',0) for r in ok)/duration,4) if duration else None,
      'http_mean_s':round(total_latency/len(ok),3) if ok else None,
      'http_p95_s':round(percentile([r['http_s'] for r in ok],.95),3) if ok else None,
      'http_max_s':round(max((r['http_s'] for r in ok),default=0),3)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',default='/home/jetbot/test_audio/train')
    p.add_argument('--url',default='http://127.0.0.1:8003')
    args=p.parse_args();base=Path(args.base)
    out=ROOT/'data/chunkformer_eval';out.mkdir(exist_ok=True)
    items=load_items(base)
    wavs={str(x.relative_to(base)) for x in base.rglob('*.wav')}
    manifest={'samples':len(items),'groups':dict(collections.Counter(x['group'] for x in items)),
              'audio_seconds':round(sum(x['duration_s'] for x in items),3),
              'unlabeled_wavs':sorted(wavs-{x['audio'] for x in items}),
              'normalization':'Unicode NFC, lowercase, punctuation/symbols replaced by spaces, collapse whitespace; digits kept; Vietnamese diacritics kept',
              'endpoint':args.url,'model':'chunkformer_epoch24_int8.onnx'}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    print('MANIFEST',json.dumps(manifest,ensure_ascii=False),flush=True)
    resultfile=out/'results.jsonl'
    rows=[json.loads(x) for x in resultfile.read_text().splitlines()] if resultfile.exists() else []
    done={r['audio'] for r in rows}
    session=requests.Session(); session.get(args.url+'/health',timeout=10).raise_for_status()
    started=time.monotonic()
    with resultfile.open('a',buffering=1) as f:
        for item in items:
            if item['audio'] in done:continue
            r=dict(item);t=time.monotonic()
            try:
                with (base/item['audio']).open('rb') as audio:
                    res=session.post(args.url+'/inference',files={'file':audio},timeout=(10,120))
                r['http_s']=round(time.monotonic()-t,4);r['http_status']=res.status_code
                res.raise_for_status();result=res.json()
                if not isinstance(result.get('text'),str): raise ValueError('Missing text in response')
                ref=normalize(item['reference']);hyp=normalize(result['text'])
                r.update(ok=True,result=result,normalized_reference=ref,normalized_hypothesis=hyp,
                         ref_words=len(ref.split()),ref_chars=len(ref.replace(' ','')),
                         word_errors=distance(ref.split(),hyp.split()),
                         char_errors=distance(ref.replace(' ',''),hyp.replace(' ','')),exact=ref==hyp)
            except Exception as exc:
                r.update(ok=False,error=str(exc),http_s=round(time.monotonic()-t,4))
            rows.append(r);f.write(json.dumps(r,ensure_ascii=False)+'\n')
            if len(rows)%25==0 or len(rows)==len(items):
                report={'complete':len(rows)==len(items),'processed':len(rows),'total':len(items),
                        'all':summarize(rows),'main':summarize([r for r in rows if r['group']=='main']),
                        'history':summarize([r for r in rows if r['group']=='history'])}
                (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print('PROGRESS',json.dumps({'processed':len(rows),'total':len(items),'elapsed_s':round(time.monotonic()-started,1),'metrics':report['all']},ensure_ascii=False),flush=True)
            if sum(not x['ok'] for x in rows[-5:])==5:
                raise RuntimeError('Stopping after five consecutive failures; inspect server')
    ok=[r for r in rows if r.get('ok')]
    worst=sorted(ok,key=lambda r:(r['word_errors']/max(r['ref_words'],1),r['word_errors']),reverse=True)[:20]
    (out/'worst_examples.json').write_text(json.dumps(worst,ensure_ascii=False,indent=2))
    print('FINISHED',json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__': main()
