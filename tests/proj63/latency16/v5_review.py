"""Keep the failed REALTIME series intact. Never issue a qualification for it."""
from pathlib import Path
import contextlib
import hashlib
import io
import json
from candidate import LAB, ROOT
from general_check import replay
from independent import compare_levels, read, need
from verify_images import verify
from study import validate

dest=ROOT/'evidence/proj63/2026-12-16-latency/v5'
dest.mkdir(exist_ok=True,parents=True)
idx=[]
clock=[]
hashes=[]
path=LAB/'v512-stats'
screen=LAB/'v5-check-stats'
bad=read(path/'audit.json')['failures']
need(bad==[dict(boot='04-L',error='image/parameter/order mismatch')],bad)
for name in ['v5-check','v512']:
    base=LAB/name
    plan=read(base/'plan.json')
    validate(plan, verify(plan),'NBPL','v5')
    prev=plan['prepared_ns']
    names=[f'{j:02}-{k}' for j,seq in enumerate(plan['order'],1) for k in seq]
    outcomes=[json.loads(x) for x in (base/'outcomes.jsonl').read_text().splitlines()]
    need(names==[x['name'] for x in outcomes],name)
    for fn in ('plan.json','outcomes.jsonl'):
        x=(base/fn).read_bytes()
        hashes.append(f'{hashlib.sha256(x).hexdigest()}  {name}/{fn}')
        (dest/(name+'-'+fn)).write_bytes(x)
    for row in outcomes:
        k=row['name']
        b=base/k
        identity=read(b/'identity.json')
        command=identity['command']
        result=read(b/'result.json')
        img=plan['images'][k[-1]]
        need(not row['rc'] and identity['timeout']==plan['timeout'] and
             command[-4:]==['-kernel',img,'-append','console=ttyS0,115200 loglevel=7 panic=-1 '+plan['params']] and
             identity['sha256'][img]==plan['sha256'][k[-1]] and
             {v for f,v in identity['sha256'].items() if Path(f).name=='boot.py'}=={plan['launcher']},b)
        start,end,final=identity['start_ns'],result['end_ns'],row['end_ns']
        need(start<end and prev<start,b)
        if end>final:
            clock.append(dict(series=name,boot=k,launcher_end_ns=end,outcome_ns=final,
                              backwards_ns=end-final))
        prev=final
        audit=replay(b)
        for fn,h in audit['sha256'].items():
            hashes.append(f'{h}  {name}/{k}/{fn}')
        need(not audit['flags'] and not any(x['flags'] for x in audit['stages']), b)
        idx.append(dict(name=name,boot=k,digest=audit['sha256']['rows.bin'],
                       strata=len(audit['stages']),rows=result['rows'],F=audit['F_ns']))
need(len(clock)==1 and clock[0]['boot']=='03-N' and len(idx)==56 and
     len(set(x['digest'] for x in idx))==56,clock)
next_ns=read(LAB/'v512/04-L/identity.json')['start_ns']
clock[0]['next_start_ns']=next_ns
clock[0]['apparent_overlap_ns']=clock[0]['launcher_end_ns']-next_ns
need(clock[0]['apparent_overlap_ns']>0,clock)
info=io.StringIO()
with contextlib.redirect_stdout(info):
    compare_levels(LAB/'independent-v5',path)
    print('Original host chronology failed',clock)
    print('All pairs descriptive. No qualification or replacement.')
print(info.getvalue())
(dest/'review.txt').write_text(info.getvalue())
(dest/'clock-failure.json').write_text(json.dumps(dict(formal_ready=False,
    original_error=bad,chronology=clock,per_boot=idx),indent=2)+'\n')
(dest/'raw.sha256').write_text('\n'.join(hashes)+'\n')
for f in [path/'levels.csv',path/'paired.csv',path/'boots.csv',path/'images.json',
          screen/'gaps.csv',LAB/'independent-v5/timing.csv']:
    (dest/f.name).write_text(f.read_text())
