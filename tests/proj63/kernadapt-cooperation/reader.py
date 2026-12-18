#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Replay guard witnesses, dispatch eligibility, overlap, work and service lifetime."""
from collections import Counter
from pathlib import Path
import sys
from raw import single, records, require, load, decode, ordered
from stream import work
from actions import config

ROLE = ('R0','R1','Z','W','M0','M1')
FIELDS = """index warm h_try observed h_guard h_cpu count sig h_return h_drop h_rc allow
m_go m0_start m0_end m0_work m0_gap m1_start m1_end m1_work m1_gap m0_queue m1_queue h_owner""".split()
PART = """held go begin end dropped work gap cpu tid guard_owner depth class prio on_cpu on_rq
pi19 pi49 restore off back preempt maxoff""".split()
FIELDS += [f'r{i}_{k}' for i in range(3) for k in PART]
FIELDS += [f'{name}_{k}' for name in ROLE for k in ('cpu','switches','migrations')]


def replay(d,meta,raw,cfg):
    obj=single(raw,'KA_READERS',('public','sem','bank','g0','g1'))
    svc=single(raw,'KA_SERVICE')
    roles={r['role']:r for r in records(raw,'KA_ACTOR')}
    rows=decode(d,raw,'readers',FIELDS)
    flag=cfg['flag']
    typed=cfg['kind']==9
    fifo,early,signal,anon,assist=[bool(flag & (1<<j)) for j in range(5)]
    kill=signal and not typed
    ordinary=1 if meta['mode']=='K0' else 2
    require(obj['type']==('typed' if typed else 'rwsem') and obj['public']==obj['sem']
            and len({obj['sem'],obj['bank'],obj['g0'],obj['g1']})==4, 'reader scope')
    require(svc['configured']==obj['service']==assist and svc['clean']==1 and
            bool(svc['start_ns'])==bool(svc['stop_ns'])==assist and
            0<=svc['jobs']<=len(rows)*assist,'service')
    if 'KA_SERVICE_CPU ' in raw:
        service=single(raw,'KA_SERVICE_CPU')
        require(bool(service['tid'])==bool(service['slices'])==bool(service['runtime']) and
                (not svc['jobs'] or service['runtime']>0) and
                (assist or not service['slices']), 'service CPU accounting')
        svc.update(service)
    require(len(rows)==cfg['warm']+cfg['n'], 'reader rounds')
    present=['R0','R1','W']+(['Z'] if anon else [])+[
        f'M{i}' for i in range(2) if cfg['bg'] and cfg['mask'] & (2<<i)]
    require(set(roles)==set(present) and len({x['tid'] for x in roles.values()})==len(roles), 'reader roles')
    for name,q in roles.items():
        prio=(19 if name=='W' else 14 if name=='M0' and kill else 59 if name.startswith('M') and fifo else 120)
        require(q['normal']==prio and q['class']==(3 if prio<100 else ordinary) and q['birth']
                and q['cpu']==dict(R0=1,R1=2,Z=4,W=3,M0=1,M1=2)[name], 'reader actor')
    last=0
    for i,s in enumerate(rows):
        require(s['index']==i and s['warm']==(i<cfg['warm']) and s['r0_held']>last,'reader index')
        require(s['h_guard'] in (0,1) and s['count']==2+anon-early and s['h_owner']==1,'gate snapshot')
        ordered(s,'r0_held r1_held m_go h_try observed allow')
        if signal:
            ordered(s,'observed sig h_return')
        if kill:
            ordered(s,'sig h_return allow')
            require(s['h_rc']==4 and not s['h_drop'] and not s['h_cpu'],'cancel')
        else:
            ordered(s,'allow h_return h_drop')
            require(not s['h_rc'],'writer acquisition')
        for j in range(2+anon):
            q={k:s[f'r{j}_{k}'] for k in PART}
            ordered(q,'held go begin end dropped')
            count=cfg['work']*cfg['window']//100 if j==1 and cfg['window'] else cfg['work']
            require(q['work']==work(count) and q['gap'] and q['cpu'],'reader work')
            if not kill:
                require(q['end']<=s['h_return'],'reader overlapped writer')
            if j==2:
                require(not (q['tid'] or q['guard_owner'] or q['pi19'] or q['pi49'] or
                             q['depth']) and q['prio']==120, 'anonymous intervention')
                continue
            require(q['tid']==q['guard_owner']==roles[ROLE[j]]['tid'] and q['depth']==1,
                    'registration')
            if early and j==1:
                require(q['dropped']<s['h_try'] and not q['pi19'] and not q['pi49'],'early exit')
                continue
            if s['h_guard']==j:
                require(q['class']==3 and q['prio']==19 and s['h_try']<=q['pi19']<=s['observed'],
                        'real primary PI')
            elif not assist:
                require(q['class']==ordinary and q['prio']==120, 'ordinary peer')
            if not assist:
                require(not q['pi49'], 'unexpected additional helper')
            if q['pi19'] or q['pi49']:
                require(max(q['pi19'],q['pi49'])<=q['restore']<=q['dropped'], 'donation withdrawal')
        for j in range(2):
            if f'M{j}' in present:
                ordered(s,f'm_go m{j}_start m{j}_end')
                require(s[f'm{j}_work']==work(cfg['bg']) and s[f'm{j}_gap'],'background')
        last=max(s['h_drop'],s['h_return'],s['m0_end'],s['m1_end'],*(s[f'r{x}_dropped'] for x in range(3)))
    return obj,svc,roles,rows


