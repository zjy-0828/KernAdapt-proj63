#!/usr/bin/env python3
"""Partition the actual nearest-rank p99 request at each boot's public timestamps."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

from reader_perf_serial import require, write_rows


def load(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def analyze(run, out):
    out.mkdir(parents=True, exist_ok=False)
    groups=defaultdict(list)
    for row in load(run/"latency_raw.csv"):
        groups[row["boot"]].append(row)
    readers={(r["boot"],int(r["index"]),int(r["reader"])):r for r in load(run/"latency_readers.csv")}
    phases=[]
    for boot,rows in sorted(groups.items()):
        require(len(rows)==1024 and len({r["index"] for r in rows})==1024,"request inventory")
        selected=sorted(rows,key=lambda r:(int(r["wait_ns"]),int(r["index"])))[1013]
        mid_overlap=0
        for r in rows:
            r0=readers[boot,int(r["index"]),0]
            mid_overlap+=int(int(r0["pre_unlock_ns"])<int(r["mid_start_ns"])<int(r["mid_end_ns"])<
                             min(int(r["acquire_ns"]),int(r0["unlock_return_ns"])))
        r=selected
        holders=[readers[boot,int(r["index"]),n] for n in (0,1)]
        req,acq=int(r["request_ns"]),int(r["acquire_ns"])
        last=max(int(h["pre_unlock_ns"]) for h in holders)
        require(last==int(r["last_reader_pre_unlock_ns"]) and last<=acq,"phase ordering")
        cut=max(req,last)
        phases.append(dict(boot=boot,block=int(r["block"]),arm=r["arm"],index=int(r["index"]),
            requests=len(rows),m_interposed_in_r0_up=mid_overlap,rank=1014,wait_ns=acq-req,
            until_last_pre_unlock_ns=cut-req,after_last_pre_unlock_ns=acq-cut,
            r0_effective=int(holders[0]["effective_prio"]),r1_effective=int(holders[1]["effective_prio"])))
    write_rows(out/"rank-phases.csv",phases)
    require({r["arm"] for r in phases}=={"native","off","on"},"arm coverage")
    by={(r["arm"],r["block"]):r for r in phases}
    blocks=sorted({r["block"] for r in phases})
    contrasts=[]
    for src,dst in (("off","on"),("native","off"),("native","on")):
        for key in ("wait_ns","until_last_pre_unlock_ns","after_last_pre_unlock_ns","m_interposed_in_r0_up"):
            diffs=[by[dst,b][key]-by[src,b][key] for b in blocks]
            contrasts.append(dict(left=src,right=dst,metric=key,paired_median_delta=median(diffs),
                                  positive=sum(x>0 for x in diffs),negative=sum(x<0 for x in diffs),blocks=len(diffs)))
    write_rows(out/"contrasts.csv",contrasts)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    analyze(args.run,args.out)
