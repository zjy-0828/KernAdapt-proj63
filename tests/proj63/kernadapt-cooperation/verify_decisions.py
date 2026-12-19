#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent offline checks for the holdout policy, without the live controller.

Read the frozen pilot basis and the numeric profiles recorded before each ABC.
For the fixed-work profiles, re-read the key schedulability features directly
from guest memory. Validate the decision and its exit against actual boots.
Run alongside control_stats, which additionally checks every measured endpoint.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import csv
import json
import math
import re
import struct


def verify(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def numbers(log, heading):
    line, = (s for s in log.splitlines() if s.startswith(heading+' '))
    return {k:int(n) for k,n in re.findall(r'(\w+)=(\d+)(?: |$)', line)}


def approval(prior, pilots):
    by_id = {v['meta']['serial']:v for v in pilots.values()}
    verify(len(by_id)==len(pilots)==40, 'incomplete pilot ledger')
    supported = set()
    sizes = {'K2':2,'K3':2,'K4':2,'C':4,'L':4}
    verify(set(sizes)==set(prior['support'])==set(prior['basis']), 'candidate list')
    for op,count in sizes.items():
        pairs = prior['basis'][op]
        verify(len({p['left'] for p in pairs})==len(pairs)==count, 'pilot coverage '+op)
        for p in pairs:
            left,right = (by_id[p[k]] for k in ('left','right'))
            action,m = right['actions'], left['metrics']
            useful = {
                'K2': action.get('write') and m.get('preempted'),
                'K3': action.get('nest_dsq') and not m.get('M_done'),
                'K4': action.get('write') and action.get('nest_dsq'),
                'C': action.get('peer_grants'),
                'L': right['metrics'].get('jobs'),
            }
            a,b = left['cells']['wait'],right['cells']['wait']
            faster = a['precise'] and b['precise'] and 100*b['p50'] <= 95*a['p50']
            local = right['metrics'].get('same_pct',0) >= m.get('same_pct',0)+20
            ok = bool(useful[op]) and (op=='K3' or faster) and (op not in ('K3','K4') or local)
            verify(bool(useful[op])==p['received'] and ok==p['supported'], 'pilot ruling '+op)
            if ok:
                supported.add(op)
    verify(prior['support']=={k:k in supported for k in sizes}, 'pilot support')
    return supported


def observed(boot, measurement, s):
    meta=measurement['meta']
    verify(meta['mode']=='K1' and digest(boot/'serial.log')==meta['serial'], 'profile identity')
    raw=(boot/'serial.log').read_text()
    actions=numbers(raw,'KA_ACTION')
    verify(not any(actions[k] for k in ('write','deny','nest_dsq','proof_err','lost')), 'active profile')
    verify(all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in s.values()), 'profile type')
    if meta['test']=='stream':
        end,=map(int,re.findall(r'KA_WINDOW begin=\d+ end=(\d+)',raw))
        waiting=jobs=0
        for role in ('l','x','y'):
            requests=struct.iter_unpack('<29Q',(boot/('s'+role+'.bin')).read_bytes())
            waiting+=any(r[1]<end and r[24]>0 for r in requests)
        if (boot/'sm.bin').exists():
            jobs=sum(r[1]<=end for r in struct.iter_unpack('<4Q',(boot/'sm.bin').read_bytes()))
        verify(waiting==s['ordinary_waiters'] and jobs==s['background_jobs'], 'continuous profile guard')
        return
    reader=meta['test']=='reader'
    size,filename=(108,'readers.bin') if reader else (71,'samples.bin')
    records=list(struct.iter_unpack(f'<{size}Q',(boot/filename).read_bytes()))
    rows=[r for r in records if not r[1]]
    n=len(rows)
    verify(n==s['requests'] and len(records)==n+measurement['params']['warm'], 'observed iterations')
    actor=re.findall(r'KA_ACTOR role=(\w+).*?normal=(\d+).*?cpu=(\d+)',raw)
    fixed={'blocked_fraction':1,'fifo_competitors':sum(k.startswith('M') and int(p)<100 for k,p,_ in actor),
           'wait_precise':int(measurement['cells']['wait']['precise'])}
    if reader:
        valid=delayed=cpu=0
        for r in rows:
            i=1-r[4]
            verify(i in (0,1), 'unregistered guard')
            peer=r[24+22*i:46+22*i]
            cpu+=peer[7]
            if r[6]!=2 or peer[11:13]!=(2,120) or peer[14]!=1:
                continue
            valid+=1
            start=r[11]
            finish=min(x for x in [r[8],r[27],r[49],peer[15],peer[16]] if x)
            if r[21+i] and r[14+4*i]>start and finish-start>=2_000_000:
                delayed+=min(peer[19],finish)-max(start,peer[18])>=100_000
        counts=numbers(raw,'KA_PEER_TOTAL')
        verify(not counts['grants'] and not counts['denies'], 'not passive')
        fixed.update(dual_fraction=sum(r[6]==2 for r in rows)/n,eligible_fraction=valid/n,
                     delayed_fraction=delayed/n,peer_cpu_ms=cpu/n/1e6,
                     reserved_cpus=int(all(int(c)!=5 for _,_,c in actor)),
                     passive_fraction=counts['passive']/len(records))
    else:
        anchor,=(int(c) for k,_,c in actor if k=='L')
        fixed.update(ordinary_waiters=int(any(r[11] for r in rows)),ordinary_blocks=n,
                     owner_preempt_score=sum(bool(r[47]) and r[48]<r[37] for r in rows)/n,
                     owner_cpu_ms=sum(r[56] for r in rows)/n/1e6,ext_fraction=sum(r[33]==2 for r in rows)/n,
                     allowed_anchor=sum(bool(r[16] & (1<<anchor)) for r in rows)/n,
                     handoff_distance=sum(r[40]!=anchor for r in rows)/n,
                     proof=(actions['original']+actions['bridge'])/max(1,actions['slow']),
                     background_jobs=sum(bool(r[49]) for r in rows))
    for k,v in fixed.items():
        verify(math.isclose(v,s[k],rel_tol=1e-12), f'{boot} observation {k} {v} != {s[k]}')


