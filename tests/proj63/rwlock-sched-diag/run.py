#!/usr/bin/env python3
"""Trace the same handoff with scheduler and lock-path probes; keep all raw events."""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"perf-vm"))
import measure as base
ARMS = {"oldoff": ("old", "rwsem"), "oldon": ("old", "rwlock"), "newon": ("new", "rwlock")}
base.BITS.update({a: base.BITS[k] for a, (_, k) in ARMS.items()})
req = base.require


def order(blocks):
    for n in range(1,blocks+1):
        for a in list(ARMS)[::(1 if n%2 else -1)]:
            yield n,a


def classify(raw, sample, arm, block, idx):
    start, wait, n = sample
    req(0 <= n <= 48 and len(raw)==n, "lost/overflow events")
    # Preserve raw reservation order separately. IRQ/remote callbacks taking
    # time after reserving a slot need not stamp two independent events in order.
    events=sorted(raw,key=lambda e:(e[0],e[1]))
    req(all(cpu in (0,1) and code in "WIPOQqDSs" for ts,j,cpu,code,v in events),"bad event")
    inside=[e for e in events if start <= e[0] <= start+wait]
    state="running"; out=wake=spin=native=None
    sleep=runnable=preempted=spin_ns=native_ns=0
    sleeps=preempts=relax=spins=native_wait=early=0
    for ts,j,cpu,c,v in inside:
        if c in 'OPI':
            req(cpu==0, "H switched outside CPU0")
        if c in 'SsQqD':
            req(cpu==0 and state=="running", "H lock probe off CPU")
        if c in 'OP':
            req(state=="running", "duplicate switch-out")
            if c=='O':
                req(v==2,"unexpected H blocked state")
            out=ts; state='blocked' if c=='O' else 'preempted'
        elif c=='W':
            if state=='blocked':
                wake=ts; state='woken'
            else:
                early+=1
        elif c=='I':
            req(state in ('woken','preempted'),"switch-in without paired sleep/wakeup or preemption")
            if state=='woken':
                sleep+=wake-out; runnable+=ts-wake; sleeps+=1
            else:
                preempted+=ts-out; preempts+=1
            out=wake=None; state='running'
        elif c=='S':
            req(spin is None and arm!='oldoff',"invalid PI spin begin")
            spin=ts
        elif c=='s':
            req(spin is not None and v in (0,1),"invalid PI spin end")
            spin_ns+=ts-spin; spin=None; relax+=v; spins+=1
        elif c=='Q':
            req(native is None and arm=='oldoff',"unexpected native spin path")
            native=ts
        elif c=='D':
            req(native is not None,"native wait outside slow path")
            native_wait+=1
        elif c=='q':
            req(native is not None,"unexpected native slow return")
            native_ns+=ts-native; native=None
    req(state=='running' and spin is None and native is None,'unclosed window')
    req(sleep+runnable+preempted<=wait,"off-CPU time exceeds wait")
    return dict(block=block,arm=arm,round=idx,start_ns=start,wait_ns=wait,events=n,
                out_of_window=n-len(inside),sleep_cycles=sleeps,
                switch_out_to_wake_ns=sleep,wake_to_run_ns=runnable,
                runnable_switches=preempts,runnable_offcpu_ns=preempted,
                no_sleep_wake_events=early,pi_spin_calls=spins,pi_relax_episodes=relax,
                pi_spin_path_ns=spin_ns,native_gate_waits=native_wait,native_slow_path_ns=native_ns)


def decode(p,m,b,a,index):
    base.decode(p,m,b,a,index)
    text=(p/f"{b:02}-{a}.serial.txt").read_text()
    rec={}; evs={}; raw_waits=[]
    for ln in text.splitlines():
        if 'P63P raw rwlock inversion ' in ln:
            raw_waits.extend(int(t.split(':')[0]) for t in ln.split('P63P raw rwlock inversion ')[1].split()[1:])
        if 'P63D ' not in ln: continue
        f=ln.split('P63D ',1)[1].split()
        if f[0]=='round':
            i,start,wait,n=map(int,f[1:])
            req(i==len(rec) and i<128,"round order")
            rec[i]=(start,wait,n); evs[i]=[]
        elif f[0]=='ev':
            i,j,ts,cpu=map(int,f[1:5]);c=f[5];v=int(f[6])
            req(i in rec and j==len(evs[i]),"missing/duplicate event")
            evs[i].append((ts,j,cpu,c,v))
        else:
            raise ValueError(f)
    req(len(rec)==len(raw_waits)==128 and [v[1] for v in rec.values()]==raw_waits,
        "diagnostic round vs original fixture mismatch")
    rows=[classify(evs[i],rec[i],a,b,i) for i in rec]
    raw=[dict(block=b,arm=a,round=i,event_index=j,timestamp_ns=ts,cpu=cpu,
              event=c,value=v) for i in rec for ts,j,cpu,c,v in evs[i]]
    return rows,raw


