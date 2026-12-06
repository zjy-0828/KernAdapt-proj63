#!/usr/bin/env python3
"""Audit CPU1's actual R0 -> M -> R0 switches against physical read release."""
import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re

from reader_perf_serial import require, write_rows


def analyze(path):
    serial=path.read_text(errors="replace")
    require(serial.count("P63AP_DONE")==1 and serial.count("reboot: Power down")==1,"partial boot")
    events={}
    switches=defaultdict(list)
    waits={}
    for tag,line in re.findall(r"\b(P63RD EXIT|P63RD SW|P63AP L) ([0-9 ]+)\r?$",serial,re.M):
        idx,*v=map(int,line.split())
        if tag=="P63RD EXIT":
            require(idx not in events and len(v)==5,"duplicate/missing release probe")
            events[idx]=v
        elif tag=="P63RD SW":
            require(len(v)==6 and v[0]==len(switches[idx]),"switch order")
            switches[idx].append(v)
        else:
            gate,req,acq,rel,active,hw,mb,me,mw=v
            require(idx not in waits and req<=acq<=rel,"duplicate/invalid writer")
            waits[idx]=(acq-req,acq)
    require(set(waits)==set(events)==set(range(1024)) and set(switches)<=set(events),"event indexes")
    p99=sorted(waits,key=lambda i:(waits[i][0],i))[1013]
    before=inside=after=0
    at_rank=None
    for i,(g0,g1,c0,c1,n) in events.items():
        require(0<g0<=g1<=c0<=c1 and len(switches[i])==n,"physical stage order or dropped switches")
        seq=switches[i]
        pre=mid=post=False
        for leave,back in zip(seq,seq[1:]):
            _,a,prev,nxt,pp,pn=leave
            _,b,prev2,nxt2,pp2,pn2=back
            require(a<=b,"scheduler timestamp inversion")
            if (prev,nxt,pp,pn,prev2,nxt2,pp2,pn2)!=(1,2,89,54,2,1,54,89):
                continue
            pre |= g0<=a<=b<=c0 and b<=waits[i][1]
            mid |= g0<=a<=b<=g1 and b<=waits[i][1]
            post |= c1<=a<=b
        before+=pre
        inside+=mid
        after+=post
        if i==p99:
            at_rank=int(mid)
    return dict(serial=path.name,serial_sha256=sha256(path.read_bytes()).hexdigest(),requests=len(events),
                rank1014_request=p99,rank1014_wait_ns=waits[p99][0],m_pair_before_count=before,
                m_pair_inside_guard=inside,m_pair_after_count=after,rank1014_inside_guard=at_rank)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("serial",type=Path,nargs="+")
    a=p.parse_args()
    write_rows(a.out,[analyze(path) for path in a.serial])