def candidate(s, permitted):
    passive=not any(s[k] for k in ('helper_jobs','denied','grants'))
    enough=s['available_cpus']==6 and s['requests']>=32 and s['blocked_fraction']>=.25
    if not (enough and passive):
        return 'K0'
    if s['dual_fraction']:
        window=(s['wait_precise'] and s['dual_fraction']>=.99 and
                s['eligible_fraction']>=.95 and s['delayed_fraction']>=.65)
        match=[('L',window and s['reserved_cpus']==1 and s['fifo_competitors']==2),
               ('C',window and s['fifo_competitors']==0 and s['passive_fraction']>=.70 and
                19<=s['peer_cpu_ms']<=23.5)]
    else:
        bg=s['background_jobs']
        if min(s['proof'],s['ext_fraction'])<.5 or (bg and s['ordinary_waiters']>1):
            return 'K0'
        holder=(s['wait_precise'] and s['ordinary_waiters']==1 and s['owner_preempt_score']>=.7
                and 19.5<=s['owner_cpu_ms']<=23.5)
        anchor=(s['allowed_anchor']>=.75 and s['handoff_distance']>=.5 and s['ordinary_blocks']>=32)
        match=[('K4',holder and anchor),('K2',holder),('K3',anchor and not bg)]
    return next((k for k,ok in match if ok and k in permitted),'K0')


