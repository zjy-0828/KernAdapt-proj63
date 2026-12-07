"""Verify the absence of a placement callback during a pinned public mutex handoff."""
import csv
from decimal import Decimal
import hashlib
import json
import re
import sys
from pathlib import Path

from audit import inspect as check_userspace
from audit import require, one


def numbers(s):
    return {k:int(v,16 if k in ('lock','backend') else 10)
            for k,v in re.findall(r'(\w+)=([0-9a-f]+)(?:\s|$)',s)}


def inspect_kernel(text, pi):
    require('MUTEX_PI_STATUS lost=0 map_failed=0' in text,'complete PI stream')
    if 'TRACE_SHA256' in text:
        text=text.replace('\r\n','\n')
        payload=one(re.findall(r'\nTRACE_BEGIN\n(.*?)TRACE_END\n',text,re.S),'one trace frame')
        expected=one(re.findall(r'^([0-9a-f]{64}) TRACE_SHA256$',text,re.M),'trace sha')
        require(hashlib.sha256(payload.encode()).hexdigest()==expected,'trace integrity')
    require(len(check_userspace(text))==8,'direct and fallback controls')
    events=[numbers(s) for s in text.splitlines() if s.startswith('MUTEX_PI ns=')]
    cases=[numbers(s) for s in text.splitlines() if 'P63ROUTE trial=' in s]
    require([c['trial'] for c in cases]==list(range(8)), 'all trials')
    trace=[]
    for line in text.splitlines():
        m=re.search(r'\[(\d+)\]\s+\S+\s+(\d+\.\d+): (.*)',line)
        if m:
            trace.append((int(Decimal(m[2])*10**9),int(m[1]),m[3]))
    rows=[]
    for c in cases:
        low,high=c['low'],c['high']
        edge=[e for e in events if e.get('owner')==low and e.get('waiter')==high]
        wait=one([e for e in edge if e['kind']==1],'actual wait')
        got=one([e for e in edge if e['kind']==5 and e['result']==high],'actual owner')
        key=wait['lock']
        require(key==got['lock'] and wait['backend']==got['backend']==key and
                c['ns_req']<=wait['ns']<=c['ns_release']<=c['ns_unlock']<=got['ns']<=c['ns_acquire'], 'same-lock lifetime')
        require(c['pi']==int(pi) and c['class_before']==c['class_after']==2 and c['before']==c['after']==120
                and c['waiting']==(19 if pi else 120) and c['class_wait']==(3 if pi else 2), 'read current class')
        ds=[e for e in edge if e['kind']==2 and e['lock']==key and e['donor']==high and e['before']==120 and e['after']==19]
        rs=[e for e in edge if e['kind']==3 and e['lock']==key and e['donor']==0 and e['before']==19 and e['after']==120]
        require(len(ds)==len(rs)==int(pi),'direct donation and restoration')
        if pi:
            require(wait['ns']<=ds[0]['ns']<=c['ns_release']<=c['ns_low']<=c['ns_unlock']<=rs[0]['ns'],'real donation window')
        low_run=[(t,cpu) for t,cpu,s in trace if f'next_comm=p63route/L next_pid={low} next_prio={c["waiting"]}' in s and c['ns_release']-1000<=t<=c['ns_low']+1000]
        high_run=[(t,cpu) for t,cpu,s in trace if f'next_comm=p63route/H next_pid={high} next_prio=19' in s and c['ns_unlock']-1000<=t<=c['ns_acquire']+1000]
        require(low_run and high_run and all(cpu==1 for _,cpu in low_run) and all(cpu==2 for _,cpu in high_run),'actual handoff CPUs')
        for tid in (low,high):
            history=[t for t,_,s in trace if f'NSELECT tid={tid} ' in s]
            require(any(t<c['ns_req']-1000 for t in history),'same task positive entry before binding')
            require(not any(c['ns_req']-1000<=t<=c['ns_acquire']+1000 for t in history),'unexpected SCX select inside handoff')
        rows.append((c['trial'],hex(key),low,high,c['class_wait'],c['waiting'],low_run[0][1],high_run[0][1]))
    return rows


if __name__=='__main__':
    writer=csv.writer(sys.stdout)
    writer.writerow('boot trial lock low high held_class held_prio owner_cpu successor_cpu'.split())
    for boot in sorted(Path(sys.argv[1]).iterdir()):
        raw=(boot/'serial.txt').read_bytes()
        meta=json.loads((boot/'boot.json').read_text())
        require(meta['exit']==0 and hashlib.sha256(raw).hexdigest()==meta['serial_sha'],'serial integrity')
        for row in inspect_kernel(raw.decode(),boot.name.endswith('-pi')):
            writer.writerow([boot.name,*row])
