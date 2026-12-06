"""Verify one complete route observer guest and emit one row per H -> L edge."""
import argparse
import csv
import re
from pathlib import Path

def verify(path):
    text=path.read_text(errors="replace")
    def require(ok,message):
        if not ok: raise ValueError(message)
    def one(items,message):
        require(len(items)==1,message)
        return items[0]
    for marker in ("OBS_SCHED state=enabled ops=lockcoop","OBS_END_STATE state=enabled ops=lockcoop",
                   "EDGE_EXIT rc=0","EDGE_READY programs=7","OBS_SCHED_EXIT rc=0 final=disabled",
                   "P63ROUTE_DONE trials=8","reboot: Power down"):
        require(text.count(marker)==1,marker)
    require(not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at |EDGE_OVERFLOW",text),"runtime diagnostic")
    def fields(s,hexnames=()):
        return {k:int(v,16 if k in hexnames else 10) for k,v in re.findall(r"(\w+)=(-?[0-9a-f]+)\b",s)}
    trials=[fields(l.split("P63ROUTE ",1)[1]) for l in text.splitlines() if "P63ROUTE trial=" in l]
    events=[fields(l,("lock","rtm")) for l in text.splitlines() if l.startswith("EDGE i=")]
    require(len(trials)==8 and [t["trial"] for t in trials]==list(range(8)),"complete fixture")
    require([e["i"] for e in events]==list(range(len(events))) and len(events)==int(one(re.findall(r"EDGE_DONE count=(\d+)",text),"footer")),"complete recorded events")
    rows=[]
    for t in trials:
        lo,hi=t["low"],t["high"]
        beg=one([e for e in events if e["k"]==4 and e["tid"]==hi and e["target"]==lo],"actual observed waiter/owner")
        key=beg["lock"];subject=[e for e in events if e["lock"]==key and e["tid"] in (lo,hi)]
        def event(kind,tid,**fields):
            return one([e for e in subject if e["k"]==kind and e["tid"]==tid and all(e[k]==v for k,v in fields.items())],(kind,tid,fields))
        getl=event(2,lo,target=lo);enterh=event(1,hi,target=lo);end=event(5,hi,detail=0)
        up=event(6,hi,target=lo,donor=hi,old=t["base"],new=19,detail=19)
        unl=event(3,lo,target=lo)
        down=event(6,lo,target=lo,donor=0,old=19,new=t["base"],detail=-1)
        goth=event(2,hi,target=hi)
        event(3,hi,target=hi)
        require(beg["detail"]&8 and all(e["rtm"]==beg["rtm"] for e in (getl,enterh,end,unl,goth)),"same RT backend")
        require(t["class_before"]==t["class_after"]==2 and t["class_wait"]==3 and t["pi"]==1 and t["waiting"]==19 and t["after"]==t["before"]==t["base"],"fixture classes and effective priorities")
        require(getl["ns"]<=t["ns_req"]<=enterh["ns"]<=beg["ns"]<=up["ns"]<=t["ns_release"]<=t["ns_unlock"]<=unl["ns"]<=down["ns"],"donation/restore order")
        require(unl["ns"]<=end["ns"]<=goth["ns"]<=t["ns_acquire"],"owner handoff order")
        rows.append(dict(trial=t["trial"],low=lo,high=hi,subject=hex(key),backend=hex(beg["rtm"]),low_acquire_ns=getl["ns"],high_enter_ns=enterh["ns"],high_contention_ns=beg["ns"],owner_at_contention=lo,donation_ns=up["ns"],source_tid_on_donation=up["donor"],low_before=up["old"],low_boost=up["new"],low_unlock_entry_ns=unl["ns"],restore_ns=down["ns"],source_tid_on_restore=down["donor"],low_restored=down["new"],high_contention_end_ns=end["ns"],high_acquire_ns=goth["ns"],owner_at_high_return=goth["target"]))
    require(len({x["subject"] for x in rows})==1 and len({x["low"] for x in rows}|{x["high"] for x in rows})==16,"one fixture lock and unique actor IDs")
    return rows,len(events)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("serial",type=Path);p.add_argument("--csv",type=Path);a=p.parse_args()
    rows,n=verify(a.serial)
    if a.csv:
        with a.csv.open("w",newline="") as f:
            w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    print(f"{len(rows)}/8 verified direct edges; {n} recorded events")