def outcome(a, current, op):
    """Independently restate the exit conditions using ratios, not percentages."""
    left,right=a['metrics'],current['metrics']
    la,ra=a['cells'],current['cells']
    actions=current['actions']
    problems=[]
    if 'ordinary_rate' in left:
        for name in ('ordinary_rate','M_rate'):
            if left.get(name) and right[name]<.95*left[name]:
                problems.append(name+'_regression')
        improved=right['ordinary_rate']>=1.05*left['ordinary_rate']
    else:
        for k in ['wait']+[x for x in la if x.endswith('_finish')]:
            bounds={'p50':110,'p95':110,'p99':120} if k=='wait' else {'p50':125}
            for stat,limit in bounds.items():
                if la[k][stat]>0 and 100*ra[k][stat]>limit*la[k][stat]:
                    problems.append(('wait_'+stat if k=='wait' else k)+'_regression')
            if not (la[k]['precise'] and ra[k]['precise']):
                problems.append('clock' if k=='wait' else k+'_clock')
        improved=la['wait']['p50']>0 and 100*ra['wait']['p50']<=95*la['wait']['p50']
    if op=='K0':
        return 'default','K0',[],sorted(problems)
    required={'K2':['write'],'K3':['nest_dsq'],'K4':['write','nest_dsq']}
    if any(not actions[k] for k in required.get(op,[])):
        problems.append('unused_action')
    if (op=='L' and not right['jobs']) or (op=='C' and not actions['peer_grants']):
        problems.append('no_peer_service')
    if op in ('K3','K4') and right['same_pct']<left['same_pct']+20:
        problems.append('no_locality_gain')
    if op!='K3' and not improved:
        problems.append('no_primary_gain')
    return ('rollback','K0',sorted(problems),[]) if problems else ('keep',op,[],[])


def confirm(home, op):
    m=read(home/'measurement.json')
    mode={'L':'K0','C':'K2'}.get(op,op)
    raw=(home/'boot/serial.log').read_text()
    verify(m['meta']['mode']==mode and m['meta']['serial']==digest(home/'boot/serial.log')
           and 'KA_BEGIN mode='+mode+' test=' in raw and 'KA_CLEAN state=disabled seq=' in raw
           and m['metrics'].get('service',0)==int(op=='L'), 'mode or lifecycle '+str(home))
    if mode=='K0':
        verify('KA_CLEAN state=disabled seq=0' in raw and 'LOCKCOOP_READY' not in raw and
               not m['actions'] and not any(m['meter'].values()) and m['params']['class']==1,
               'attached or charged in default')
        if op=='K0':
            verify(not m['metrics'].get('jobs') and not m['metrics'].get('helper_cpu'),'stale service')
    return m


def inspect_batch(d, permitted):
    v=d/'observe'
    source=read(v/'measurement.json')
    s=read(v/'signals.json')
    observed(v/'boot',source,s)
    proposal=candidate(s,permitted)
    expected={'A':'K0','B':'L' if s['dual_fraction'] else 'K4','C':proposal}
    commits=read(d/'committed.json')
    rulings=read(d/'assessed.json')
    prev=source['end']
    verify(prev<commits['mono_ns'] and sorted(commits['order'])==list('ABC'), 'profile time or order')
    prev=commits['mono_ns']
    goals={}
    for label in commits['order']:
        home=d/label
        verify(read(home/'profile.json')['signals']==s and
               digest(home/'decision.json')==commits['pre'][label]['decision'] and
               read(home/'decision.json')['guest_profile']==expected[label], 'sealed selection '+str(home))
        goals[label]=m=confirm(home,expected[label])
        verify(prev<m['start']<m['end']<rulings['mono_ns'],'late or overlapping execution')
        prev=m['end']
    results={}
    for label,actual in goals.items():
        status,target,issues,natural=outcome(goals['A'],actual,expected[label])
        ruling=rulings['verdicts'][label]
        verify((status,target,issues,natural)==(ruling['decision'],ruling['next'],
               sorted(ruling['reasons']),sorted(ruling.get('default_variation',[]))),
               'review decision differs '+str(d/label))
        verify(ruling['regression']==any(i.endswith('_regression') for i in issues),
               'regression count differs')
        results[label]=(status,target,issues)
    status,target,issues=results['C']
    proof=confirm(d/'confirm',target)
    seal=read(d/'closed.json')
    verify(rulings['mono_ns']<proof['start']<proof['end']<seal['mono_ns']
           and target==seal['op']==rulings['apply']
           and seal['measurement']==digest(d/'confirm/measurement.json'),'unverified follow-through')
    return dict(observed=source['meta']['serial'],choice=proposal,review=status,reason='|'.join(issues),
                applied=target,confirmation=proof['meta']['serial'])


