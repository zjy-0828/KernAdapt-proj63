#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cold boots on a single KVM lane. An existing result is always immutable."""
import argparse
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
import fcntl
import json
import sys
import traceback
from guest import LAB, execute, save
import actions
import reader
import stream
from receipt import check, read, require

K=['K'+str(i) for i in range(6)]
R=['F','O','C','L']
R_MODE=dict(F='K0',O='K1',C='K2',L='K0')


@contextmanager
def lane():
    with (LAB/'guest.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def spec(test,arm,settings,flavor='diag',timeout=120):
    args=dict(settings)
    mode=arm
    if test=='reader':
        if arm in R_MODE:
            mode=R_MODE[arm]
            require(not args.get('flag',0)&16,'assist is assigned by arm')
            if arm=='L':
                args['flag']=args.get('flag',0)|16
    return dict(mode=mode,flavor=flavor,test=test,timeout=timeout,
                params=[f'ka.{k}={v}' for k,v in sorted(args.items())])


def verify(d,job):
    ident=read(d/'identity.json')
    require(all(ident[k]==v for k,v in job.items()),f'job mismatch {d}')
    cmd=ident['command'][-1].split()
    require([s for s in cmd if s.startswith('ka.')]==[
        'ka.mode='+job['mode'],'ka.test='+job['test'],*job['params']],f'cmdline {d}')
    meta=check(d)
    log=(d/'serial.log').read_text()
    require('KA_METER ' in log or job['test']=='reject','no post-load receipt')
    return meta


def diagnostic():
    cases={}
    def put(label,job):
        require(label not in cases,label)
        cases[label]=job
    for tag,mode,test,flavor in (
            ('off-default','K0','sanity','off'),('off-legacy','base','sanity','off'),
            ('macro-off-actions','base','regress','diag'),('bare','K0','regress','diag'),
            ('reject','K4','reject','diag'),('recovered','K0','sanity','diag'),
            ('online','K4','regress','diag'),('logout','K4','life','diag')):
        put(tag,spec(test,mode,{},flavor))
    for i in range(1,7):
        put('kind'+str(i),spec('mutex','K4',dict(kind=i,n=8)))
    for arm in K:
        put('chain-'+arm,spec('mutex',arm,dict(kind=3,n=8,trylock=1)))
    for label,args in dict(mask=dict(mask=12),stale=dict(pause=12,expiry=1),budget=dict(task_pct=1),
            reinit=dict(reuse=1),actors=dict(kind=4,trylock=1,flag=1,reuse=1),repeat=dict(n=64,work=400000,bg=0),
            wronglock=dict(fault=1),wrongowner=dict(fault=2),wrongbirth=dict(fault=3),wrongepoch=dict(fault=4),
            precommit=dict(fault=5),undo=dict(fault=6),hotlegacy=dict(),public5=dict()).items():
        put(label,spec('mutex','K5' if label=='public5' else 'K4',dict({'kind':1,'n':8},**args)))
    for arm in ('K4','K5','K2','K1'):
        put('stream-'+arm,spec('stream',arm,dict(kind=7,window=1,work=4000000,pause=22,hot=4096,flag=32768)))
    # Multiple white-box loads. These are never included in timing comparisons.
    for kind in (8,9):
        base=dict(kind=kind,n=8,grant=3500,work=29000000,bg=6500000,window=94)
        for name,opts in dict(quiet=dict(bg=0),left=dict(mask=2),right=dict(mask=4),
                both={},fifo=dict(flag=1),short=dict(work=2500000),
                early=dict(flag=2,work=3000000),signal=dict(flag=4,mask=2,work=3000000),
                third=dict(flag=8,work=3000000),fifo_short=dict(flag=1,work=4000000)).items():
            for arm in R:
                put(f'r{kind}-{name}-{arm}',spec('reader',arm,{**base,**opts}))
        put(f'r{kind}-budget-C',spec('reader','C',{**base,'task_pct':1}))
    return cases


def verify_case(tag,d,job):
    m=verify(d,job)
    result=dict(test=job['test'],mode=job['mode'],serial=m['serial'])
    if m['test']=='mutex':
        m,raw,c,p,a,rows,j=actions.analyze(d)
        n=len(rows)
        result.update(n=n,source=a['original'],bridge=a['bridge'],write=a['write'],deny=a['deny'],
                      dsq=a['nest_dsq'],first=sum(x['dsq'] and x['switch']==1 for x in j),
                      got=sum(x['dsq'] and x['got']==1 for x in j),bad=a['bad_edge'],
                      stale=a['nest_stale'],mask=a['nest_mask'],no_source=a['no_source'])
        if tag in ('kind1','kind3','kind4','kind5','chain-K4','actors','hotlegacy','public5','reinit'):
            require(a['write']>0 and a['nest_dsq']==n and result['first']>0 and result['got']>0,'unreachable')
        if tag in ('kind2','kind6','chain-K5'):
            require(not a['write'] and not a['nest_dsq'],'unexpected action')
        if tag=='chain-K5':
            require(a['no_source']==n and a['slow']==n,'missing K5 observation')
        if tag in ('precommit','undo'):
            x,y=('restore','cancel') if tag=='undo' else ('cancel','restore')
            require(a[x] and not a[y] and not a['write'] and not a['total_ns'] and
                    a['debited_ns']==p['grant']*a[x] and a['nest_dsq']==n, 'abort path failed')
            result.update(cancel=a['cancel'],restore=a['restore'],restored_ns=a['restored_ns'],
                          debited_ns=a['debited_ns'])
        if tag.startswith('wrong'):
            require(a['bad_edge']==n and not a['write'] and not a['nest_dsq'],'fault accepted')
        if tag in ('stale','mask'):
            require(a['nest_'+tag]==n and not a['nest_dsq'],'invalid placement')
        if tag in ('budget','repeat'):
            require(a['deny'] and (tag=='repeat' or not a['write']),'no budget denial')
        if tag=='chain-K2':
            require(a['write'] and not a['nest_dsq'],'slice only')
        if tag=='chain-K3':
            require(not a['write'] and a['nest_dsq']==n,'placement only')
    if m['test']=='stream':
        m,raw,c,p,a,v,g=stream.analyze(d)
        result.update(requests=v['requests'],pi=v['pi_up'],write=a['write'],dsq=a['nest_dsq'],
                      rebound=a['rebind'],after_H=v.get('dsq_after_H',0),before_H=v.get('write_before_H_inside',0),
                      got=v.get('dsq_got',0),first=v.get('dsq_first_run',0))
        require(v['pi_up'] and v['M_done'] and all(v[r+'_done']>0 for r in 'LXYH'),'stalled workload')
        if tag=='stream-K4':
            require(a['rebind'] and a['write'] and a['nest_dsq'],'unreachable stream')
    if m['test']=='reader':
        m,raw,c,p,a,obj,svc,roles,rows=reader.analyze(d)
        if p['mode']!='K0':
            require('peer_calls' in a,'reader probes absent')
        result.update(n=len(rows),service=svc['configured'],jobs=svc['jobs'],service_ns=svc['runtime'],
                      candidates=a['peer_candidates'],peer=a['peer_grants'],denied=a['peer_denies'],
                      blocked=sum(reader.characterize(r)['delayed'] for r in rows))
        if tag.endswith('-budget-C'):
            require(result['denied'] and not result['peer'],'reader budgets')
        if tag.endswith('-both-C'):
            require(result['peer']>0,'no reader service')
        if tag.endswith(('-early-C','-third-C','-quiet-C')):
            require(not result['candidates'],'ineligible reader')
    return result


def run_diagnostics(root,replay=False):
    cases=diagnostic()
    if replay:
        require(read(root/'plan.json')==cases,'plan drift')
    else:
        root.mkdir(parents=True,exist_ok=False)
        save(root/'plan.json',cases)
    good={}
    for index,(tag,job) in enumerate(cases.items()):
        d=root/tag
        if not replay:
            print(datetime.now(timezone.utc).isoformat(),index+1,len(cases),tag,flush=True)
            execute(d,**job)
        good[tag]=verify_case(tag,d,job)
    h={q:len({read(root/k/'identity.json')['sha256'][path] for k in cases
              for path in read(root/k/'identity.json')['sha256'] if path.endswith('/'+q)})
       for q in ('scx_lockcoop','scx_lockcoop.bpf.o','guest.cpio')}
    require(set(h.values())=={1},'different loaders')
    if replay:
        require(good==read(root/'summary.json'),'inconsistent archived summary')
    else:
        save(root/'summary.json',good)
    print('Cold boots verified',len(good),'single-loader tally',h)
    return good


if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('root',type=Path)
    arg.add_argument('--replay',action='store_true')
    args=arg.parse_args()
    if args.replay:
        run_diagnostics(args.root,True)
    else:
        with lane():
            run_diagnostics(args.root)
