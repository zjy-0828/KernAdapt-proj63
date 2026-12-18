#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Translate validated immutable guest records into numeric KernAdapt signals."""
import sys
from statistics import mean
from pathlib import Path
from guest import HERE, ROOT
from receipt import read, require
from raw import decode, records, SAMPLE
import reader
import stream

sys.path.insert(0,str(ROOT/'src/agent'))
import lock_batch as ka


def observe(directory,r):
    d=Path(directory)
    raw=(d/'serial.log').read_text()
    actors=records(raw,'KA_ACTOR')
    people={u['role']:u for u in actors}
    m,a,c=r['metrics'],r['actions'],r['params']
    t=r['cells'].get('wait') or r['cells']['ordinary_wait']
    n=m['requests']
    obs=n
    fifo=sum(q['role'].startswith('M') and q['normal']<100 for q in actors)
    background=sum(v for k,v in m.items() if k.startswith('M') and k.endswith('_done'))
    busy=sum(v for k,v in m.items() if k.startswith('M') and k.endswith('_cpu'))
    signals=dict.fromkeys(ka.SIGNALS,0)
    signals.update(requests=n,blocked_fraction=m['blocked']/n,lock_wait=t['p95'],
        wait_mean_ns=t['mean'],wait_p50_ns=t['p50'],wait_p99_ns=t['p99'],wait_precise=int(t['precise']),
        ordinary_blocks=m['ordinary_blocked'],pi_up=m['pi_up'],fifo_competitors=fifo,
        background_jobs=background,background_cpu_ns=busy,background_max_gap_ns=m['M_max_gap'],
        available_cpus=len(r['meta']['pin']),grants=a.get('write',0)+a.get('peer_grants',0),
        grant_ns=a.get('total_ns',0)+a.get('peer_ns',0),denied=a.get('deny',0)+a.get('peer_denies',0),
        helper_jobs=m.get('jobs',0),helper_cpu_ns=m.get('helper_cpu',0))
    if 'dual' in m:
        rows=decode(d,raw,'readers',reader.FIELDS)[c['warm']:]
        start=rows[0]['r0_held']
        end=max(rows[-1][k] for k in ('h_drop','r0_dropped','r1_dropped','m0_end','m1_end'))
        obs=n*2
        # CPU5 is reserved only in this dedicated diskless six-CPU fixture.
        free=int(all(q['cpu']!=5 for q in actors) and m['service']==0)
        signals.update(dual_fraction=m['dual']/n,delayed_fraction=m['delayed']/n,
            eligible_fraction=m['eligible']/n,passive_fraction=a.get('peer_passive',0)/(n+c['warm']),
            peer_cpu_ms=mean(v[f"r{1-v['h_guard']}_cpu"] for v in rows)/1e6,
            reserved_cpus=free)
    elif 'ordinary_rate' in m:
        _,_,w,tab,req=stream.stream_records(d,r['meta'],raw,c)
        start,end=w['begin'],w['end']
        arrivals=[v for v in req if v['request']<end]
        ordinary=[v for v in arrivals if v['role']!='H']
        transitions=[(x,y) for x,y in zip(arrivals,arrivals[1:]) if y['role']!='H' and y['sleeps']]
        count=max(1,len(transitions))
        signals.update(ordinary_waiters=len({x['tid'] for x in ordinary if x['sleeps']}),
            allowed_anchor=sum(bool(1<<x['end_cpu'] & people[y['role']]['mask']) for x,y in transitions)/count,
            handoff_distance=sum(x['end_cpu']!=y['cpu'] for x,y in transitions)/count,
            owner_cpu_ms=mean(x['runtime'] for x in ordinary)/1e6)
    else:
        rows=decode(d,raw,'samples',SAMPLE)[c['warm']:]
        start=rows[0]['l_held']
        end=max(rows[-1][k] for k in ('m_end','x_drop','x_b_drop','l_drop','h_return'))
        anchor=people['L']['cpu']
        signals.update(ordinary_waiters=int(any(x['x_sleep'] for x in rows)),
            allowed_anchor=sum(bool(1<<anchor & x['x_wake_mask']) for x in rows)/n,
            handoff_distance=sum(x['x_got_cpu']!=anchor for x in rows)/n,
            owner_preempt_score=m['preempted']/n,owner_cpu_ms=m['L_cpu']/n/1e6)
    seconds=(end-start)/1e9
    signals.update(seconds=seconds,blocked_hz=m['blocked']/seconds,observations=obs,
        ext_fraction=m['ext_at_get']/obs,rt_fraction=m['rt_at_get']/obs,
        hot_lock_fanin=signals['ordinary_waiters'],owner_boost_risk=int(bool(background)),
        proof=(a.get('original',0)+a.get('bridge',0))/max(1,a.get('slow',0)))
    return ka.build_profile(signals,r['meta']['serial'])


def passive(directory,r,qa_sha):
    require(r['meta']['mode']=='K1' and not r['policy']['trace'] and not r['metrics'].get('service'),
            'not a passive calibration')
    profile=observe(directory,r)
    raw=(Path(directory)/'serial.log').read_text()
    clean='KA_CLEAN state=disabled seq=1' in raw and 'KA_POST KA_SANITY' in raw
    require(clean,'no clean handoff')
    return ka.state_ledger.lock_guest_ledger(r['meta'],clean,'ok',qa_sha),profile


if __name__=='__main__':
    from metrics import extract
    root=Path(sys.argv[1])
    data=read(root/'summary.json')
    training=ka.calibrate(data)
    print('Earlier pilot support',training['support'])
    for tag,job in read(root/'plan.json').items():
        if job['mode']!='K1':
            continue
        r=extract(root/tag,job)
        require(r==data[tag],'pilot mismatch')
        p=observe(root/tag,r)
        s=p['signals']
        print(tag,ka.select(s,training['support']),*[round(s[k],2) for k in
           ('owner_cpu_ms','peer_cpu_ms','hot_lock_fanin','allowed_anchor','proof','delayed_fraction')])
