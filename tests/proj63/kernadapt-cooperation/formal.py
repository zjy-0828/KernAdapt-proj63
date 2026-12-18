#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Create an immutable plan, run it sequentially, and verify exported cold boots."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from guest import command, execute, digest, LAB, HERE, ROOT, CPUS
from suite import K,R,lane,read,save,require
from metrics import extract
from pilot import tests

ALL = ('chain','quiet','periodic','hot','r8-ext','r9-ext','r8-fifo','r9-fifo')
K_PAIRS = ('K0/K1','K1/K2','K1/K3','K2/K4','K3/K4','K5/K4','K0/K4','K0/K2','K0/K3','K1/K5')
R_PAIRS = ('F/O','O/C','F/C','F/L','L/C')


def order(arms):
    n=len(arms)
    base={4:[0,1,3,2],6:[0,1,5,2,4,3]}[n]
    rows=[]
    for j in range(12):
        b=base if (j//n)%2==0 else base[::-1]
        rows.append([arms[(i+j)%n] for i in b])
    require(all(set(Counter(col).values())=={12//n} for col in zip(*rows)),'position imbalance')
    seq=Counter((a,b) for row in rows for a,b in zip(row,row[1:]))
    require(len(seq)==n*(n-1) and set(seq.values())=={12//n},'pair imbalance')
    return rows


def series(name):
    arms=R if name.startswith('r') else K
    inputs=dict(tests())
    jobs={}
    for a in arms:
        job=inputs[name+'-'+a]
        params=[x.split('=')[0]+'='+str(v) if (v:={'ka.n':1024,'ka.warm':256,
                'ka.window':30 if job['test']=='stream' else None}.get(x.split('=')[0])) else x
                for x in job['params']]
        jobs[a]={**job,'params':params,'timeout':180}
    return dict(arms=arms,screen=[arms,arms[::-1]],blocks=order(arms),
                pairs=list(R_PAIRS if arms==R else K_PAIRS),jobs=jobs)


def artifacts():
    _,_,hashes=command(None,'measure','K0','life',[])
    thumb={Path(k).name:v for k,v in hashes.items()}
    require(len(thumb)==len(hashes),'non-unique artifact')
    return thumb


def prepare(root,names,qa,pilot):
    require(not root.exists() and names and len(set(names))==len(names),'new plan directory required')
    require(len(read(qa/'summary.json'))==118 and len(read(pilot/'summary.json'))==40,'qualification not complete')
    arts=artifacts()
    for v in read(pilot/'summary.json').values():
        require(v['meta']['kernel']==arts['bzImage'] and v['loader']==arts['scx_lockcoop'] and
                v['meta']['initrd']==arts['guest.cpio'] and v['meta']['bpf']==arts['scx_lockcoop.bpf.o'],
                'pilot image differs')
    for k in read(qa/'plan.json'):
        z=read(qa/k/'identity.json')
        require(all(v==arts[Path(f).name] for f,v in z['sha256'].items()
                    if Path(f).name not in ('bzImage','.config')),'diagnostic loader differs')
    root.mkdir(parents=True)
    head=subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,text=True,stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL).stdout.strip()
    plan=dict(schema=1,revision=head,prepared_ns=time.time_ns(),prepared_mono=time.monotonic_ns(),
              machine=platform.platform(),host_boot=digest(Path('/proc/sys/kernel/random/boot_id')),
              pin=list(map(int,os.environ.get('KA_CPUS',','.join(map(str,CPUS))).split(','))),
              artifacts=arts,qualifications=[digest(p/'summary.json') for p in (qa,pilot)],
              code={p.name:digest(p) for p in sorted(HERE.glob('*.py')) if p.stem in
                    ('formal','guest','metrics','raw','pilot','suite','receipt','actions','reader','stream')},
              probe=digest(HERE.parent/'latency16/independent.py'),
              protocol=digest(HERE/'protocol.md'),names=names,scenes={n:series(n) for n in names})
    save(root/'plan.json',plan)
    (root/'plan.sha256').write_text(digest(root/'plan.json')+'  plan.json\n')
    print('Prepared',len(list(entries(plan))),'cold boots',digest(root/'plan.json'))


def entries(plan):
    for n in plan['names']:
        scene=plan['scenes'][n]
        for phase in ('screen','blocks'):
            for i,arms in enumerate(scene[phase],1):
                for pos,a in enumerate(arms,1):
                    yield f'{n}/{phase}/{i:02}-{pos}-{a}',n,phase,i,pos,a,scene['jobs'][a]


def one(root,path,job,plan):
    d=root/path
    ident=read(d/'identity.json')
    require({Path(k).name:v for k,v in ident['sha256'].items()}==plan['artifacts'],'different artifacts')
    r=extract(d,job)
    require(r['host_boot']==plan['host_boot'] and r['meta']['pin']==plan['pin'],'host reboot or CPU change')
    return r


def plan_at(root,live):
    p=read(root/'plan.json')
    require((root/'plan.sha256').read_text()==digest(root/'plan.json')+'  plan.json\n','plan mutation')
    require(p['scenes']=={n:series(n) for n in p['names']},'unregistered specification')
    require(digest(HERE/'protocol.md')==p['protocol'] and
            digest(HERE.parent/'latency16/independent.py')==p['probe'],'protocol drift')
    if live:
        require(p['artifacts']==artifacts() and all(digest(HERE/n)==v for n,v in p['code'].items()),
                'live image or code changed')
    return p


def run(root,replay=False):
    p=plan_at(root,not replay)
    all_jobs=list(entries(p))
    prev=p['prepared_mono']
    seen=set()
    data={}
    for index,(path,n,phase,i,pos,a,job) in enumerate(all_jobs,1):
        d=root/path
        if not replay:
            if not d.exists():
                print(datetime.now(timezone.utc).isoformat(),f'{index}/{len(all_jobs)}',path,flush=True)
                execute(d,**job)
            else:
                require((d/'result.json').is_file(),f'incomplete cold boot {path}; retain for review')
        r=data[path]=one(root,path,job,p)
        require(r['start']>prev and r['meta']['serial'] not in seen,'overlap or reused boot')
        seen.add(r['meta']['serial'])
        prev=r['end']
        if not replay:
            metric='ordinary_wait' if job['test']=='stream' else 'wait'
            y=r['cells'][metric]
            print('  G',r['G'],'p50',y['p50'],'p99',y['p99'],'precise',y['precise'],
                  'ns',r['elapsed_ns'],flush=True)
            if phase=='blocks' and i==12 and pos==len(p['scenes'][n]['arms']):
                print('Verified total',n,len([x for x in data if x.startswith(n+'/')]),flush=True)
    require({x.parent.relative_to(root).as_posix() for x in root.glob('*/*/*/identity.json')}==set(data),
            'extra / missing boots')
    if not replay:
        save(root/'measurements.json',data)
    else:
        require(read(root/'measurements.json')==data,'raw replay differs from ledger')
    print('Validated',len(data),'nonoverlapping cold boots')
    return p,data


if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('op',choices=['prepare','run','replay'])
    arg.add_argument('root',type=Path)
    arg.add_argument('--names',nargs='+',choices=ALL,default=list(ALL))
    arg.add_argument('--qa',type=Path)
    arg.add_argument('--pilot',type=Path)
    a=arg.parse_args()
    if a.op=='prepare':
        prepare(a.root,a.names,a.qa,a.pilot)
    elif a.op=='run':
        with lane():
            run(a.root)
    else:
        run(a.root,True)