def plan_at(home):
    token=digest(home/'plan.json')
    plan=read(home/'plan.json')
    verify((home/'plan.sha256').read_text()==token+'  plan.json\n' and
           plan['training']==digest(home/'training.json'),'unsealed plan or pilot basis '+str(home))
    return plan,token


def segments(root):
    """Each host has its own monotonic clock. The schedule and inputs must not change."""
    plan,token=plan_at(root)
    cases=plan['batches']
    verify(len(cases)==98 and 'continuation' not in plan,'wrong original plan')
    suffix=root/'resumed'
    if not suffix.exists():
        return [('single',root,plan,token,cases)]
    next_plan,next_token=plan_at(suffix)
    verify(next_plan['host']!=plan['host'] and next_plan['utc']>plan['utc'] and
           next_plan==dict(plan,**{k:next_plan[k] for k in ('host','ts','utc','continuation')}),
           'incorrect continuation identity or changed experimental inputs')
    script=Path(__file__).resolve()
    wip=script.parents[3]/'evidence/proj63/2026-12-18-kernadapt-cooperation/wip'
    verify(next_plan['continuation']==dict(parent=token,first=78,prefix=digest(root/'summary.json'),
           driver=digest(script.with_name('resume_control.py')),interruption=digest(wip/'SHA256SUMS')),
           'continuation not bound to original evidence')
    verify(cases[77]['key']=='long-read/blocks/10' and cases[77]['order']=='ACB',
           'wrong resumption boundary')
    return [('initial',root,plan,token,cases[:77]),
            ('resumed',suffix,next_plan,next_token,cases[77:])]


def boot_identity(home,plan,seen,prev):
    boot=home/'boot'
    r=read(boot/'result.json')
    ident=read(boot/'identity.json')
    m=read(home/'measurement.json')
    serial=digest(boot/'serial.log')
    profile='diag' if ident['test']=='reject' else 'artifacts'
    verify(r['ok'] is True and digest(boot/'identity.json')==r['files']['identity.json']
           and serial==r['files']['serial.log']==m['meta']['serial'] and serial not in seen
           and ident['host_boot']==plan['host'] and m['meta']['pin']==plan['pin']
           and {Path(k).name:v for k,v in ident['sha256'].items()}==plan[profile],
           'foreign or duplicated boot '+str(home))
    seen.add(serial)
    start,end=r['start_mono_ns'],r['end_mono_ns']
    verify(prev<start==ident['start_mono_ns']<end and m['elapsed_ns']==end-start,
           'overlapping or inconsistent boot '+str(home))
    if profile=='artifacts':
        verify((start,end,plan['host'])==(m['start'],m['end'],m['host_boot']),
               'measurement clock mismatch '+str(home))
    return ident,end


