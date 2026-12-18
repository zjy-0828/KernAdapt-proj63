#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One completed profile guest, three sealed decisions, then actual cold boots.

The holdout table belongs to the harness. It is never an argument to select().
Use an empty directory for each new run. Never retry a failed cold boot.
"""
import argparse
import itertools
import os
from pathlib import Path
import time
from datetime import datetime,timezone

from features import ka, observe, passive
from formal import artifacts
from guest import ROOT, HERE, CPUS, command, execute
from metrics import extract
from receipt import read, check, require, sha, one
from suite import spec,verify,lane

OBSERVATION = dict(n=128,warm=32)
TARGET = dict(n=1024,warm=256)
SETUPS = {
    'residual':('mutex',dict(kind=3,work=25950000,bg=5000000,hot=4096,trylock=1,grant=3500)),
    'handoff':('mutex',dict(kind=5,work=4800000,bg=0,hot=8192)),
    'short':('mutex',dict(kind=1,work=5100000,bg=4800000,hot=1024)),
    'clients':('stream',dict(kind=7,work=3400000,bg=1100000,hot=2048,window=30,pause=17,flag=32768)),
    'long-read':('reader',dict(kind=8,work=27900000,bg=5300000,window=93,grant=3500)),
    'fifo-read':('reader',dict(kind=9,work=4800000,bg=7100000,window=92,grant=3500,flag=1)),
    'idle-read':('reader',dict(kind=9,work=3150000,bg=0,window=89,grant=3500)),
}
STRATEGY = {'A':'off','B':'always','C':'adaptive'}
REJECTION = spec('reject','K4',{},'diag')
write=ka.state_ledger.write_json
PRE=('ledger','profile','decision','manifest','preflight')
POST=('status','postflight','critic','provenance')


def job(name,op,short=False):
    test,p=SETUPS[name]
    count={} if test=='stream' else OBSERVATION if short else TARGET
    return spec(test,op,{**p,**count,'trace':0},'measure',180)


def batches(names):
    # Two non-pooled screens, then every permutation twice per workload.
    perms=[''.join(x) for x in itertools.permutations('ABC')]
    for index in range(14):
        ordered=names[index%len(names):]+names[:index%len(names)]
        for name in ordered:
            phase,i=('screen',index+1) if index<2 else ('blocks',index-1)
            order=('ABC','CBA')[index] if index<2 else perms[(index-2+names.index(name))%6]
            yield dict(key=f'{name}/{phase}/{i:02}',order=order,name=name,phase=phase,block=i)


def frozen_code():
    scripts=[HERE/(name+'.py') for name in ('control','features','actions','guest','metrics','receipt',
             'formal','reader','stream','raw','suite','pilot')]
    scripts += [ROOT/'src/agent'/(name+'.py') for name in
                ('agent_runtime','critic','lock_batch','profile_builder','provenance','runtime_guard',
                 'scx_executor','skill_curator','state_ledger','llm_policy_agent','global_memory')]
    scripts += [ka.LEGACY,ka.CARDS,HERE/'control-protocol.md',HERE.parent/'latency16/independent.py',
                HERE.parent/'latency16/boot.py']
    return {p.relative_to(ROOT).as_posix():sha(p) for p in scripts}


def prepare(root,qa,pilot,names):
    require(not root.exists() and names and len(names)==len(set(names)),'new control directory required')
    from suite import run_diagnostics
    from pilot import pilot as replay_pilot, tests
    require(SETUPS[names[0]][0]=='mutex','start with a mutex for the negative control')
    def signature(settings):
        opts={k:v for k,v in (x.split('=') for x in settings['params'])
              if k not in ('ka.n','ka.warm','ka.trace')}
        if settings['test']=='stream':
            opts.pop('ka.window',None)
        if settings['test']=='reader':
            opts['ka.flag']=str(int(opts.get('ka.flag',0)) & ~16)
        return ka.fingerprint([settings['test'],opts])
    prior={signature(q) for _,q in tests()}
    heldout={signature(job(n,'K1',True)) for n in names}
    require(len(heldout)==len(names) and not heldout & prior,'non-independent workload')
    run_diagnostics(qa,True)
    replay_pilot(pilot,True)
    arts=artifacts()
    _,_,diag=command(None,'diag','K4','reject',[])
    diag={Path(k).name:v for k,v in diag.items()}
    for home,base in ((qa,diag),(pilot,arts)):
        for name,cfg in read(home/'plan.json').items():
            sources=read(home/name/'identity.json')['sha256']
            require(all(base[Path(k).name]==v for k,v in sources.items()
                        if cfg['flavor']!='off' or Path(k).name not in ('.config','bzImage')), 'QA inputs differ')
    root.mkdir(parents=True)
    training=ka.calibrate(read(pilot/'summary.json'))
    write(root/'training.json',training)
    plan=dict(names=names,setups={k:list(SETUPS[k]) for k in names},batches=list(batches(names)),
              qa=sha(qa/'summary.json'),pilot=sha(pilot/'summary.json'),training=sha(root/'training.json'),
              code=frozen_code(),artifacts=arts,diag=diag,
              pin=list(map(int,os.getenv('KA_CPUS',','.join(map(str,CPUS))).split(','))),
              host=sha(Path('/proc/sys/kernel/random/boot_id')),ts=time.monotonic_ns(),utc=time.time_ns())
    write(root/'plan.json',plan)
    (root/'plan.sha256').write_text(sha(root/'plan.json')+'  plan.json\n')
    print('Prepared control',len(plan['batches']),'ABCs',sha(root/'plan.json'))


def transition(baseline,run,op):
    """Evaluate held-out results only AFTER all decisions have been materialized."""
    ref,selected=baseline['metrics'],run['metrics']
    a,b=baseline['cells'],run['cells']
    effects={}
    reasons=[]
    def check_effect(k,left,right,higher=False,limit=-10):
        if left<=0:
            return None
        value=(right-left)*100/left if higher else (left-right)*100/left
        effects[k]=value
        if value<limit:
            reasons.append(k+'_regression')
        return value
    if 'ordinary_rate' in ref:
        primary=check_effect('ordinary_rate',ref['ordinary_rate'],selected['ordinary_rate'],True,-5)
        if ref['M_done']:
            check_effect('M_rate',ref['M_rate'],selected['M_rate'],True,-5)
    else:
        primary=check_effect('wait_p50',a['wait']['p50'],b['wait']['p50'])
        check_effect('wait_p95',a['wait']['p95'],b['wait']['p95'])
        check_effect('wait_p99',a['wait']['p99'],b['wait']['p99'],limit=-20)
        if not a['wait']['precise'] or not b['wait']['precise']:
            reasons.append('clock')
        for k in a:
            if k.endswith('_finish'):
                check_effect(k,a[k]['p50'],b[k]['p50'],limit=-25)
                if not a[k]['precise'] or not b[k]['precise']:
                    reasons.append(k+'_clock')
    if 'same_pct' in ref:
        effects['same_pp']=selected['same_pct']-ref['same_pct']
    act=run['actions']
    if op=='K0':
        # Natural variation between two unchanged defaults is still reported.
        return dict(next='K0',decision='default',reasons=[],effects=effects,
                    default_variation=reasons,regression=False)
    if op in ('K2','K4') and not act['write'] or op in ('K3','K4') and not act['nest_dsq']:
        reasons.append('unused_action')
    if op=='C' and not act['peer_grants'] or op=='L' and not selected['jobs']:
        reasons.append('no_peer_service')
    if op in ('K3','K4') and effects['same_pp']<20:
        reasons.append('no_locality_gain')
    if op!='K3' and (primary is None or primary<5):
        reasons.append('no_primary_gain')
    return dict(next='K0' if reasons else op,decision='rollback' if reasons else 'keep',
                reasons=reasons,effects=effects,regression=any(x.endswith('_regression') for x in reasons))


def immutable(d,names):
    return {name:sha(d/(name+'.json')) for name in names}


def receipt_status(d,m,reject=False):
    log=(d/'boot/serial.log').read_text()
    clean=one(r'^KA_CLEAN state=(\w+) seq=\d+$',log)
    rc=int(one(r'^KA_REJECT code=(\d+) limit=16 state=disabled seq=0$',log)) if reject else 0
    status=dict(status='scheduler_startup_failure' if reject else 'completed',
                returncode=rc,final_sched_ext_state=clean,serial=m['serial'],
                attached='LOCKCOOP_READY attached=1' in log,
                executor_failure_class=ka.scx_executor.classify_executor_exception(
                    RuntimeError('guest loader could not open skeleton')) if reject else None)
    guard=ka.postflight(status,bool(log),integrity=m['serial']==sha(d/'boot/serial.log'),clean=clean=='disabled')
    require(status['attached']==(m['mode']!='K0' and not reject) and
            (guard['verdict']=='block')==reject,'postflight mismatch')
    return status,guard


class Controller:
    def __init__(self,root,replay):
        self.root=root
        self.replay=replay
        self.plan=p=read(root/'plan.json')
        self.protocol=sha(root/'plan.json')
        require((root/'plan.sha256').read_text()==self.protocol+'  plan.json\n','mutated control plan')
        require(p['code']==frozen_code() and p['training']==sha(root/'training.json'),'program or prior drift')
        self.training=read(root/'training.json')
        require(p['setups']=={k:list(SETUPS[k]) for k in p['names']} and
                p['batches']==list(batches(p['names'])),'unexpected exposure')
        if not replay:
            require(artifacts()==p['artifacts'] and p['host']==sha(Path('/proc/sys/kernel/random/boot_id')),
                    'host or artifacts changed')
        self.last=p['ts']
        self.serial=set()
        self.paths=set()
        self.memo={}
        self.basis=None
        self.idle=True

    def audit(self,path,obj,writer=write):
        if not self.replay:
            require(not path.exists(),f'cannot replace {path}')
            writer(path,obj)
        require(obj==read(path),f'journal drift {path}')
        return obj

    def stamp(self,path,fields):
        if self.replay:
            ns=read(path)['mono_ns']
        else:
            ns=time.monotonic_ns()
        require(ns>self.last,'nonmonotonic decision or result')
        self.last=ns
        return self.audit(path,dict(mono_ns=ns,**fields))

    def guest(self,d,settings,auth=None):
        path=d/'boot'
        require(self.idle and path not in self.paths,'guest not quiescent or path reused')
        self.paths.add(path)
        self.idle=False
        if not self.replay:
            require(not path.exists(),'existing guest output')
            if auth is None:
                require(settings['mode']=='K1','only passive profiling can bootstrap')
                execute(path,**settings)
            else:
                ka.scx_executor.execute_lock_guest(d,*auth,execute)
        identity=read(path/'identity.json')
        info=read(path/'result.json')
        profile='diag' if settings['test']=='reject' else 'artifacts'
        require({Path(k).name:v for k,v in identity['sha256'].items()}==self.plan[profile] and
                identity['host_boot']==self.plan['host'],'unexpected environment')
        require(self.last<info['start_mono_ns']<info['end_mono_ns'],'overlap or late decision')
        self.last=info['end_mono_ns']
        if settings['test']=='reject':
            m=verify(path,settings)
            r=dict(meta=m,elapsed_ns=info['end_mono_ns']-info['start_mono_ns'])
        else:
            r=extract(path,settings)
            m=r['meta']
        require(m['serial'] not in self.serial and m['pin']==self.plan['pin'],'duplicate boot or CPU drift')
        self.serial.add(m['serial'])
        self.audit(d/'measurement.json',r)
        if settings['test']!='reject':
            self.audit(d/'signals.json',observe(path,r)['signals'])
        if auth is None:
            self.basis=(m['serial'],settings)
        self.idle=True
        return r

    def authorize(self,d,strategy,ledger,profile,name,*,confirm=None,reject=False):
        chosen=ka.decision(profile,self.training,strategy)
        op=chosen['guest_profile']
        require(confirm is None or op==confirm,'confirmation differs from critic')
        settings=REJECTION if reject else job(name,op,confirm is not None)
        app=ka.manifest(ledger,profile,chosen,settings,self.protocol)
        l=ledger['lock_guest']
        env=self.plan['artifacts']
        authenticated=(self.basis==(l['serial_sha256'],job(name,'K1',True))
                       and l['qa']==self.plan['qa'] and l['pin']==self.plan['pin']
                       and l['kernel']==env['bzImage'] and l['initrd']==env['guest.cpio']
                       and l['bpf']==env['scx_lockcoop.bpf.o'] and l['serial_sha256'] in self.serial)
        permit=ka.preflight(ledger,profile,chosen,app,training=self.training,
                            expected_job=settings,protocol=self.protocol,authenticated=authenticated,
                            idle=self.idle,allow_rejection=reject)
        for key,obj in [('ledger',ledger),('profile',profile),('decision',chosen),('preflight',permit)]:
            self.audit(d/(key+'.json'),obj)
        self.audit(d/'manifest.json',app,lambda path,v:ka.scx_executor.write_manifest(path.parent,v))
        require(permit['verdict']=='allow',str(permit['blocking_reasons']))
        return app,permit

    def finish(self,d,r,reject=False,regression=False):
        status,post=receipt_status(d,r['meta'],reject)
        self.audit(d/'status.json',status)
        self.audit(d/'postflight.json',post)
        assessment=ka.review(d)
        assessment['regression']=regression
        require(assessment['report']['valid']==(not reject) and
                ('scheduler_startup_failure' in assessment['failure']['categories'])==reject,'critic verdict')
        self.audit(d/'critic.json',assessment)
        self.audit(d/'provenance.json',ka.graph(d.resolve(),assessment))
        return immutable(d,POST)

    def cycle(self,case,inject=False):
        name=case['name']
        base=self.root/case['key']
        require(self.replay or not base.exists(),'existing batch')
        pre=base/'observe'
        sample=self.guest(pre,job(name,'K1',True))
        ledger,profile=passive(pre/'boot',sample,self.plan['qa'])
        self.audit(pre/'ledger.json',ledger)
        self.audit(pre/'profile.json',profile)
        ready=self.stamp(base/'collected.json',dict(sample=sha(pre/'measurement.json'),
                                                    profile=sha(pre/'profile.json'),ledger=sha(pre/'ledger.json')))
        requests={}
        # Commit all three choices *before* any target measurements are collected.
        for label in case['order']:
            requests[label]=self.authorize(base/label,STRATEGY[label],ledger,profile,name,reject=inject)
        choices=self.stamp(base/'committed.json',dict(sha=sha(base/'collected.json'),
                    pre={k:immutable(base/k,PRE) for k in requests},order=case['order']))
        results={}
        post={}
        verdicts={}
        for label,auth in requests.items():
            require(choices['pre'][label]==immutable(base/label,PRE),'unsealed changes before execution')
            results[label]=self.guest(base/label,auth[0]['job'],auth)
        for label,r in results.items():
            op=requests[label][0]['guest_profile']
            if inject:
                v=dict(next='K0',decision='rollback',reasons=['scheduler_startup_failure'],
                       effects={},regression=False)
            else:
                v=transition(results['A'],r,op)
            verdicts[label]=v
            post[label]=self.finish(base/label,r,reject=inject,regression=v['regression'])
            post[label]['measurement']=sha(base/label/'measurement.json')
        active=verdicts['B' if inject else 'C']
        next_op=active['next']
        self.stamp(base/'assessed.json',dict(commit=sha(base/'committed.json'),
                           post=post,verdicts=verdicts,apply=next_op))
        # Always perform a new boot, including keep/default. This is a separate
        # policy-continuity check. It never changes a target measurement.
        d=base/'confirm'
        auth=self.authorize(d,'off' if next_op=='K0' else 'adaptive',ledger,profile,name,confirm=next_op)
        self.stamp(d/'committed.json',dict(review=sha(base/'assessed.json'),pre=immutable(d,PRE)))
        fresh=self.guest(d,auth[0]['job'],auth)
        checks=self.finish(d,fresh)
        settings=auth[0]['job']
        require(fresh['meta']['mode']==ka.OPS[next_op][1] and
                fresh['metrics'].get('service',0)==int(next_op=='L'),'wrong active configuration')
        if next_op=='K0':
            require(not fresh['actions'] and not fresh['metrics'].get('jobs')
                    and fresh['params']['class']==1 and not any(fresh['meter'].values()),'incomplete restore')
        self.stamp(base/'closed.json',dict(commit=sha(d/'committed.json'),post=checks,
                      measurement=sha(d/'measurement.json'),mode=settings['mode'],op=next_op))
        item=dict(sample=sample['meta']['serial'],order=case['order'],
                  chosen={x:auth[0]['guest_profile'] for x,auth in requests.items()},
                  verdicts=verdicts,profile_ns=sample['elapsed_ns'],
                  decode_ns=ready['mono_ns']-sample['end'],
                  decision_and_guard_ns=choices['mono_ns']-ready['mono_ns'],
                  confirmation_ns=fresh['elapsed_ns'],next=next_op,closure=sha(base/'closed.json'))
        self.memo[case['key']]=item
        if not self.replay:
            print('   chosen',item['chosen'],'after',next_op,active['reasons'],flush=True)

    def run(self):
        rejection=dict(key='rejection',order='B',name=self.plan['names'][0])
        require(SETUPS[rejection['name']][0]=='mutex','start with mutex for deliberate loader rejection')
        self.cycle(rejection,True)
        cases=self.plan['batches']
        for i,case in enumerate(cases,1):
            if not self.replay:
                print(datetime.now(timezone.utc).isoformat(),i,len(cases),case['key'],case['order'],flush=True)
            self.cycle(case)
        require({p.parent for p in self.root.rglob('identity.json')}==self.paths,'unaccounted control boot')
        self.audit(self.root/'summary.json',self.memo)
        print('Verified',len(self.paths),'control boots,',len(cases),'ABC sets and one rejected startup')
        return self.memo


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('op',choices=('prepare','run','replay'))
    p.add_argument('root',type=Path)
    p.add_argument('--qa',type=Path)
    p.add_argument('--pilot',type=Path)
    p.add_argument('--names',choices=list(SETUPS),nargs='+',default=list(SETUPS))
    args=p.parse_args()
    if args.op=='prepare':
        prepare(args.root,args.qa,args.pilot,args.names)
    elif args.op=='run':
        with lane():
            Controller(args.root,False).run()
    else:
        Controller(args.root,True).run()
