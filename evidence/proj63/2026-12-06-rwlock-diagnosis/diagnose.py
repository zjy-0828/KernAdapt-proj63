#!/usr/bin/env python3
"""Condition both phases on the rank of *total* H wait in each cold boot."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import statistics as st
import tarfile
from pathlib import Path

ARMS = ("base","mutex","rwsem","rwlock","group")
COMPARE = ("rwsem","rwlock")
KINDS = ("mutex","rwsem","rwlock","group")

def ensure(ok, detail):
    if not ok:
        raise ValueError(detail)

def load_files(path):
    if path.is_dir():
        return {p.name:p.read_bytes() for p in path.iterdir() if p.is_file()}
    with tarfile.open(path,"r:gz") as t:
        files = {}
        for m in t.getmembers():
            if m.isfile() and Path(m.name).parent == Path("performance"):
                name=Path(m.name).name
                ensure(name not in files, name)
                files[name]=t.extractfile(m).read()
        return files

def intersect(a,b,c,d):
    return max(0,min(b,d)-max(a,c))

def quant(v,p):
    return sorted(v)[math.ceil(len(v)*p)-1]

def emit(out,name,data):
    with (out/name).open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=data[0]); w.writeheader(); w.writerows(data)

def decode(src,k,load):
    raw=re.findall(r"\bP63P raw "+k+" "+load+r" (\d+) ([-\d: ]+)\r?$",src,re.M)
    obs=[]
    for start,encoded in raw:
        ensure(int(start)==len(obs), "offset")
        values=[tuple(map(int,r.split(":"))) for r in encoded.split()]
        ensure(len(values)==8 and all(len(r)==(5 if load=="inversion" else 1) for r in values), "width")
        obs.extend(values)
    hdr=re.findall(r"\bP63P case "+k+" "+load+r" (\d+) (\d+) (\d+)",src)
    n=128 if load=="inversion" else 512
    ensure(len(hdr)==1 and int(hdr[0][0])==len(obs)==n and int(hdr[0][1])>0,"sample count")
    return obs,int(hdr[0][1])

def run(formal,independent,out):
    out.mkdir(parents=True,exist_ok=True)
    tail=[]; boots=[]; solo=[]; pairs=[]; controls=[]; overview=[]; inventories=[]
    for batch,path in (("formal",formal),("independent",independent)):
        files=load_files(path)
        run=json.loads(files["run.json"])
        ensure(run["blocks"]==10,"10 original blocks")
        ensure({k for k in files if k.endswith(".serial.txt")}=={f"{i:02}-{a}.serial.txt" for i in range(1,11) for a in ARMS},"50 distinct serials")
        all_times={}
        for n in range(1,11):
            for arm in ARMS:
                stem=f"{n:02}-{arm}"
                b=files[stem+".serial.txt"]; s=b.decode()
                m=json.loads(files[stem+".json"])
                ensure((m["arm"],m["block"],m["returncode"],m["status"],m["serial_sha256"])==(arm,n,0,"exited",hashlib.sha256(b).hexdigest()),"serial hash/status "+stem)
                ensure(s.count("P63P done")==1 and s.count("reboot: Power down")==1,"incomplete "+stem)
                if arm not in COMPARE: continue
                ensure(s.count("P63P cfg "+("1 1 0 0" if arm=="rwsem" else "1 1 1 0"))==1,"toggle")
                for k in KINDS:
                    x,wall=decode(s,k,"solo"); v=[r[0] for r in x]
                    entry=dict(batch=batch,block=n,arm=arm,kind=k,p50_ns=quant(v,.5),p99_ns=quant(v,.99),wall_ns=wall,ops_s=len(v)*1e9/wall)
                    solo.append(entry);all_times[n,arm,k]=entry
                obs,_=decode(s,"rwlock","inversion")
                ranked=sorted(enumerate(obs),key=lambda e:(e[1][0],e[0]))
                per=[]
                for rank,(idx,(h,owner,ms,me,pri)) in enumerate(ranked,1):
                    ensure(0<=owner<=h and ms<=me and pri in (19,89),"invalid stamps")
                    a=intersect(0,owner,ms,me);bpart=intersect(owner,h,ms,me)
                    row=dict(batch=batch,block=n,arm=arm,sample=idx,rank=rank,H_ns=h,start_owner_ns=owner,owner_got_ns=h-owner,M_start_rel_ns=ms,M_end_rel_ns=me,M_pre_overlap_ns=a,M_post_overlap_ns=bpart,owner_prio=pri)
                    per.append(row)
                    if rank>=122: tail.append(row)
                for label,rr in (("all",per),("top7",per[-7:]),("top2",per[-2:]),("p99_row",[per[-2]])):
                    pre=sum(r["start_owner_ns"] for r in rr);post=sum(r["owner_got_ns"] for r in rr);total=pre+post
                    boots.append(dict(batch=batch,block=n,arm=arm,selection=label,observations=len(rr),H_sum_ns=total,pre_sum_ns=pre,post_sum_ns=post,post_share=post/total,boosted=sum(r["owner_prio"]==19 for r in rr),M_pre_count=sum(r["M_pre_overlap_ns"]>0 for r in rr),M_post_count=sum(r["M_post_overlap_ns"]>0 for r in rr),M_pre_sum_ns=sum(r["M_pre_overlap_ns"] for r in rr),M_post_sum_ns=sum(r["M_post_overlap_ns"] for r in rr)))
                uniq,same=sum(r[1][0]==ranked[-2][1][0] for r in ranked),int(ranked[-1][1][0]==ranked[-2][1][0])
                inventories.append(dict(batch=batch,block=n,arm=arm,serial_sha256=m["serial_sha256"],p99_ties=uniq,p99_equals_max=same))
        for n in range(1,11):
            off,on=[next(r for r in boots if (r["batch"],r["block"],r["arm"],r["selection"])==(batch,n,arm,"p99_row")) for arm in COMPARE]
            pairs.append(dict(batch=batch,block=n,H_off=off["H_sum_ns"],H_on=on["H_sum_ns"],pre_off=off["pre_sum_ns"],pre_on=on["pre_sum_ns"],post_off=off["post_sum_ns"],post_on=on["post_sum_ns"],delta_H=on["H_sum_ns"]-off["H_sum_ns"],delta_pre=on["pre_sum_ns"]-off["pre_sum_ns"],delta_post=on["post_sum_ns"]-off["post_sum_ns"]))
        for k in KINDS:
            for metric in ("p50_ns","p99_ns","ops_s"):
                x,y=([all_times[n,arm,k][metric] for n in range(1,11)] for arm in COMPARE)
                changes=[(v/u-1)*100 for u,v in zip(x,y)]
                controls.append(dict(batch=batch,kind=k,metric=metric,off_median=st.median(x),on_median=st.median(y),paired_delta_median_pct=st.median(changes),positive=sum(v>0 for v in changes)))
        for arm in COMPARE:
            for sel in ("all","top7","top2","p99_row"):
                rr=[r for r in boots if (r["batch"],r["arm"],r["selection"])==(batch,arm,sel)]
                N=sum(r["observations"] for r in rr)
                us=lambda col:st.median(r[col]/r["observations"]/1000 for r in rr)
                overview.append(dict(batch=batch,arm=arm,selection=sel,n=N,H_boot_mean_median_us=us("H_sum_ns"),pre_boot_mean_median_us=us("pre_sum_ns"),post_boot_mean_median_us=us("post_sum_ns"),post_share_boot_median_pct=100*st.median(r["post_share"] for r in rr),boosted=sum(r["boosted"] for r in rr),M_pre_count=sum(r["M_pre_count"] for r in rr),M_post_count=sum(r["M_post_count"] for r in rr),M_pre_boot_mean_median_us=us("M_pre_sum_ns"),M_post_boot_mean_median_us=us("M_post_sum_ns")))
    for name,data in (("tail-samples.csv",tail),("selection-by-boot.csv",boots),("same-rank-pairs.csv",pairs),("solo-by-boot.csv",solo),("solo-controls.csv",controls),("tail-overview.csv",overview),("serial-identities.csv",inventories)):
        emit(out,name,data)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("formal",type=Path);p.add_argument("independent",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();run(a.formal,a.independent,a.out)
