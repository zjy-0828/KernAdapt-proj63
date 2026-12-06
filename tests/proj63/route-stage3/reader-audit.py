#!/usr/bin/env python3
"""Independently derive each active holder and PI recipient from public-call phases."""
import argparse
import csv
import re
from pathlib import Path

CASES = {
    "forward": (0,0), "reverse": (0,1), "swapped": (1,1),
    "cancel_both": (0,0), "cancel_remaining": (0,0), "capacity": (0,0), "plain": (0,0),
}
BASE = [89,69,19]
def check(ok, why):
    if not ok:
        raise ValueError(why)

def records(serial,tag):
    found=[]
    for line in re.findall(r"\b"+tag+r" ([^\r\n]+)",serial):
        r={}
        for item in line.split():
            k,v=item.split("=",1)
            check(k not in r, "duplicate field "+k)
            r[k]=v
        found.append(r)
    return found

def audit(text,arm,release=None, *, lockdep=False, blocker=False):
    auto = arm=="on"
    check(not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at |possible circular locking|possible recursive locking|DEBUG_LOCKS_WARN_ON|inconsistent lock state|soft lockup|rcu: .*detected stalls|sleeping function called",text,re.I),"kernel fault")
    start=records(text,"P63AR_BEGIN")
    check(len(start)==1 and (int(start[0]["backend"]),int(start[0]["auto"]),int(start[0]["cpu"]))==(int(arm!="native"),int(auto),0),"arm identity / controller")
    if release is not None: check(start[0]["kernel"]==release,"actual booted kernel release")
    check(records(text,"P63AR_PASS")==[{"cases":"7","lockdep":str(int(lockdep)),"affinity_restored":"1"}],"final result")
    ends=records(text,"P63AR_END")
    check([(r["case"],r["clean"]) for r in ends]==[(c,"1") for c in CASES],"clean case sequence")
    dataset={t:records(text,t) for t in ("P63AR_ID","P63AR","P63AR_DONE","P63AR_CANCEL")}
    for rr in dataset.values():
        check(all(r["case"] in CASES for r in rr),"unrecognized case")
    results=[]
    for case,(first,release) in CASES.items():
        rr={k:[r for r in v if r["case"]==case] for k,v in dataset.items()}
        ids=rr["P63AR_ID"]
        check([(int(r["role"]),int(r["cpu"]),int(r["policy"]),int(r["fifo"]),int(r["base"])) for r in ids]==[(0,1,1,10,89),(1,2,1,30,69),(2,3,1,80,19)],case+" scheduling")
        tids=[int(r["tid"]) for r in ids]
        check(len(set(tids))==3 and min(tids)>0,case+" subjects")
        enabled=auto and case!="plain"; capacity=case=="capacity"; cancel=case.startswith("cancel"); partial=case=="cancel_remaining"
        phases=["shared","waiting"]
        if partial: phases+=["one_before_cancel"]
        if cancel: phases+=["cancelled","retry_waiting"]
        if not partial: phases+=["one"]
        if capacity: phases+=["overflow_only"]
        phases+=["exclusive","idle"]
        states=rr["P63AR"]
        check([r["phase"] for r in states]==phases,case+" phase inventory")
        addr={int(r["addr"],16) for r in states}
        check(len(addr)==1 and min(addr)>0 and min(addr)%4==0,case+" lock address")
        active=[first,1-first]
        for phase,r in zip(phases,states):
            if phase in ("one_before_cancel","one"): active.remove(release)
            if phase in ("overflow_only","exclusive","idle"): active.clear()
            waiting=phase in ("waiting","one_before_cancel","retry_waiting","one","overflow_only")
            extra=capacity and phase not in ("exclusive","idle")
            write=phase=="exclusive"
            check((int(r["r0"]),int(r["r1"]),int(r["x"]),int(r["w"]))==(int(0 in active),int(1 in active),int(extra),int(write)),case+"/"+phase+" live holders")
            check((int(r["read"]),int(r["write"]),int(r["locked"]))==(len(active)+int(extra),int(write),int(bool(active) or extra or write)),case+"/"+phase+" occupancy")
            if write: check(int(r["owner"])==2,case+" actual exclusive owner")
            elif arm!="native": check(int(r["owner"])==-1,case+"/"+phase+" exclusive owner must be NULL")
            check(int(r["in_call"])==int(waiting),case+"/"+phase+" calling writer")
            if waiting:
                kill=cancel and phase in ("waiting","one_before_cancel")
                check((int(r["ws"]),int(r["wcpu"]),int(r["wrq"]))==((258 if kill else 2),0,0),case+"/"+phase+" writer actually asleep")
                check(int(r["blocker"],16)==(0 if kill or not blocker else min(addr)|3),case+"/"+phase+" writer blocker")
            expected=list(BASE)
            target=active[0] if waiting and active and enabled else -1
            if target!=-1: expected[target]=19
            check([int(r[k]) for k in ("b0","b1","bw")]==BASE,case+"/"+phase+" base")
            effective=[int(r[k]) for k in ("e0","e1","ew")]
            check(effective==expected,f"{case}/{phase} effective {effective} expected {expected}")
            expected_slots = tuple((i if i in active else -1) for i in (first,1-first)) if enabled else (-9,-9)
            recorded_slots=tuple(int(r[k]) for k in ("slot0","slot1"))
            guards=tuple(int(r[k]) for k in ("guard0","guard1"))
            wait_slot=(expected_slots.index(target) if target>=0 else -1) if enabled else -9
            check(recorded_slots==expected_slots and guards==expected_slots and int(r["wait_slot"])==wait_slot,
                  f"{case}/{phase} slot records/guard owners/actual PI wait object {recorded_slots} {guards} {r['wait_slot']}")
            if capacity:
                x=records(text,"P63AR_EXTRA")
                check(len(x)==1 and int(r["xtid"])==int(x[0]["tid"]) and int(x[0]["tid"]) not in tids and (int(x[0]["cpu"]),int(x[0]["fifo"]))==(0,15) and (int(r["xb"]),int(r["xe"]))==(84,84),"overflow reader identity/priority")
            observed_recipient=next((i for i in (0,1) if effective[i] != BASE[i]),-1)
            results.append(dict(arm=arm,case=case,phase=phase,readers=r["read"],writers=r["write"],writer_asleep=int(waiting),R0_eff=effective[0],R1_eff=effective[1],W_eff=effective[2],recorded_PI_recipient=observed_recipient,blocker=r["blocker"],slot0=r["slot0"],slot1=r["slot1"],guard0=r["guard0"],guard1=r["guard1"],writer_wait_slot=r["wait_slot"],exclusive_owner=r["owner"],writer_state=r["ws"],writer_on_cpu=r["wcpu"],writer_on_rq=r["wrq"]))
        cancels=rr["P63AR_CANCEL"]
        check([(int(r["tid"]),int(r["rc"]),int(r["pending"])) for r in cancels]==([(tids[2],-4,0)] if cancel else []),case+" cancel signal / errno")
        done=rr["P63AR_DONE"]
        check([(int(r["role"]),int(r["attempts"]),int(r["acquired"]),int(r["rc"]),int(r["eff"]),int(r["base"])) for r in done]==[(i,1+int(i==2 and cancel),1,(-4 if i==2 and cancel else 0),BASE[i],BASE[i]) for i in range(3)],case+" counts, retry, final priority")
    extra=records(text,"P63AR_EXTRA_DONE");x=records(text,"P63AR_EXTRA")
    check(len(extra)==1 and extra[0]["tid"]==x[0]["tid"] and tuple(int(extra[0][v]) for v in ("attempts","acquired","eff","base"))==(1,1,84,84),"overflow reader completion")
    tr=records(text,"P63AR_TRANSFER")
    check([r["case"] for r in tr]==["try_transfer","ordinary_transfer"],"transfer cases")
    for r in tr:
        ordinary=r["case"]=="ordinary_transfer"
        check(int(r["acquire_tid"])!=int(r["release_tid"]) and min(int(r[k]) for k in ("acquire_tid","release_tid"))>0,"different transfer endpoints")
        check(tuple(int(r[k]) for k in ("acquire_cpu","release_cpu","try_read","companion","pre_write_try","tracked","after_write","clean"))==(2,0,int(not ordinary),int(ordinary),0,(0 if auto else -1),1,1),"transferred hold, original task exited, companion progress, flags")
    return results

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("arm",choices=("native","off","on"));p.add_argument("serial",type=Path)
    p.add_argument("--release",help="require this exact kernel release")
    a=p.parse_args(); data=audit(a.serial.read_text(errors="replace"),a.arm,a.release)
    import sys
    w=csv.DictWriter(sys.stdout,fieldnames=data[0]);w.writeheader();w.writerows(data)