def batch_identity(d,case,plan,token,seen,prev):
    """Bind the five ordered boots to one input and one precommitted plan."""
    committed=read(d/'committed.json')
    review=read(d/'assessed.json')
    confirmed=read(d/'confirm/committed.json')
    closed=read(d/'closed.json')
    verify(committed['order']==case['order'] and committed['sha']==digest(d/'collected.json')
           and review['commit']==digest(d/'committed.json')
           and confirmed['review']==digest(d/'assessed.json')
           and closed['commit']==digest(d/'confirm/committed.json'),'broken journal '+str(d))
    source=read(d/'observe/measurement.json')
    ledger=read(d/'observe/ledger.json')['lock_guest']
    verify(ledger['serial_sha256']==source['meta']['serial'] and ledger['qa']==plan['qa']
           and ledger['pin']==plan['pin'],'foreign profile '+str(d))
    test,parameters=plan['setups'][case['name']]
    for arm in ('observe',*case['order'],'confirm'):
        home=d/arm
        if arm=='confirm':
            verify(prev<review['mono_ns']<confirmed['mono_ns'],'late confirmation decision '+str(d))
            prev=confirmed['mono_ns']
        ident,prev=boot_identity(home,plan,seen,prev)
        opts=dict(parameters,trace=0)
        if test!='stream':
            opts.update(dict(n=128,warm=32) if arm in ('observe','confirm') else dict(n=1024,warm=256))
        if arm=='observe':
            verify(prev<read(d/'collected.json')['mono_ns']<committed['mono_ns'],'late profile '+str(d))
            prev=committed['mono_ns']
            op='K1'
        else:
            seal=confirmed['pre'] if arm=='confirm' else committed['pre'][arm]
            manifest=read(home/'manifest.json')
            op=read(home/'decision.json')['guest_profile']
            verify(manifest['protocol']==token and manifest['guest_profile']==op
                   and all(seal[k]==digest(d/'observe'/(k+'.json')) for k in ('profile','ledger'))
                   and all(ident[k]==manifest['job'][k] for k in ('mode','flavor','params','test','timeout'))
                   and seal=={k:digest(home/(k+'.json')) for k in
                                ('decision','ledger','profile','manifest','preflight')},
                   'unbound plan or job '+str(home))
            if arm=='confirm':
                verify(op==closed['op'],'different confirmation policy '+str(home))
        if op=='L':
            opts['flag']=opts.get('flag',0)|16
        args=[f'ka.{k}={v}' for k,v in sorted(opts.items())]
        mode={'L':'K0','C':'K2'}.get(op,op)
        verify(ident['test']==test and ident['mode']==mode and ident['params']==args and
               [s for s in ident['command'][-1].split() if s.startswith('ka.')]==
               ['ka.mode='+mode,'ka.test='+test,*args],'wrong input or mode '+str(home))
    verify(prev<closed['mono_ns'],'premature closure '+str(d))
    return closed['mono_ns']


def verify_all(root,pilot,output):
    training=read(root/'training.json')
    groups=segments(root)
    verify(read(root/'plan.json')['pilot']==digest(pilot/'summary.json'),'different selection basis')
    permitted=approval(training,read(pilot/'summary.json'))
    counts=Counter()
    orders=Counter()
    rows=[]
    seen=set()
    closures={root/'rejection/closed.json'}
    for segment,home,plan,token,cases in groups:
        prev=plan['ts']
        if home==root:
            rejection=root/'rejection'
            for arm in ('observe','B','confirm'):
                _,prev=boot_identity(rejection/arm,plan,seen,prev)
            end=read(rejection/'closed.json')['mono_ns']
            verify(prev<end,'incomplete rejection sequence')
            prev=end
        for case in cases:
            key=case['key']
            d=home/key
            verify(key==f"{case['name']}/{case['phase']}/{case['block']:02}",'unexpected batch key')
            prev=batch_identity(d,case,plan,token,seen,prev)
            result=inspect_batch(d,permitted)
            closures.add(d/'closed.json')
            rows.append(dict(batch=key,segment=segment,host=plan['host'],**result))
            counts[case['name'],case['phase']]+=1
            if case['phase']=='blocks':
                orders[case['name'],case['order']]+=1
    verify(len(rows)==len({r['batch'] for r in rows})==98 and len(orders)==42 and
           set(orders.values())=={2} and len(counts)==14 and
           all(n==(2 if phase=='screen' else 12) for (_,phase),n in counts.items()),
           'wrong holdout cardinality')
    verify(set(root.rglob('closed.json'))==closures and len(seen)==len(list(root.rglob('identity.json')))==493,
           'unaccounted or missing guest or batch')
    with output.open('x',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    print(len(rows),'observations,',3*len(rows),'precommitted choices and reviews,',
          len(rows),'independent confirmations match')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('root','pilot','output'):
        p.add_argument(k,type=Path)
    args=p.parse_args()
    verify_all(args.root,args.pilot,args.output)
