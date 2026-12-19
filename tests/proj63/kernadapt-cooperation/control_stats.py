#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare precommitted strategies at the workload level. Never pool different jobs."""
from pathlib import Path
import argparse

# Import this lab's stats before guest.py exposes latency16's homonymous module.
from stats import Analysis, flatten, out_csv
from control import STRATEGY, Controller, job, read, require, ka
from recount import boot as second_boot


def comparisons(record):
    values=flatten(record)
    # No attached observer on default. Normalize *actual* action counts only.
    # Keep missing probe counters absent from the strategy-level table. Raw
    # measurement.json still contains every available scheduler counter.
    v={k:value for k,value in values.items() if not k.startswith('a.')}
    for k in ['write','nest_dsq','total_ns','debited_ns','cancel','restore','restored_ns','retry_rt',
              'deny','peer_grants','peer_denies','peer_ns']:
        v['a.'+k]=values.get('a.'+k,0)
    return v


def flags(verdict):
    """Keep the same limits when two unchanged defaults are compared.

    A default never triggers a policy rollback. A variation can still cross the
    same measured thresholds. Expose it so a policy avoiding actions does not
    mechanically appear to remove all variation from the underlying workload.
    """
    natural=verdict.get('default_variation',[])
    reasons=verdict['reasons']
    require(not natural or (verdict['decision']=='default' and not reasons),
            'natural variation on an intervention')
    active=any(r.endswith('_regression') for r in reasons)
    require(active==verdict['regression'],'wrong intervention flag')
    variation=any(r.endswith('_regression') for r in natural)
    return dict(default_variation='|'.join(natural),natural_exceeds=int(variation),
                threshold_exceeded=int(active or variation),
                clock_warning=int(any(r.endswith('clock') for r in reasons+natural)))


