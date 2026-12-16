"""Cross-check raw workload, all waits and cold-pair stability per stratum."""
import argparse
import json
import re
from pathlib import Path
from general_check import replay
from series import order
from stats import capture, export, METRICS


def cross(path, dest):
    plan=json.loads((path/'plan.json').read_text())
    arms=''.join(plan['images'])
    count=len(plan['order'])
    if plan['order']!=order(arms,count):
        raise ValueError('unbalanced or unexpected plan')
    dest.mkdir(exist_ok=True,parents=True)
    suffix='_mono_ns' if 'prepared_mono_ns' in plan else '_ns'
    completed={}
    if suffix=='_mono_ns':
        if not re.fullmatch('[a-f0-9]{64}', plan.get('host_boot', '')):
            raise ValueError('missing host boot ID hash')
        planned=[f'{i:02}-{a}' for i,seq in enumerate(plan['order'],1) for a in seq]
        outcomes=[json.loads(x) for x in (path/'outcomes.jsonl').read_text().splitlines()]
        actual={p.name for p in path.iterdir() if p.is_dir() and re.match(r'^\d+-',p.name)}
        if ([(x['name'],x['rc']) for x in outcomes]!=[(b,0) for b in planned] or
            actual!=set(planned)):
            raise ValueError('outcomes, boot directories or order')
        completed={x['name']:x['end_mono_ns'] for x in outcomes}
    previous=plan['prepared'+suffix]
    audit=[]
    rows=[]
    rejects=[]
    for block,sequence in enumerate(plan['order'],1):
        for arm in sequence:
            boot=path/f'{block:02}-{arm}'
            try:
                meta=json.loads((boot/'identity.json').read_text())
                result=json.loads((boot/'result.json').read_text())
                cmd=meta['command']
                if (cmd[-3]!=plan['images'][arm] or meta['sha256'][cmd[-3]]!=plan['sha256'][arm]
                    or cmd[-1]!='console=ttyS0,115200 loglevel=7 panic=-1 '+plan['params']
                    or not previous < meta['start'+suffix] < result['end'+suffix]
                    or meta.get('host_boot')!=plan.get('host_boot') or meta['timeout']!=plan['timeout']):
                    raise ValueError('image/parameter/order mismatch')
                previous=completed.get(boot.name,result['end'+suffix])
                if previous<result['end'+suffix]:
                    raise ValueError('result time exceeds parent completion')
                report=replay(boot)
                audit.append(report)
                summary=capture(boot)
                for stage in report['stages']:
                    i,n=stage['id'],stage['loops']
                    left=summary[i,n]
                    right=stage['wait_ns']
                    if (any(left[m]!=right[m] for m in METRICS) or left['count']!=right['n'] or
                        left['resolved']!=stage['clock_ok']):
                        raise ValueError('independent ranks disagree')
                    errors=sorted(stage['flags'])+report['flags']
                    rows.append(dict(boot=boot.name,arm=arm,block=block,id=i,loops=n,
                        name=left['name'],n=right['n'],F=report['F_ns'],clock=stage['clock_ok'],
                        valid=not errors,errors=' '.join(errors),**{m:right[m] for m in METRICS}))
            except (OSError,ValueError,IndexError,KeyError,TypeError,StopIteration) as exc:
                rejects.append(dict(boot=boot.name,error=str(exc)))
    (dest/'audit.json').write_text(json.dumps(dict(plan=plan,failures=rejects,boots=audit),indent=1)+'\n')
    if rows:
        export(dest/'checked.csv',rows)
    if rejects:
        raise ValueError(rejects)
    if len(set(b['sha256']['rows.bin'] for b in audit))!=len(audit):
        raise ValueError('duplicate memory dump')
    print(f"{len(audit)} boots, {len(rows)} strata, {sum(r['valid'] for r in rows)} structurally clean, "
          f"{sum(r['clock'] for r in rows)} above the 100x floor")
    if count==2:
        grouped={}
        for r in rows:
            grouped.setdefault((r['arm'],r['id'],r['loops']),[]).append(r)
        gaps=[]
        for key,(a,b) in grouped.items():
            lo,hi=sorted([a['p50'],b['p50']])
            diff=100*(hi-lo)/lo if lo else None
            gaps.append(dict(arm=key[0],id=key[1],name=a['name'],loops=key[2],
                p50_1=a['p50'],p50_2=b['p50'],gap_pct=diff,stable=bool(lo and 20*(hi-lo)<=lo),
                valid=a['valid'] and b['valid'],resolved=a['clock'] and b['clock']))
        export(dest/'gaps.csv',gaps)
        print(f"{sum(x['stable'] for x in gaps)}/{len(gaps)} strata within 5%")
    return rows


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('dest',type=Path)
    a=p.parse_args()
    cross(a.root,a.dest)