def replay(out):
    m=json.loads((out/'run.json').read_text())
    req(m['host_cpus']==[16,18,20,22] and m['smp']==base.SMP and m['append']==base.ARGS and m['accel']=='tcg','protocol')
    req(set(m['images'])==set(ARMS) and m['blocks']>=1,'arms')
    req(len({im['initrd_sha256'] for im in m['images'].values()})==1,'initrd')
    for a,(v,k) in ARMS.items():
        im=m['images'][a]
        req(base.sha(out/(a+'.config'))==im['config_sha256'],'config hash')
        cfg=base.config(out/(a+'.config'))
        req("".join('1' if cfg.get(sym)=='y' else '0' for sym in base.FLAGS)==base.BITS[a],'config bits')
        req(base.sha(out/(v+'-instrumented.sha256'))==im['source_id'],'source identity')
    req(m['images']['oldon']['config_sha256']==m['images']['newon']['config_sha256'],'PI arm configs')
    rows=[];events=[];stats=[]
    for idx,(b,a) in enumerate(order(m['blocks']),1):
        rr,ee=decode(out,m,b,a,idx);rows+=rr;events+=ee
        slept=[r for r in rr if r['sleep_cycles']]
        q=sorted(rr,key=lambda r:r['wait_ns'])[126]
        stats.append(dict(block=b,arm=a,rounds=len(rr),sleep_rounds=len(slept),
                          pi_relax_rounds=sum(r['pi_relax_episodes']>0 for r in rr),
                          pi_relax_and_sleep=sum(bool(r['pi_relax_episodes'] and r['sleep_cycles']) for r in rr),
                          native_gate_rounds=sum(r['native_gate_waits']>0 for r in rr),
                          unclassified_fast=sum(not(r['native_slow_path_ns'] or r['pi_spin_calls'] or r['sleep_cycles']) for r in rr),
                          p50_sleep_ns=statistics.median(r['switch_out_to_wake_ns'] for r in slept) if slept else '',
                          p50_wake_to_run_ns=statistics.median(r['wake_to_run_ns'] for r in slept) if slept else '',
                          p99_round=q['round'],p99_wait_ns=q['wait_ns'],p99_sleep_ns=q['switch_out_to_wake_ns'],
                          p99_wake_to_run_ns=q['wake_to_run_ns'],p99_pi_relax=q['pi_relax_episodes'],
                          p99_native_path_ns=q['native_slow_path_ns'],p99_pi_spin_path_ns=q['pi_spin_path_ns']))
    base.write_csv(out/'rounds.csv',rows);base.write_csv(out/'events.csv',events);base.write_csv(out/'boot-stats.csv',stats)
    print(f"{len(stats)} boots, {len(rows)} diagnostic rounds, {len(events)} task events")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab',type=Path);parser.add_argument('--qemu-lab',type=Path)
    parser.add_argument('--out',type=Path,required=True);parser.add_argument('--blocks',type=int,default=2)
    parser.add_argument('--replay',action='store_true');a=parser.parse_args()
    out=a.out.resolve()
    if a.replay: return replay(out)
    req(a.lab and a.qemu_lab and a.blocks>=1,'lab options')
    lab=a.lab.resolve(); out.mkdir(parents=True,exist_ok=False)
    imgs={}
    for arm,(v,k) in ARMS.items():
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            stage=Path(tmp);imgs[arm]=base.image(lab/v,k,stage)
            (stage/(k+'.config')).replace(out/(arm+'.config'))
        (out/(v+'-instrumented.sha256')).write_bytes((lab/v/'instrumented.sha256').read_bytes())
    common,env,version=base.qemu_command(a.qemu_lab.resolve(),'tcg')
    m=dict(images=imgs,qemu_args=common,qemu_version=version,blocks=a.blocks,accel='tcg',
           append=base.ARGS,smp=base.SMP,host_cpus=[16,18,20,22],watchdog_seconds=60,
           started_utc=datetime.now(timezone.utc).isoformat(),runner_sha256=base.sha(Path(__file__)))
    base.write_json(out/'run.json',m)
    for idx,(b,arm) in enumerate(order(a.blocks),1):
        im=imgs[arm];cmd=['taskset','-c','16,18,20,22',*common,'-kernel',im['kernel'],
                          '-initrd',im['initrd'],'-append',base.ARGS]
        stem=f'{b:02}-{arm}';raw=out/(stem+'.serial.txt');meta=out/(stem+'.json')
        info=dict(index=idx,block=b,arm=arm,command=cmd,status='running',
                  started_utc=datetime.now(timezone.utc).isoformat(),host_loadavg=os.getloadavg())
        base.write_json(meta,info);print('boot',stem,flush=True);t=time.monotonic()
        with raw.open('xb') as fd:
            try:
                p=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=fd,stderr=subprocess.STDOUT,env=env,timeout=60)
                info.update(status='exited',returncode=p.returncode)
            except subprocess.TimeoutExpired:
                info.update(status='watchdog',returncode=None)
        info.update(host_elapsed_s=time.monotonic()-t,serial_sha256=base.sha(raw))
        base.write_json(meta,info)
        decode(out,m,b,arm,idx)
    replay(out)


if __name__=='__main__':
    main()