def make(root,out,replay=True):
    split=(root/'resumed').is_dir()
    if split:
        from resume_control import run
        require(replay,'split evidence requires both segments to be replayed')
        ctl,after=run(root)
        segments={'initial':ctl,'resumed':after}
        memo={**ctl.memo,**after.memo}
    else:
        ctl=Controller(root,True)
        if replay:
            ctl.run()
        segments={None:ctl}
        memo=read(root/'summary.json')
    report=Analysis()
    tab={}
    decisions=[]
    timing=[]
    spans=[]
    tallies=[]
    second=0
    for c in ctl.plan['batches']:
        key=c['key']
        segment=('initial' if key in ctl.memo else 'resumed') if split else None
        source=segments[segment]
        base=source.root/key
        path=base.relative_to(root).as_posix()
        tag=dict(segment=segment,host=source.plan['host']) if split else {}
        name=c['name']
        phase=c['phase']
        idx=c['block']
        cycle=memo[key]
        features=read(base/'observe/signals.json')
        plans=read(base/'committed.json')
        mark=read(base/'assessed.json')
        require(plans['mono_ns'] < mark['mono_ns'],'late decision')
        boot_ns={}
        for label in ['observe',*c['order'],'confirm']:
            d=base/label
            sample=read(d/'measurement.json')
            serial=sample['meta']['serial']
            boot_ns[label]=(sample['start'],sample['end'])
            require(sample['end']-sample['start']==sample['elapsed_ns'],'boot duration changed')
            actual='K1' if label=='observe' else read(d/'decision.json')['guest_profile']
            if replay:
                second+=second_boot(d/'boot',sample,job(name,actual,label in ('observe','confirm')))
            signals=read(d/'signals.json')
            timing.append(dict(**tag,path=path,scene=name,phase=phase,block=idx,arm=label,chosen=actual,
              serial=serial,wall=sample['elapsed_ns'],host_cpu_ns=sample['meta']['host_cpu_ns'],
              **sample['meter'],**signals))
            if label not in STRATEGY:
                continue
            require(plans['mono_ns']<sample['start']<sample['end']<mark['mono_ns'],'predecision')
            pos=c['order'].index(label)+1
            meta=dict(**tag,scene=name,phase=phase,block=idx,pos=pos,arm=label,path=path+'/'+label,
                      chosen=actual,serial=serial,kernel=sample['meta']['kernel'])
            v=comparisons(sample)
            tab[name,phase,idx,label]=sample,v
            report.boots.append({**meta,**v})
            for k,y in sample['cells'].items():
                report.times.append({**meta,'endpoint':k,'G':sample['G'],**y})
            a=sample['actions']
            m=sample['metrics']
            verdict=cycle['verdicts'][label]
            config=read(d/'decision.json')
            decisions.append({**meta,'strategy':STRATEGY[label],'reason':config['rationale'],
                'basis_serial':cycle['sample'],'recommended_next':verdict['next'],
                'applied_next':cycle['next'] if label=='C' else '',
                'confirmation_ns':cycle['confirmation_ns'] if label=='C' else '',
                'verdict':verdict['decision'],'regression':int(verdict['regression']),
                'reasons':'|'.join(verdict['reasons']),**flags(verdict),
                'profile_ns':cycle['profile_ns'] if label=='C' else 0,
                'decode_ns':cycle['decode_ns'] if label=='C' else 0,
                'decision_and_guard_ns':cycle['decision_and_guard_ns'] if label=='C' else 0,
                'activation_ns':sum(sample['meter'].values())+m.get('service_start',0)+m.get('service_stop',0),
                'wall_ns':sample['elapsed_ns'],'service':m.get('service',0),'jobs':m.get('jobs',0),
                'service_cpu':m.get('helper_cpu',0),'lockcoop':int(sample['meta']['mode']!='K0'),
                'unused_service':int(actual=='L' and not m['jobs']),
                'writes':a.get('write',0),'placements':a.get('nest_dsq',0),'peer':a.get('peer_grants',0),
                **{'effect.'+k:x for k,x in verdict['effects'].items()}})
        require(read(base/'C/profile.json')['signals']==features,'observation mismatch')
        # Common experimental cost, including A and B. It is never charged only to C.
        opened=boot_ns['observe'][0]
        closed=read(base/'closed.json')['mono_ns']
        full=closed-opened
        guests=sum(stop-start for start,stop in boot_ns.values())
        pre=cycle['profile_ns']+cycle['decode_ns']+cycle['decision_and_guard_ns']
        require(len(boot_ns)==5 and closed>boot_ns['confirm'][1] and full>=guests
                and plans['mono_ns']-opened==pre,'inconsistent control cycle')
        spans.append(dict(**tag,path=path,scene=name,phase=phase,block=idx,order=c['order'],
                          start_ns=opened,closed_ns=closed,whole_ns=full,guests_ns=guests,
                          outside_guests_ns=full-guests,before_targets_ns=pre,
                          decision_and_guard_ns=cycle['decision_and_guard_ns'],
                          confirmation_ns=cycle['confirmation_ns']))
    for segment,source in segments.items():
        n={None:12,'initial':9,'resumed':3}[segment]
        for name in ctl.plan['names']:
            label=segment+'/'+name if split else name
            report.manifest[label]=dict(plan=source.protocol,artifacts=source.plan['artifacts'],
                 host_boot=source.plan['host'],prior=source.plan['pilot'],qual=source.plan['qa'])
            report.one_scene(name,dict(arms=list(STRATEGY),pairs=['A/B','A/C','B/C']),tab,segment=segment)
            for arm in STRATEGY:
                rows=[r for r in decisions if r['scene']==name and r['phase']=='blocks' and r['arm']==arm
                      and r.get('segment')==segment]
                require(len(rows)==n,'wrong workload count')
                totals={k:sum(r[k] for r in rows) for k in
                        ('service','jobs','unused_service','service_cpu','lockcoop','regression','writes',
                         'threshold_exceeded','natural_exceeds','clock_warning',
                         'placements','peer','profile_ns','decode_ns','decision_and_guard_ns',
                         'activation_ns','wall_ns')}
                q=dict(scene=name,arm=arm,n=len(rows),**totals)
                if split:
                    q['segment']=segment
                q.update({'selected_'+k:sum(r['chosen']==k for r in rows) for k in ka.OPS})
                q.update({'result_'+k:sum(r['verdict']==k for r in rows) for k in ('default','rollback','keep')})
                q.update({'actual_'+k:sum(r['applied_next']==k for r in rows) for k in ka.OPS})
                q['charged_ns']=sum(q[k] for k in ('profile_ns','decode_ns','decision_and_guard_ns','wall_ns'))
                # Confirmation belongs to the next independent boot, only for C.
                q['confirmation_ns']=''
                if arm=='C':
                    q['confirmation_ns']=sum(r['confirmation_ns'] for r in rows)
                    require(q['confirmation_ns']==sum(r['wall'] for r in timing
                            if r['scene']==name and r['phase']=='blocks' and r['arm']=='confirm'
                            and r.get('segment')==segment)>0,
                            'confirmation durations do not reconcile')
                tallies.append(q)
    report.export(out)
    out_csv(out/'cycles.csv',spans,['scene','phase','block','order','path'])
    out_csv(out/'decisions.csv',decisions,['scene','phase','block','pos','arm','chosen','verdict','applied_next'])
    if split:
        out_csv(out/'segment-tallies.csv',tallies,['scene','segment','arm','n'])
        # Only event counts can be added across the two host boots.
        totals=[]
        for name in ctl.plan['names']:
            for arm in STRATEGY:
                a,b=[q for q in tallies if q['scene']==name and q['arm']==arm]
                counts={k:a[k]+b[k] for k in a if k not in
                        ('scene','segment','arm','service_cpu') and not k.endswith('_ns')}
                totals.append(dict(scene=name,arm=arm,**counts))
        tallies=totals
    out_csv(out/'tallies.csv',tallies,['scene','arm','n'])
    out_csv(out/'signals.csv',timing,['scene','phase','block','arm','chosen'])
    if replay:
        print('Independent binary recount',len(timing),'observations, runs and confirmations,',second,'requests')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--ledger-only',action='store_true')
    arg=p.parse_args()
    make(arg.root,arg.output,not arg.ledger_only)
