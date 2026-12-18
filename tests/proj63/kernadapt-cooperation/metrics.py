#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Per-boot checks and estimands. No pooled request percentiles across boots."""
from pathlib import Path
from statistics import mean, median
import sys
import re
from suite import actions,reader,stream,verify,require,read
from raw import single
# guest.py adds this repository's unchanged latency16 to sys.path.
from independent import clocks


def quantiles(values):
    x=sorted(values)
    n=len(x)
    require(n,'empty endpoint')
    return dict(n=n,mean=mean(x),minimum=x[0],maximum=x[-1],
                **{f'p{q}':x[(n*q+99)//100-1] for q in (50,95,99)})


def timing(d,require_probe=True):
    m,raw,c,p,a,rows,j=actions.analyze(d)
    live=rows[c['warm']:]
    require(c['kind'] in (1,3,4,5) and len(live)==c['n'], 'unsupported endpoint')
    metrics=dict(samples=len(live),requests=len(live),ordinary=len(live),blocked=len(live),
                 ordinary_blocked=len(live),pi_up=sum(r['pi_up'] for r in live),
                 pi_down=sum(r['pi_down'] for r in live),sleeps=sum(r['x_sleep_count'] for r in live),
                 ext_at_get=sum(r['sc_l']==2 for r in live),rt_at_get=sum(r['sc_l']==3 for r in live),
                 first_same=sum(r['x_switch_cpu']==1 for r in live),got_same=sum(r['x_got_cpu']==1 for r in live),
                 same_pct=100*sum(r['x_got_cpu']==1 for r in live)/len(live),
                 preempted=sum(r['m_start']<r['l_end'] for r in live if r['m_go']),
                 cpu=0,switches=0,migrations=0)
    for name in 'lxhdm':
        for key in ('cpu','switches','migrations'):
            metrics[name.upper()+'_'+key]=total=sum(r[name+'_'+key] for r in live)
            metrics[key]+=total
    metrics['L_done']=len(live)
    metrics['L_iters']=len(live)*c['work']
    metrics['M_done']=len(live) if c['bg'] else 0
    metrics['M_iters']=len(live)*c['bg']
    metrics['X_hot_reads']=len(live)*c['hot']
    metrics['M_max_gap']=max(r['m_gap'] for r in live)
    metrics['L_max_gap']=max(r['l_gap'] for r in live)
    groups={k:[s[end]-s[begin] for s in live] for k,begin,end in (
            ('wait','x_try','x_got'),('owner','l_start','l_end'),
            ('to_switch','l_end','x_switch'),('handoff','l_end','x_got'),
            ('remaining','l_allow','x_got'),('hot','x_got','x_end'))}
    if c['bg']:
        groups['M_launch']=[s['m_start']-s['m_go'] for s in live]
        groups['M_finish']=[s['m_end']-s['m_go'] for s in live]
    expect=stream.work(c['work'])
    bg=stream.work(c['bg']) if c['bg'] else 0
    require(all(r['l_work']==expect and r['m_work']==bg for r in rows),'work mismatch')
    if p['mode']!='K0':
        require(a['release']==len(rows)*(2+(c['kind'] in (3,4))) and
                a['slow']==len(rows),'lost ordinary call')
        expected='original' if not c['trylock'] else 'bridge' if p['bridge'] else 'no_source'
        require(a[expected]==len(rows) and not (a['bad_edge'] or a['rebind'] or a['duplicate']),
                'proof provenance')
        require(a['nest_dsq'] == (len(rows) if p['nest'] and expected!='no_source' else 0), 'placement')
        if expected=='no_source':
            require(not a['write'],'unproven slice')
    require(all(min(group)>=0 for group in groups.values()),'reversed timestamps')
    return m,raw,c,p,a,metrics,groups


def shared(d):
    m,raw,c,p,a,obj,svc,roles,rows=reader.analyze(d)
    live=rows[c['warm']:]
    require(not c['flag']&4 and len(live)==c['n'],'invalid writer timing')
    if m['mode']!='K0':
        require('peer_calls' in a,'missing reader program')
    ch=[reader.characterize(s) for s in live]
    metrics=dict(samples=len(live),requests=len(live),ordinary=0,ordinary_blocked=0,
                 blocked=len(live),pi_up=sum(int(s['r0_pi19']>0)+int(s['r1_pi19']>0)
                                            +int(s['r1_pi49']>0) for s in live),
                 ext_at_get=sum(int(s['r0_class']==2)+int(s['r1_class']==2) for s in live),
                 rt_at_get=sum(int(s['r0_class']==3)+int(s['r1_class']==3) for s in live),
                 dual=sum(s['count']==2 for s in live),
                 service=svc['configured'],jobs=svc['jobs'],helper_cpu=svc.get('runtime',0),
                 helper_runs=svc.get('slices',0),service_start=svc['start_ns'],service_stop=svc['stop_ns'],
                 cpu=0,switches=0,migrations=0)
    for name in reader.ROLE:
        for key in ('cpu','switches','migrations'):
            metrics[name+'_'+key]=total=sum(r[name+'_'+key] for r in live)
            metrics[key]+=total
    for key in ('eligible','contended','eligible_ms','delayed'):
        metrics[key]=sum(v[key] for v in ch)
    for i in range(2):
        metrics[f'M{i}_done']=sum(int(r[f'm{i}_end']>0) for r in live)
        metrics[f'M{i}_max_gap']=max(s[f'm{i}_gap'] for s in live)
        metrics[f'R{i}_done']=len(live)
        metrics[f'R{i}_iters']=len(live)*(c['work']*c['window']//100 if i and c['window'] else c['work'])
    metrics['M_max_gap']=max(metrics['M0_max_gap'],metrics['M1_max_gap'])
    metrics['M_iters']=(metrics['M0_done']+metrics['M1_done'])*c['bg']
    groups=dict(wait=[s['h_return']-s['h_try'] for s in live])
    for i in range(2):
        pre=f'r{i}_'
        for name,key in (('compute','cpu'),('gap','gap'),('off','maxoff')):
            groups[f'R{i}_{name}']=[s[pre+key] for s in live]
        groups[f'R{i}_work_wall']=[s[pre+'end']-s[pre+'go'] for s in live]
        if metrics[f'M{i}_done']:
            groups[f'M{i}_finish']=[s[f'm{i}_end']-s['m_go'] for s in live]
    groups.update({k:[v[k] for v in ch] for k in ('window_ns','observed_gap','overlap','tail','post')})
    metrics['negative_post']=sum(v<0 for v in groups['post'])
    return m,raw,c,p,a,metrics,groups


def extract(d,job=None,strict=True):
    d=Path(d)
    if job:
        verify(d,job)
    identity=read(d/'identity.json')
    m,raw,c,p,a,metrics,groups=dict(mutex=timing,reader=shared,stream=stream.analyze)[identity['test']](d)
    if strict:
        require(m['flavor']=='measure' and not p['trace'] and 'KA_METER ' in raw,'wrong image')
    g=clocks(raw) if (strict or 'P63CLOCK' in raw) else None
    cells={k:{**quantiles(v),'precise':g is not None and min(v)//100>g} for k,v in groups.items()}
    if m['test']=='stream':
        require(all(metrics[r+'_done']>0 for r in 'LXY') and (not c['pause'] or metrics['H_done'])
                and (not c['bg'] or metrics['M_done']), 'no progress')
    else:
        require(not any(e['n']!=c['n'] for e in cells.values()), 'wrong endpoint n')
    if m['mode']!='K0':
        pi=single(raw,'MUTEX_PI_TOTAL')
        a.update({'mutex_'+k:v for k,v in pi.items()})
    meter=single(raw,'KA_METER') if 'KA_METER ' in raw else {}
    hashes=identity['sha256']
    start,end=read(d/'result.json')['start_mono_ns'],read(d/'result.json')['end_mono_ns']
    return dict(meta=m,params=c,policy=p,actions=dict(a),metrics=metrics,cells=cells,G=g,
                meter=meter,loader=next(v for f,v in hashes.items() if f.endswith('/scx_lockcoop')),
                host_boot=identity['host_boot'],start=start,end=end,elapsed_ns=end-start)


if __name__=='__main__':
    import json
    for path in sys.argv[1:]:
        r=extract(path,strict=False)
        k='ordinary_wait' if r['meta']['test']=='stream' else 'wait'
        print(Path(path).name, r['G'],r['cells'][k])
