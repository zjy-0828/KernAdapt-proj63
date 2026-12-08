#!/usr/bin/env python3
"""Check the ordered reader drain, writer owner switch, and publication stress."""
import argparse
import csv
import re
from pathlib import Path

RB=1<<31
WB=1<<30
PHASES=(
    ("shared",RB+2,-1,-1,-1,0),
    ("drain_two",2,2,-1,2,0),
    ("last_reader",1,2,-1,2,0),
    ("late_queued",1,2,-1,4,0),
    ("writer0",WB,2,2,4,1),
    ("next_writer",WB,2,2,3,1),
    ("writer1",WB,3,3,4,2),
    ("late_admitted",RB+1,-1,-1,-1,2),
    ("idle",RB,-1,-1,-1,2),
)

def check(ok, msg):
    if not ok: raise ValueError(msg)

def records(log,tag):
    return [dict(pair.split("=",1) for pair in line.split())
            for line in re.findall(r"\b"+tag+r" ([^\r\n]+)",log)]

def audit(path, userspace_marker="P63_ARM64_USERSPACE"):
    log=path.read_text(errors="replace")
    check(not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at |possible circular locking|DEBUG_LOCKS_WARN_ON|inconsistent lock state|soft lockup|rcu: .*detected stalls|sleeping function called",log,re.I),"kernel diagnostic")
    for text in ("P63COMPAT mutex=768 rwsem=384 thread_rwlock=384 rt=0 mpi=1 spi=1 tpi=1 gpi=1 prove=1 cpus=4",userspace_marker,"reboot: Power down"):
        check(log.count(text)==1,text)
    actors=records(log,"P63ARMG_ID")
    check([(int(a["id"]),int(a["cpu"]),int(a["fifo"])) for a in actors]==[(0,1,20),(1,2,20),(2,3,45),(3,2,70),(4,1,40)],"ordered identities")
    check(len({int(a["tid"]) for a in actors})==5,"distinct tasks")
    phases=records(log,"P63ARMG")
    check(len(phases)==24*len(PHASES),"complete phase inventory")
    addr={int(x["addr"],16) for x in phases}
    check(len(addr)==1 and (next(iter(addr))&3)==0 and next(iter(addr))>0,"object address")
    sleeping=running=ready=0
    for n in range(1,25):
        for k,(name,count,owner,writer,waiter,offset) in enumerate(PHASES):
            x=phases[(n-1)*len(PHASES)+k]
            sig=(int(x["round"]),x["phase"],int(x["count"]),int(x["owner"]),int(x["writer"]),int(x["waiter"]),int(x["value"]))
            check(sig==(n,name,count,owner,writer,waiter,2*(n-1)+offset),f"phase {n} {name}")
            tag=0 if waiter<0 else (2 if waiter==4 else 3)
            check(int(x["blocker"],16)==(0 if waiter<0 else int(x["addr"],16)|tag),f"blocker {n} {name}")
            mask,top=(24,3) if name=="next_writer" else ((16,4) if waiter==4 else (0,-1))
            check((int(x["mask"]),int(x["top"]))==(mask,top),f"actual queue {name}")
            oncpu,onrq,state=(int(x[k]) for k in ("on_cpu","on_rq","state"))
            check(oncpu in (0,1) and onrq in (0,1) and state in (0,2),f"scheduler snapshot {n}")
            if waiter==2:
                check((oncpu,onrq,state)==(0,0,2),"draining writer actually asleep")
            if waiter in (3,4):
                if oncpu: running+=1
                elif onrq: ready+=1
                else:
                    check(state==2,"parked waiter state")
                    sleeping+=1
    check([(int(r["id"]),int(r["count"])) for r in records(log,"P63ARMG_DONE")]==[(i,24) for i in range(5)],"ordered completion counts")
    rows=records(log,"P63ARMG_STRESS")
    check([(int(r["id"]),int(r["cpu"]),int(r["ops"])) for r in rows]==[(0,0,768),(1,1,768),(2,2,3072),(3,3,3072)],"stress completion counts")
    for r in rows[2:]:
        check(0<int(r["interior"])<=3072 and 1<int(r["distinct"])<=min(1536,int(r["last"])),"cross-CPU reader history")
    check(records(log,"P63ARMG_PASS")==[dict(rounds="24",published="1536",lockdep="1")],"clean end")
    return dict(serial=path.name,rounds=24,checked_snapshots=len(phases),ordered_reads=72,ordered_writes=48,
                published=1536,checked_payload_reads=6144,queue_oncpu=running,queue_ready=ready,queue_asleep=sleeping,reader2_intermediate=rows[2]["interior"],
                reader3_intermediate=rows[3]["interior"],reader2_distinct=rows[2]["distinct"],reader3_distinct=rows[3]["distinct"])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("logs",type=Path,nargs="+")
    p.add_argument("--userspace-marker",choices=("P63_ARM64_USERSPACE","P63_RISCV_USERSPACE"),default="P63_ARM64_USERSPACE")
    a=p.parse_args()
    import sys
    rows=[audit(path,a.userspace_marker) for path in a.logs]
    w=csv.DictWriter(sys.stdout,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
