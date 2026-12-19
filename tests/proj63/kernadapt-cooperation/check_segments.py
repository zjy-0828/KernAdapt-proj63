#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Recount the two holdout segments from CSV alone, without importing the reporter."""
from pathlib import Path
from statistics import median
import csv, math, sys

BLOCKS = {'initial':range(1,10), 'resumed':range(10,13)}
SCENES = {'residual':'wait M_finish','short':'wait M_finish','handoff':'wait',
          'clients':'ordinary_wait H_wait','long-read':'wait M0_finish M1_finish',
          'fifo-read':'wait M0_finish M1_finish','idle-read':'wait'}
OPS = 'K0 K2 K3 K4 C L'.split()
COUNTS = 'service jobs unused_service lockcoop regression writes threshold_exceeded natural_exceeds clock_warning placements peer'
COSTS = 'service_cpu profile_ns decode_ns decision_and_guard_ns activation_ns wall_ns'

def check(ok, where):
    if not ok:
        raise ValueError(f'holdout CSV mismatch: {where}')

def metrics(scene):
    endpoints=SCENES[scene].split()
    units = {f't.{k}.p{p}':'lower_pct' for k in endpoints for p in (50,95,99)}
    if not scene.endswith('-read'):
        units['m.same_pct']='pp'
    if scene=='clients':
        units.update({'m.ordinary_rate':'higher_pct','m.M_rate':'higher_pct'})
    return units

UNITS={scene:metrics(scene) for scene in SCENES}

def table(root, name, fields, selected=False):
    index={}
    with (root/(name+'.csv')).open(encoding='utf-8',newline='') as f:
        for r in csv.DictReader(f):
            key=tuple(r[k] for k in fields.split())
            if selected or name=='gates':
                check(r['qualified']==('0' if r.get('metric','t.').startswith('t.') else ''),(name,key))
            if selected and r['metric'] not in UNITS[r['scene']]:
                continue
            check(key not in index,(name,key))
            index[key]=r
    return index

def totals(rows, segmented):
    keys=(COUNTS+' '+COSTS) if segmented else COUNTS
    t={k:sum(int(d[k]) for d in rows) for k in keys.split()}
    t['n']=len(rows)
    for label,field,options in [('result','verdict',['default','rollback','keep']),
                                ('selected','chosen',OPS),('actual','applied_next',OPS)]:
        t.update({label+'_'+v:sum(d[field]==v for d in rows) for v in options})
    if segmented:
        t['charged_ns']=sum(t[k] for k in ('profile_ns','decode_ns','decision_and_guard_ns','wall_ns'))
        t['confirmation_ns']=sum(int(r['confirmation_ns']) for r in rows) if rows[0]['arm']=='C' else ''
    return {k:str(v) for k,v in t.items()}

def compare(row, **expected):
    for k,v in expected.items():
        check(row[k]=='' if v is None else math.isclose(float(row[k]),v,abs_tol=1e-9,rel_tol=1e-12),
              (row['segment'],row['scene'],row['metric'],row.get('block'),k,row[k],v))

