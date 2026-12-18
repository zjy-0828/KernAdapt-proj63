#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional perf-stat pass on an authorized physical KVM host. No host changes.

:G counts all guest execution in the measured process tree, including boot,
warmup and teardown. It cannot identify a cache line, a lock or a thread.
It is never pooled with the uninstrumented primary matrix.
"""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from formal import artifacts,series
from metrics import extract
from guest import execute, save
from receipt import require, read, sha
from suite import lane
from preflight import probe
from statistics import median

EVENTS=('cycles:G','instructions:G','cache-references:G','cache-misses:G')
PAIRS={'quiet':('K1','K3'),'hot':('K1','K3'),'chain':('K1','K2'),
       'periodic':('K1','K4'),'r8-ext':('O','C'),'r9-ext':('O','C')}


def counters(csv_path):
    rows={}
    with csv_path.open(newline='') as f:
        for cells in csv.reader(f,delimiter=';'):
            if not cells or cells[0].lstrip().startswith('#'):
                continue
            if len(cells)<5 or cells[2].strip() not in EVENTS:
                continue
            name=cells[2].strip()
            require(name not in rows,'ambiguous or hybrid PMU event')
            val=float(cells[0].strip())
            active=float(cells[4].strip().rstrip('%'))
            require(math.isfinite(val) and val>0 and 95<=active<=100,'zero or multiplexed event')
            rows[name]=dict(value=val,running=active)
    require(set(rows)==set(EVENTS),'required guest PMU events unavailable')
    return rows


def order(name,blocks):
    a,b=PAIRS[name]
    return [(f'{i+1:02d}-{j+1}-{label}',label) for i in range(blocks)
            for j,label in enumerate((a,b) if i%2==0 else (b,a))]


def child(output,name,label):
    # Parent holds the exclusive guest lane across the full balanced sequence.
    require(label in PAIRS[name] and os.environ.get('KA_PERF_CHILD')=='1','use the parent command')
    execute(output,**series(name)['jobs'][label])


def run(root,name,blocks):
    require(blocks in (2,12) and not root.exists(),'new folder and 2 probe / 12 full blocks required')
    root.mkdir(parents=True)
    perf=probe(['perf','--version'])
    save(root/'availability.json',perf)
    require(perf['code']==0,'missing perf binary, see availability.json')
    inputs=artifacts()
    plan=dict(workload=name,blocks=blocks,artifacts=inputs,events=list(EVENTS),
              script=sha(Path(__file__)),scope='all guest execution incl. boot and cleanup',
              order=order(name,blocks),host=sha(Path('/proc/sys/kernel/random/boot_id')))
    save(root/'plan.json',plan)
    with lane():
        for tag,label in plan['order']:
            d=root/tag
            d.mkdir()
            cmd=['perf','stat','--no-big-num','-x',';','-o',str(d/'perf.csv'),'-e',','.join(EVENTS),
                 '--',sys.executable,'-B',str(Path(__file__).resolve()),'child',str(d/'boot'),
                 '--scene',name,'--arm',label]
            print('perf',tag,flush=True)
            before=time.monotonic_ns()
            with (d/'console.log').open('wb') as log:
                rc=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,
                    env={**os.environ,'LC_ALL':'C','KA_PERF_CHILD':'1'}).returncode
            save(d/'command.json',dict(argv=cmd,code=rc,before=before,after=time.monotonic_ns()))
            require(rc==0,'counter or KVM failure, preserve perf.csv and console.log')
            values=counters(d/'perf.csv')
            extract(d/'boot',series(name)['jobs'][label])
    replay(root,write=True)


def replay(root,write=False):
    p=read(root/'plan.json')
    name=p['workload']
    require(p['order']==[list(x) for x in order(name,p['blocks'])] and p['events']==list(EVENTS)
            and p['script']==sha(Path(__file__)),'changed measurement plan')
    records=[]
    end=0
    seen=set()
    for tag,label in p['order']:
        d=root/tag
        cmd=read(d/'command.json')
        r=extract(d/'boot',series(name)['jobs'][label])
        require(cmd['code']==0 and end<cmd['before']<=r['start']<r['end']<=cmd['after'],'bad boot interval')
        end=cmd['after']
        require(r['host_boot']==p['host'] and r['meta']['serial'] not in seen and
            p['artifacts']=={Path(k).name:v for k,v in read(d/'boot/identity.json')['sha256'].items()},
            'machine, image or boot reuse')
        seen.add(r['meta']['serial'])
        counts=counters(d/'perf.csv')
        m=r['metrics']
        attempts=m.get('samples',m.get('ordinary'))
        misses=counts['cache-misses:G']['value']
        records.append(dict(boot=tag,arm=label,serial=r['meta']['serial'],csv=sha(d/'perf.csv'),
            command=sha(d/'command.json'),counts=counts,attempts=attempts,
            relative_misses=misses/counts['cache-references:G']['value'],
            misses_per_kinst=misses*1000/counts['instructions:G']['value'],
            same_pct=m.get('same_pct'),migrations=m['migrations'],M_gap=m['M_max_gap']))
    a,b=PAIRS[name]
    deltas=[]
    for i in range(0,len(records),2):
        q={r['arm']:r for r in records[i:i+2]}
        deltas.append((1-q[b]['misses_per_kinst']/q[a]['misses_per_kinst'])*100)
    report=dict(rows=records,median_reduction=median(deltas),paired_reduction=deltas,
                improved=sum(x>0 for x in deltas),plan=sha(root/'plan.json'))
    if write:
        save(root/'summary.json',report)
    else:
        require(report==read(root/'summary.json'),'PMU ledger drift')
    print('Verified',len(records),'PMU boots. This is a separate whole-guest comparison.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('op',choices=['run','replay','child'])
    p.add_argument('out',type=Path)
    p.add_argument('--scene',choices=PAIRS,default='quiet')
    p.add_argument('--arm')
    p.add_argument('--blocks',type=int,choices=(2,12),default=2)
    a=p.parse_args()
    if a.op=='child':
        child(a.out,a.scene,a.arm)
    elif a.op=='run':
        run(a.out,a.scene,a.blocks)
    else:
        replay(a.out)
