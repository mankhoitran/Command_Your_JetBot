#!/usr/bin/env python3
"""Summarize saved HTTP ASR evaluation, including digit-sensitive subsets."""
import csv,json,re,sys
from pathlib import Path
from eval_chunkformer_http import summarize
out=Path(__file__).resolve().parents[1]/'data/chunkformer_eval'
rows=[json.loads(x) for x in (out/'results.jsonl').read_text().splitlines()]
manifest=json.loads((out/'manifest.json').read_text())
report={'complete':len(rows)==manifest['samples'],'processed':len(rows),'total':manifest['samples'],
        'normalization':manifest['normalization'],'all':summarize(rows)}
for group in ('main','history'):
    report[group]=summarize([r for r in rows if r['group']==group])
report['without_digits_in_reference']=summarize([r for r in rows if not re.search(r'\d',r['reference'])])
report['with_digits_in_reference']=summarize([r for r in rows if re.search(r'\d',r['reference'])])
(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
with (out/'results.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=['audio','group','reference','hypothesis','ok','duration_s','http_s','wer_pct','cer_pct','error'])
    w.writeheader()
    for r in rows:
        w.writerow({'audio':r['audio'],'group':r['group'],'reference':r['reference'],
                    'hypothesis':r.get('result',{}).get('text',''),'ok':r['ok'],
                    'duration_s':r['duration_s'],'http_s':r['http_s'],
                    'wer_pct':round(100*r['word_errors']/max(r['ref_words'],1),2) if r['ok'] else '',
                    'cer_pct':round(100*r['char_errors']/max(r['ref_chars'],1),2) if r['ok'] else '',
                    'error':r.get('error','')})
print(json.dumps(report,ensure_ascii=False,indent=2))