def run(root):
    base,arm,key='segment scene phase block','segment scene phase block arm','segment scene pair metric'
    boot,events,signals=(table(root,n,arm) for n in ('boots','decisions','signals'))
    cycles=table(root,'cycles',base)
    timing=table(root,'times',arm+' endpoint')
    gates=table(root,'gates','segment scene arm endpoint')
    series=table(root,'arms','segment scene arm metric',True)
    pairs=table(root,'pairs',key,True)
    changes=table(root,'differences',key+' block',True)
    check(len(boot)==len(events)==294 and len(cycles)==98 and len(signals)==490 and
          len({r['serial'] for r in signals.values()})==490 and gates,'coverage')
    hosts={}
    for idx,c in cycles.items():
        seg,scene,phase,b=idx
        check(c['host']==hosts.setdefault(seg,c['host']) and sorted(c['order'])==list('ABC') and
              (int(b) in BLOCKS[seg] if phase=='blocks' else phase=='screen' and seg=='initial' and b in ('1','2')),idx)
        rows={a:signals[idx+(a,)] for a in ('observe','A','B','C','confirm')}
        check(all(r['host']==c['host'] for r in rows.values()),idx)
        guests=sum(int(x['wall']) for x in rows.values())
        d=events[idx+('C',)]
        check(int(c['closed_ns'])-int(c['start_ns'])==int(c['whole_ns'])==guests+int(c['outside_guests_ns'])
              and guests==int(c['guests_ns']) and d['profile_ns']==rows['observe']['wall']
              and d['confirmation_ns']==c['confirmation_ns']==rows['confirm']['wall']
              and d['applied_next']==d['recommended_next']==rows['confirm']['chosen']
              and d['decision_and_guard_ns']==c['decision_and_guard_ns']
              and int(c['before_targets_ns'])==sum(int(d[k]) for k in ('profile_ns','decode_ns','decision_and_guard_ns')),idx)
        for pos,a in enumerate(c['order'],1):
            k=idx+(a,)
            d,x,s=events[k],boot[k],rows[a]
            active=sum(int(x[f] or 0) for f in ('boot.attach_ns','boot.detach_ns','m.service_start','m.service_stop'))
            check(active==int(d['activation_ns']) and int(x['m.helper_cpu'] or 0)==int(d['service_cpu']),k)
            check(int(d['pos'])==int(x['pos'])==pos and d['host']==x['host']==s['host']==c['host']
                  and d['serial']==x['serial']==s['serial'] and d['chosen']==x['chosen']==s['chosen']
                  and d['wall_ns']==s['wall']==x['boot.wall_ns'] and d['basis_serial']==rows['observe']['serial'],k)
    check(len(set(hosts.values()))==2,'missing restart')
    for split,name in [(True,'segment-tallies'),(False,'tallies')]:
        fields='segment scene arm' if split else 'scene arm'
        tallies=table(root,name,fields)
        check(len(tallies)==(42 if split else 21),name)
        for k,r in tallies.items():
            rows=[d for d in events.values() if d['phase']=='blocks' and tuple(d[f] for f in fields.split())==k]
            check(len(rows)==(len(BLOCKS[k[0]]) if split else 12) and
                  r==dict(zip(fields.split(),k),**totals(rows,split)),(name,k))
    n=len(changes)
    for seg,blocks in BLOCKS.items():
        for scene,units in UNITS.items():
            for metric,unit in units.items():
                values={}
                for a in 'ABC':
                    for b in blocks:
                        k=(seg,scene,'blocks',str(b),a)
                        values[a,b]=float(boot[k][metric])
                        if metric.startswith('t.'):
                            _,endpoint,q=metric.split('.')
                            check(timing[k+(endpoint,)][q]==boot[k][metric] and (seg,scene,a,endpoint) in gates,k)
                    compare(series.pop((seg,scene,a,metric)),n=len(blocks),median=median(values[a,b] for b in blocks))
                for pair in ('A/B','A/C','B/C'):
                    prefix=(seg,scene,pair,metric)
                    gains=[]
                    for b in blocks:
                        x,y=values[pair[0],b],values[pair[2],b]
                        gain=y-x
                        if unit!='pp':
                            scale=100 if unit=='higher_pct' else -100
                            gain=(y-x)*scale/x if x>0 and y>=0 else None
                        row=changes.pop(prefix+(str(b),))
                        check(row['unit']==unit,prefix)
                        compare(row,benchmark=x,treatment=y,raw_delta=y-x,change=gain)
                        if gain is not None:
                            gains.append(gain)
                    row=pairs.pop(prefix)
                    check(row['unit']==unit,prefix)
                    compare(row,n=len(gains),median=median(gains) if gains else None,improved=sum(v>0 for v in gains),
                            equal=gains.count(0),worse=sum(v<0 for v in gains),undefined=len(blocks)-len(gains))
    check(not (changes or pairs or series),'unexpected segment comparisons')
    print('Verified 98 cycles, 490 boots, 63 tallies and',n,'paired observations across separate 9 + 3 blocks.')

if __name__=='__main__':
    run(Path(sys.argv[1]))