def characterize(s):
    peer=1-s['h_guard']
    pre=f'r{peer}_'
    # Conservative, measured overlap after the work gate. Excludes initial setup,
    # any real donation to the peer, and time beyond either reader's last work.
    end=min(s['r0_end'],s['r1_end'],s['h_return'],s[pre+'pi19'] or 1<<62,s[pre+'pi49'] or 1<<62)
    duration=max(0,end-s['allow'])
    eligible=s['count']==2 and s[pre+'class']==2 and s[pre+'prio']==120 and s[pre+'on_rq']==1
    busy=s[f'm{peer}_queue']==1 and s[f'm{peer}_end']>s['allow']
    off=max(0,min(end,s[pre+'back'])-max(s['allow'],s[pre+'off']))
    return dict(eligible=int(eligible),contended=int(eligible and busy),
                window_ns=duration,eligible_ms=int(eligible and busy and duration>=2_000_000),
                delayed=int(eligible and busy and duration>=2_000_000 and off>=100_000),
                observed_gap=off,
                overlap=max(0,min(s['r0_end'],s['r1_end'])-max(s['r0_begin'],s['r1_begin'])),
                tail=s['h_return']-max(s[f'r{i}_end'] for i in range(3)),
                post=s['h_return']-max(s[f'r{i}_dropped'] for i in range(3)))


def verify_peer(raw,c,p,a,obj,roles,rows):
    if 'KA_PEER_TOTAL ' not in raw:
        require('KA_PEER ' not in raw,'unbound peer trace')
        return
    z=single(raw,'KA_PEER_TOTAL',('sem',))
    require(z['sem']==obj['sem'] and not z['invalid'] and not z['lost'] and
            not obj['service'] and not a['write'] and not a['nest_dsq'],'bad peer profile')
    calls=0 if c['kind']==8 and c['flag']&4 else len(rows)
    expect=0 if c['flag']&(2|8) else calls
    require(z['calls']==calls and z['armed']==expect and z['ineligible']==calls-expect and
            z['candidates']==z['grants']+z['denies']+z['passive']<=expect,'eligibility')
    require(z['passive']==(0 if p['slice'] else z['candidates']) and
            z['ns']==p['grant']*z['grants'] and z['denies']==sum(a[k] for k in
              ('deny_task','deny_lock','deny_group')), 'peer service budget')
    if not c['bg']:
        require(not z['candidates'], 'no competing thread')
    a.update({'peer_'+k:v for k,v in z.items() if k!='sem'})
    if not p['trace']:
        require('KA_PEER ' not in raw,'trace in measurement')
        return
    events=records(raw,'KA_PEER',('sem','primary_guard','peer_guard'))
    require(len(events)==len({e['epoch'] for e in events})==z['candidates'],'duplicate / lost')
    require(Counter(e['action'] for e in events)==Counter({0:z['passive'],1:z['denies'],2:z['grants']}),
            'reader counters')
    for e in events:
        require(1<=e['epoch']<=len(rows),'writer epoch')
        s=rows[e['epoch']-1]
        j=s['h_guard']
        k=1-j
        for key,role in [('writer','W'),('primary',f'R{j}'),('peer',f'R{k}')]:
            require(e[key]==roles[role]['tid'] and e[key+'_birth']==roles[role]['birth'],'identity')
        require(e['sem']==obj['sem'] and e['primary_guard']==obj[f'g{j}'] and
                e['peer_guard']==obj[f'g{k}'] and e['cpu']==roles[f'R{k}']['cpu'] and
                e['queued']>0 and e['peer_prio']==s[f'r{k}_prio']==120 and
                e['primary_prio']==s[f'r{j}_prio']==19 and s['count']==2, 'peer guard mismatch')
        require(s[f'r{j}_pi19']<=e['ns']<=e['end']<=min(s[f'r{j}_end'],s[f'r{k}_end'],s['h_return'])
                and (not s[f'r{k}_pi19'] or e['end']<=s[f'r{k}_pi19']), 'expired service window')
        require(0<e['before']<=5000000 and e['after']-e['before']==(p['grant'] if e['action']==2 else 0)
                and e['tokens']<=p['task_pct']*1000000, 'peer budget')
        require(f'M{k}' in roles and e['ns']<s[f'm{k}_end'], 'no actual competing client')
        if 'load_tid' in e:
            load=roles[f'M{k}']
            require(load['normal']==120 and e['load_tid']==load['tid'] and e['load_birth']==load['birth']
                    and load['cpu']==e['cpu'] and e['end']<s[f'm{k}_start'], 'background generation')


def analyze(d):
    m,raw,c=load(d)
    p,a=config(d,raw,c)
    obj,svc,roles,rows=replay(d,m,raw,c)
    verify_peer(raw,c,p,a,obj,roles,rows)
    return m,raw,c,p,a,obj,svc,roles,rows


if __name__=='__main__':
    from statistics import median
    for folder in sys.argv[1:]:
        m,raw,c,p,a,obj,svc,roles,rows=analyze(folder)
        totals=Counter()
        for row in rows:
            totals.update(characterize(row))
        print(Path(folder).name,m['mode'],obj['type'],c['flag'],len(rows),
              *[totals[k] for k in ('eligible','contended','eligible_ms','delayed')],
              int(median(characterize(r)['window_ns'] for r in rows)/1000),
              int(median(r['h_return']-r['h_try'] for r in rows)/1000),svc['jobs'])
