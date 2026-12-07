#!/usr/bin/env python3
"""Verify the four configurations and report cold-boot statistics from raw serials."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

ARMS=("plain","coop","pi","both")
ORDERS=(("plain","coop","both","pi"),("coop","pi","plain","both"),
        ("pi","both","coop","plain"),("both","plain","pi","coop"))

def need(ok,why):
    if not ok:raise ValueError(why)

def write_csv(path,rows):
    with path.open("x",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]); w.writeheader(); w.writerows(rows)

def one(pattern,s):
    hits=re.findall(pattern,s,re.M)
    need(len(hits)==1,pattern)
    return hits[0]

def main(run,out):
    out.mkdir(parents=True,exist_ok=False)
    m=json.loads((run/"manifest.json").read_text())
    need(not m["pilot"] and tuple(map(tuple,m["rows"]))==ORDERS and m["profile"]=="futex","protocol")
    need(m["kernel_sha"]["plain"]==m["kernel_sha"]["coop"] and
         m["kernel_sha"]["pi"]==m["kernel_sha"]["both"]!=m["kernel_sha"]["plain"],"kernels")
    metrics=[]; trials=[]; solos=[]; seen=set(); last=m["utc"]
    for block,order in enumerate(ORDERS,1):
        for idx,arm in enumerate(order):
            stem=f"{block:02d}-{arm}"
            r=json.loads((run/(stem+".json")).read_text())
            raw=(run/(stem+".serial.txt")).read_bytes()
            digest=sha256(raw).hexdigest()
            need(r["sha256"]==digest and digest not in seen and
                 r["exit"]==0 and r["complete"] and not r["errors"],stem+" status/hash")
            seen.add(digest)
            need(last<=r["utc"]<=r["end_utc"],stem+" sequence"); last=r["end_utc"]
            need((r["arm"],r["block"])==(arm,block),"arm ID")
            bid=m["id"]+"-"+stem; scx=arm in ("coop","both"); pi=arm in ("pi","both")
            s=raw.decode(errors="replace").replace("\r","")
            need("ROUTE_BOOT id="+bid+" arm="+arm+" profile=futex state=disabled cpus=0-3 clock=hpet" in s,"boot identity")
            need(f"ROUTE_DONE id={bid} arm={arm} active={'enabled' if scx else 'disabled'} final=disabled" in s,"shutdown state")
            need(s.count("reboot: Power down")==1 and s.count("P63ROUTE_DONE trials=8")==1,"partial boot")
            need(s.count("ROUTE_ATTACHED ops=lockcoop seq=1")==int(scx) and r["attached"]==scx,"SCX state")
            solo = [dict((k, int(v,16) if k=="lock" else int(v)) for k,v in
                         (item.split("=") for item in line.split()))
                    for line in re.findall(r"\bP63SOLO (batch=[^\n]+)",s)]
            need([v["batch"] for v in solo]==list(range(6)) and
                 len({v["lock"] for v in solo})==1, "solo workload identity")
            for v in solo:
                need(v["class"]==1+int(scx) and v["locked"]==0 and v["ops"]==32768
                     and v["cpu_ns"]>0 and v["wall_ns"]>0, "completed uncontended batches")
                solos.append(dict(arm=arm,block=block,**v,wall_per_pair=v["wall_ns"]/v["ops"],
                                  cpu_per_pair=v["cpu_ns"]/v["ops"]))
            txt=re.findall(r"\bP63ROUTE (trial=[^\n]+)",s)
            need(len(txt)==8,"trial count")
            sub=[]
            for i,t in enumerate(txt):
                d={k:int(v) for k,v in (kv.split("=",1) for kv in t.split())}
                need((d["trial"],d["pi"],d["base"],d["before"],d["after"])==(i,int(pi),120,120,120),"PI/base restore")
                need((d["class_before"],d["class_wait"],d["class_after"],d["waiting"])==
                     (1+int(scx),3 if pi else 1+int(scx),1+int(scx),19 if pi else 120),"actual classes/prio")
                need(d["low"]!=d["high"] and min(d["low"],d["high"])>0 and
                     (d["low_chk"],d["med_chk"])==(3777572519,4054221959),"roles/work")
                req,release,work,unlock,acq,mid=[d["ns_"+k] for k in ("req","release","low","unlock","acquire","medium_end")]
                need(req<=release<=work<=unlock<=acq and release<=mid,"monotonic")
                # No time threshold or exclusion on timing values.
                sub.append(dict(block=block,arm=arm,**d,release_to_acquire_ns=acq-release,
                      public_write_wait_ns=acq-req,low_finished_before_mid=int(unlock<mid),
                      mid_finished_before_low_work=int(mid<=work)))
            trials.extend(sub)
            bench=one(r"^ROUTE_CONVOY_BEGIN\n([\s\S]*?)^ROUTE_CONVOY_END$",s)
            labels={"throughput":"Throughput","p99_bin_us":"Lock wait p99","zero_workers":"Zero-progress thr",
                    "jain":"Jain fairness","min_ops":"Ops/thread min","max_ops":"Ops/thread max",
                    "total_ops":"Total ops","max_wait_us":"Lock wait max"}
            fields={key:float(one("^"+re.escape(label)+r"\s*:\s*([0-9.]+)(?: |$)",bench)) for key,label in labels.items()}
            need(fields["throughput"]>0 and 0<fields["jain"]<=1 and fields["total_ops"]>=8*fields["min_ops"],"convoy")
            short=nest=strong=0
            if scx:
                z=one(r"^final aggregate counters:\n([\s\S]*?)(?=EXIT:|ROUTE_DONE)",s)
                nest,short,strong,_=map(int,one(r"^path actions nest/short/strong/boost_denied=(\d+)/(\d+)/(\d+)/(\d+)",z))
            metrics.append(dict(solo_wall_ns=median(v["wall_ns"]/v["ops"] for v in solo[1:]),
                solo_cpu_ns=median(v["cpu_ns"]/v["ops"] for v in solo[1:]),block=block,position=idx+1,arm=arm,**fields,nest=nest,short=short,strong=strong,
                count=len(sub),lo_first=sum(d["low_finished_before_mid"] for d in sub),mid_first=sum(d["mid_finished_before_low_work"] for d in sub),
                release_to_h_us=median(d["release_to_acquire_ns"] for d in sub)/1000,
                request_to_h_us=median(d["public_write_wait_ns"] for d in sub)/1000))
    write_csv(out/"solo-batches.csv",solos)
    write_csv(out/"per-trial.csv",trials); write_csv(out/"per-boot.csv",metrics)
    fields=("solo_wall_ns","solo_cpu_ns","throughput","p99_bin_us","jain","min_ops","max_wait_us","release_to_h_us","request_to_h_us","nest","short")
    totals=[]
    for arm in ARMS:
        rr=[r for r in metrics if r["arm"]==arm]
        totals.append(dict(arm=arm,cold_boots=len(rr),trials=sum(r["count"] for r in rr),
            low_first=sum(r["lo_first"] for r in rr),mid_first=sum(r["mid_first"] for r in rr),
            zero_worker_boots=sum(r["zero_workers"]>0 for r in rr),**{k:median(r[k] for r in rr) for k in fields}))
    write_csv(out/"by-arm.csv",totals)
    by={(r["block"],r["arm"]):r for r in metrics}; deltas=[]
    for left,right in (("plain","coop"),("pi","both"),("plain","pi"),("coop","both"),("plain","both")):
        for k in fields[:-2]:
            a=[by[b,left][k] for b in range(1,5)]; b=[by[i,right][k] for i in range(1,5)]
            vals=[100*(y/x-1) for x,y in zip(a,b) if x]
            if vals:deltas.append(dict(left=left,right=right,metric=k,n=len(vals),median_pct=median(vals),
                                 min_pct=min(vals),max_pct=max(vals),positive=sum(v>0 for v in vals)))
    write_csv(out/"paired.csv",deltas)
    interactions=[]
    for b in range(1,5):
        a,c,p,cp=[by[b,arm]["throughput"] for arm in ARMS]
        interactions.append(dict(block=b,scx_native_pct=100*(c/a-1),scx_pi_pct=100*(cp/p-1),
                    interaction_ratio_minus_one_pct=100*((cp/p)/(c/a)-1)))
    write_csv(out/"interaction.csv",interactions)
    print(f"Verified {len(seen)} independent guest boots, {len(trials)} kernel mutex trials, {len(metrics)} original convoy runs.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();main(a.run,a.out)
