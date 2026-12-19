#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Additional descriptive audit. Never drop, redraw, or re-time a registered boot."""
import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median
import re
from stats import out_csv
from receipt import read,require,sha

FIELDS='path phase scene arm serial window_ns'.split()


def inspect(d,key,phase,scene,arm,host_boot=None):
    result=read(d/'result.json')
    host=result['end_mono_ns']-result['start_mono_ns']
    civil=result['end_ns']-result['start_ns']
    log=d/'serial.log'
    serial=sha(log)
    require(serial==result['files']['serial.log'] and host>0,'damaged boot '+key)
    text=log.read_text()
    windows=re.findall(r'KA_WINDOW begin=(\d+) end=(\d+) requests=(\d+)',text)
    window=''
    if windows:
        require(len(windows)==1,'duplicate window')
        start,end,total=map(int,windows[0])
        window=end-start
        require(window==30_000_000_000 and total>0,'wrong guest window')
    identity=read(d/'identity.json')
    require(bool(windows)==(identity['test']=='stream'),'missing window')
    require(host_boot is None or identity['host_boot']==host_boot,'wrong clock domain '+key)
    # schedstat is sampled after pinning the seven QEMU threads and again
    # while the guest is paused. Do not use it to normalize guest throughput.
    before,after=(read(d/('schedstat.'+s+'.json')) for s in ('before','after'))
    delta=[]
    for k,v in before.items():
        ticks=lambda v:list(map(int,v['schedstat'].split()))
        a,b=ticks(v),ticks(after[k])
        delta.append(tuple(y-x for x,y in zip(a,b)))
    require(len(delta)==7 and min(min(t) for t in delta)>=0,'host counter reset')
    cpu=[v[0] for v in delta]
    return dict(path=key,phase=phase,scene=scene,arm=arm,serial=serial,window_ns=window,
                wall_calendar_ns=civil,wall_mono_ns=host,calendar_minus_mono_ns=civil-host,
                main_and_vcpu_ns=sum(cpu),max_thread_ns=max(cpu),max_queued_ns=max(t[1] for t in delta),
                thread_exceeds_mono=int(max(cpu)>host),thread_exceeds_calendar=int(max(cpu)>civil),
                mono_below_guest=int(host<window) if windows else '',
                calendar_below_guest=int(civil<window) if windows else '')


def analyze(roots,control=None):
    records=[]
    for root in roots:
        for key in read(root/'measurements.json'):
            scene,phase,label=key.split('/')
            records.append(inspect(root/key,key,phase,scene,label.split('-')[-1]))
    if control:
        plan=read(control/'plan.json')
        cases=plan['batches']
        groups=[('',control,plan,cases)]
        suffix=control/'resumed'
        if suffix.exists():
            new=read(suffix/'plan.json')
            boundary=new['continuation']['first']-1
            require(0<boundary<len(cases) and new['host']!=plan['host']
                    and new['batches']==cases and new['continuation']['parent']==sha(control/'plan.json'),
                    'unbound continuation')
            groups=[('initial/',control,plan,cases[:boundary]),
                    ('resumed/',suffix,new,cases[boundary:])]
        for prefix,folder,protocol,batches in groups:
            for c in batches:
                for arm in ('observe',*c['order'],'confirm'):
                    boot=folder/c['key']/arm/'boot'
                    key='control/'+boot.parent.relative_to(control).as_posix()
                    records.append(inspect(boot,key,c['phase'],prefix+c['name'],arm,protocol['host']))
    require(len({r['serial'] for r in records})==len(records),'duplicate serial')
    return sorted(records,key=lambda r:r['path'])


def review(records):
    batches=defaultdict(list)
    for r in records:
        batches[r['scene'],r['phase'],r['arm']].append(r)
    result=[]
    for (name,phase,arm),items in sorted(batches.items()):
        q=dict(scene=name,phase=phase,arm=arm,n=len(items))
        for k in ('mono_below_guest','calendar_below_guest','thread_exceeds_mono','thread_exceeds_calendar'):
            seq=[t[k] for t in items if t[k]!='']
            q[k]=sum(seq) if seq else ''
        for k in ('wall_mono_ns','wall_calendar_ns','max_thread_ns','max_queued_ns','calendar_minus_mono_ns'):
            vals=[t[k] for t in items]
            q.update({k+'_min':min(vals),k+'_median':median(vals),k+'_max':max(vals)})
        result.append(q)
    return result


if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('out',type=Path)
    arg.add_argument('dirs',nargs='+',type=Path)
    arg.add_argument('--control',type=Path)
    args=arg.parse_args()
    items=analyze(args.dirs,args.control)
    args.out.mkdir(parents=True,exist_ok=False)
    out_csv(args.out/'clocks.csv',items,FIELDS)
    out_csv(args.out/'domains.csv',review(items),['scene','phase','arm','n'])
    stream=[r for r in items if r['window_ns']]
    print(len(items),'clocks;',len(stream),'30 s windows, below window:',
          sum(r['mono_below_guest'] for r in stream),'host monotonic and',
          sum(r['calendar_below_guest'] for r in stream),'host calendar.')
