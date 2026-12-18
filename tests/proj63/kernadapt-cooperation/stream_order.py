#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Post-hoc partition of the guest clock, never a performance admission test.

Within a 30 s observation window, mark [got, finish) for each public mutex
request. Assign the time between adjacent work intervals to the next task.
These gaps include unlock/lock code and scheduling and can start before the
next request. They measure neither mutex idle time nor a task's own latency.
"""
import argparse
from bisect import bisect_left,bisect_right
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
from statistics import median
import struct

ROLES='LXYH'
PER_ROLE=('intervals','work_ns','gap_ns','pre_request_ns','gaps_with_M','M_inside',
          'already_requested','slept_before_gap','got_cpu1','H_predecessor')


def ensure(ok,what):
    if not ok:
        raise ValueError(what)


def inspect(folder,measurement):
    check=json.loads((folder/'result.json').read_bytes())
    def verified(name):
        buf=(folder/name).read_bytes()
        ensure(hashlib.sha256(buf).hexdigest()==check['files'][name], 'file changed '+name)
        return buf
    log=verified('serial.log').decode()
    (a,b,n),=re.findall(r'KA_WINDOW begin=(\d+) end=(\d+) requests=(\d+)',log)
    start,end,total=map(int,(a,b,n))
    ensure(end-start==30_000_000_000,'expected a guest window')
    requests=[]
    for role in ROLES:
        for r in struct.iter_unpack('<29Q',verified('s'+role.lower()+'.bin')):
            # serial, request, first sleep, acquisition, acquisition CPU, work end
            requests.append((r[8],role,r[1],r[2],r[5],r[12],r[6]))
    requests.sort()
    ensure(len(requests)==total,'incomplete serialized record')
    pulse_starts=[]
    pulse_ends=[]
    if 'sm.bin' in check['files']:
        for begin,stop,_,_ in struct.iter_unpack('<4Q',verified('sm.bin')):
            ensure(start<=begin<stop and (not pulse_ends or pulse_ends[-1]<=begin),'pulse order')
            pulse_starts.append(begin)
            pulse_ends.append(stop)
    metrics=measurement['metrics']
    ensure(bisect_right(pulse_ends,end)==metrics['M_done'],'background completion mismatch')
    z=Counter({role+'_'+k:0 for role in ROLES for k in PER_ROLE})
    previous=start
    predecessor=None
    for i,(number,role,attempt,sleep,got,cpu,finish) in enumerate(requests,1):
        ensure(i==number and previous<=got<=finish and start<=attempt<=got,'critical-section order')
        stop=min(end,got)
        if previous<end and predecessor is not None:
            count=max(0,bisect_right(pulse_ends,stop)-bisect_left(pulse_starts,previous))
            z[role+'_intervals']+=1
            z[role+'_gap_ns']+=stop-previous
            z[role+'_pre_request_ns']+=min(stop,max(previous,attempt))-previous
            z[role+'_gaps_with_M']+=int(count>0)
            z[role+'_M_inside']+=count
            z[role+'_already_requested']+=int(attempt<=previous)
            z[role+'_slept_before_gap']+=int(0<sleep<=previous)
            z[role+'_H_predecessor']+=int(predecessor=='H')
        if got<end:
            z[role+'_got_cpu1']+=int(cpu==1)
        z[role+'_work_ns']+=min(end,finish)-stop
        previous=finish
        predecessor=role
    z['start_ns']=min(end,requests[0][4])-start
    z['end_ns']=max(0,end-previous)
    z['work_ns']=sum(z[k+'_work_ns'] for k in ROLES)
    z['gap_ns']=sum(z[k+'_gap_ns'] for k in ROLES)
    z['M_done']=metrics['M_done']
    z['M_inside']=sum(z[k+'_M_inside'] for k in ROLES)
    ensure(z['work_ns']+z['gap_ns']+z['start_ns']+z['end_ns']==end-start and
           z['M_inside']<=z['M_done'],'incomplete partition')
    return dict(z)


def collect(home):
    records=json.loads((home/'measurements.json').read_bytes())
    ensure(len(records)==84,'missing whole cohort')
    for key,m in records.items():
        scene,phase,run=key.split('/')
        ensure(scene in ('periodic','hot') and phase in ('screen','blocks') and
               re.fullmatch(r'[0-9]{2}-[1-6]-K[0-5]',run),'unknown job')
        yield dict(scene=scene,phase=phase,block=int(run[:2]),arm=run[-2:],
                   serial=m['meta']['serial'],**inspect(home/key,m))


def write(path,rows):
    with path.open('x',encoding='utf-8',newline='') as out:
        w=csv.DictWriter(out,fieldnames=rows[0].keys(),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def report(dirs,dest):
    data=[record for src in dirs for record in collect(src)]
    ensure(len({r['serial'] for r in data})==len(data),'duplicate runs')
    summary=[]
    for n,k in sorted({(r['scene'],r['arm']) for r in data}):
        arm=[r for r in data if r['scene']==n and r['arm']==k and r['phase']=='blocks']
        ensure(sorted(r['block'] for r in arm)==list(range(1,13)),'wrong block range')
        result=dict(scene=n,arm=k,n=len(arm))
        for key in arm[0]:
            if key in ('scene','arm','phase','block','serial'):
                continue
            result[key+'_median']=median(r[key] for r in arm)
            result[key+'_sum']=sum(r[key] for r in arm)
        summary.append(result)
    dest.mkdir(parents=True,exist_ok=False)
    write(dest/'windows.csv',data)
    write(dest/'summary.csv',summary)
    print(len(data),'complete guest windows; complements are inter-work gaps, not lock idle times')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('dest',type=Path)
    p.add_argument('inputs',type=Path,nargs='+')
    opt=p.parse_args()
    report(opt.inputs,opt.dest)
