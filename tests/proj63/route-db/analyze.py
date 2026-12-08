"""Reconstruct database comparisons from independent guest serials."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median, pstdev

ARMS = ("plain", "coop", "pi", "both", "legacy", "sensor")
METRICS = ("tps", "p50_ms", "p95_ms", "p99_ms", "max_ms", "jain", "min_commits", "max_commits", "retries")
CHECKSUMS = [835945575, 502595463, 2223615912, 2897332151]
EXPECTED_KERNELS = {"native": "705034521b6a2a2fb696918c1e02b3e3b55596aa55438e42935398e580948d32",
                    "pi": "07f9a0fdbd2a53a941fe010839e76487558c76bafa5a8b385ea8f68c241a4d5e"}
CPIO = "2a41484d39ac3a1e8a018281bf9bfa1146b776d0d7e8250af9793071467292e6"


def need(test, why):
    if not test:
        raise ValueError(why)


def only(pattern, text):
    values = re.findall(pattern, text, re.M)
    need(len(values) == 1, f"{pattern}: {len(values)} matches")
    return values[0]


def table(path, rows):
    with path.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def hist_quantile(hist, n, probability):
    target = max(1, math.floor(n*probability+0.5))
    total = 0
    for center, count in hist:
        total += count
        if total >= target:
            return center
    raise ValueError("incomplete histogram")


def boot(path, block=0, position=0, *, image_identity=None, candidate_opts=None):
    meta = json.loads((path/"boot.json").read_text())
    raw = (path/"serial.txt").read_bytes()
    text = raw.decode().replace("\r", "")
    # UART can interleave a complete stock clocksource printk inside userspace output.
    # Removing only this known kernel prefix and its own terminating newline
    # restores the original bytes on the two sides. Keep the source serial intact.
    text = re.sub(r"\[\s*\d+\.\d{6}\] clocksource:[^\n]*\n", "", text)
    arm = meta["arm"]
    scx = arm not in ("plain", "pi")
    state = "enabled" if scx else "disabled"
    kernel = "native" if arm in ("plain", "coop") else "pi"
    need(meta["valid"] and meta["rc"] == 0 and
         hashlib.sha256(raw).hexdigest() == meta["serial_sha256"], "boot/serial identity")
    expected_kernel, expected_cpio = image_identity or (EXPECTED_KERNELS[kernel], CPIO)
    need((meta["image_sha256"], meta["initrd_sha256"]) == (expected_kernel, expected_cpio), "common image and kernel contrast")
    guestid = meta["id"]
    need(text.count(f"P63DB_BOOT id={guestid} arm={arm} cpus=0-3 clock=hpet kernel=6.18.0") == 1 and
         text.count(f"P63DB_DONE id={guestid} arm={arm} active={state} final=disabled clock=hpet") == 1 and
         text.count("reboot: Power down") == 1, "startup/final state and clocksource")
    need("P63DB_FAIL" not in text and "Kernel panic" not in text, "failure markers")
    opts = candidate_opts if candidate_opts is not None else {"plain": "", "coop": "", "pi": "", "legacy": "", "both": "--mutex-pi",
            "sensor": "--mutex-pi --sensor-only", "trace": "--mutex-pi-trace"}[arm]
    need(only(r"^P63DB_SCHED arm=\S+ state=(\S+) opts=(.*)$",text) == (state,opts), "actual scheduler")
    need("/lib64/ld-linux-x86-64.so.2" in text and "/lib/x86_64-linux-gnu/libc.so.6" in text and
         "10.6.7-MariaDB-2ubuntu1\t1\t50331648" in text and "sysbench 1.0.20" in text, "guest SQL ABI")
    need(re.findall(r"^P63DB_COUNTS phase=(initial|end) rows=([0-9\t]+)",text,re.M) ==
         [("initial","2000\t2000\t2000\t2000"),("end","2000\t2000\t2000\t2000")], "real data cardinality")
    sums = re.findall(r"^sbtest\.sbtest([1-4])\s+(\d+)$", text, re.M)
    need(sums == [(str(i+1),str(v)) for i,v in enumerate(CHECKSUMS)], "post-warm table checksums")
    warm = only(r"^P63DB_WARM_BEGIN\n([\s\S]*?)^P63DB_WARM_END$", text)
    need(int(only(r"^\s*transactions:\s+(\d+)",warm))==32 and
         int(only(r"^\s*ignored errors:\s+(\d+)",warm))==0, "fixed warm-up")
    bench = only(r"^P63DB_RAW_BEGIN\n([\s\S]*?)^P63DB_RAW_END$", text)
    n, tps = only(r"^\s*transactions:\s+(\d+)\s+\(([\d.]+) per sec\.\)", bench)
    n, tps = int(n), float(tps)
    duration = float(only(r"^\s*total time:\s+([\d.]+)s",bench))
    need(int(only(r"^\s*total number of events:\s+(\d+)",bench))==n and 5.99 <= duration < 12, "event count/time")
    # sysbench TPS uses a separate wall timer from the displayed general timer.
    ws = [(int(t),int(v)) for t,v in re.findall(r"P63CLIENT id=(\d+) commits=(\d+)",bench)]
    need(sorted(t for t,v in ws)==list(range(8)) and sum(v for t,v in ws)==n, "worker-to-commit reconciliation")
    ws=sorted(ws)
    counts=[v for _,v in ws]
    avg, sd = map(float, only(r"^\s*events \(avg/stddev\):\s*([\d.]+)/([\d.]+)",bench))
    need(abs(avg-n/8)<0.00006 and abs(sd-pstdev(counts))<=0.00501, "worker variability")
    hist = [(float(v),int(c)) for v,c in re.findall(r"^\s*([\d.]+)\s+\|[ *]*?\s+(\d+)\s*$",bench,re.M)]
    need(sum(c for _,c in hist)==n and sorted(hist)==hist, "complete original histogram")
    p50,p95,p99 = (hist_quantile(hist,n,x) for x in (.5,.95,.99))
    measured_p99=float(only(r"^\s*99th percentile:\s+([\d.]+)",bench))
    need(abs(p99-measured_p99)<=0.00551, f"p99 histogram consistency: {p99} vs {measured_p99}")
    minimum, average, maximum = (float(only(r"^\s*"+name+r":\s+([\d.]+)",bench)) for name in ("min","avg","max"))
    retries=int(only(r"^\s*ignored errors:\s+(\d+)",bench))
    codes=[(int(t),int(e),int(c)) for t,e,c in re.findall(r"P63RETRY id=(\d+) errno=(\d+) count=(\d+)",bench)]
    need(all(0<=t<8 and c>0 for t,e,c in codes) and sum(c for t,e,c in codes)==retries, "per-worker retry reconciliation")
    reconnects=int(only(r"^\s*reconnects:\s+(\d+)",bench))
    read,write,other,total = (int(only(r"^\s*"+name+r":\s+(\d+)\s*$",bench)) for name in ("read","write","other","total"))
    need(read+write+other==total and 14*n<=read<=14*(n+retries) and 6*n<=write+other<=6*(n+retries) and 20*n<=total<=20*(n+retries), "complete OLTP statement mix")
    q, qps = only(r"^\s*queries:\s+(\d+)\s+\(([\d.]+) per sec\.\)", bench)
    qps=float(qps)
    need(int(q)==total and max(n/(tps+.00501),total/(qps+.00501)) <=
         min(n/(tps-.00501),total/(qps-.00501)), "shared SQL throughput interval")
    nest=short=strong=denied=donated=restored=0
    if scx:
        final=only(r"^final aggregate counters:\n([\s\S]*?)^P63DB_SCX_END$",text)
        nest,short,strong,denied=map(int,only(r"^path actions nest/short/strong/boost_denied=(\d+)/(\d+)/(\d+)/(\d+)",final))
        if arm=="sensor":need(nest==short==strong==0,"sensor actually suppressed actions")
        if arm in ("both","sensor","trace") or arm.startswith("candidate-"):
            donated,restored=map(int,only(r"^MUTEX_PI_TOTAL donated=(\d+) restored=(\d+)",final))
    clock_marks=re.findall(r"^P63DB_MARK name=(begin|end) uptime=([\d.]+)",text,re.M)
    need(len(clock_marks)==2 and clock_marks[0][0]=="begin" and clock_marks[1][0]=="end","timing envelope")
    row=dict(block=block,position=position,arm=arm,commits=n,tps=tps,seconds=duration,p50_ms=p50,p95_ms=p95,p99_ms=measured_p99,
             min_ms=minimum,avg_ms=average,max_ms=maximum,jain=n*n/(8*sum(x*x for x in counts)),
             min_commits=min(counts),max_commits=max(counts),zero_clients=counts.count(0),
             retries=retries,retry_1213=sum(c for _,e,c in codes if e==1213),reconnects=reconnects,
             reads=read,writes=write,other=other,total_queries=total,
             read_minus_14n=read-14*n,write_minus_4n=write-4*n,other_minus_2n=other-2*n,total_minus_20n=total-20*n,
             whole_boot_nest=nest,whole_boot_short=short,whole_boot_strong=strong,whole_boot_denied=denied,
             whole_boot_donations=donated,whole_boot_restores=restored,serial_sha256=meta["serial_sha256"])
    clients=[dict(block=block,arm=arm,client=t,commits=v) for t,v in ws]
    bins=[dict(block=block,arm=arm,log_bin_center_ms=v,events=c) for v,c in hist]
    return row,clients,bins


def main(source,out):
    plan=json.loads((source/"plan.json").read_text())
    expected=[[ARMS[(i+x)%6] for x in [0,1,5,2,4,3]] for i in range(6)]
    need(plan["rows"]==expected and plan["cpus"]=="12,14,16,18" and plan["initrd"]==CPIO,"predeclared design")
    expected_dirs={f"{i:02d}-{j:02d}-{arm}" for i,group in enumerate(expected,1) for j,arm in enumerate(group,1)}
    need({p.name for p in source.iterdir() if p.is_dir()}==expected_dirs, "missing or unexpected formal directories")
    rows=[]; clients=[]; bins=[]; last=plan["utc"]; seen_ids=set()
    for b,group in enumerate(expected,1):
        for i,arm in enumerate(group,1):
            path=source/f"{b:02d}-{i:02d}-{arm}"
            meta=json.loads((path/"boot.json").read_text())
            need(meta["arm"]==arm and meta["tag"]==path.name and meta["id"]==f"{source.name}-{path.name}"
                 and meta["id"] not in seen_ids, "arm/tag/boot identity")
            seen_ids.add(meta["id"])
            need(last<=meta["start"]<=meta["end"] and meta["hostcpus"]==plan["cpus"], "sequence/affinity")
            last=meta["end"]
            r,c,h=boot(path,b,i);rows.append(r);clients.extend(c);bins.extend(h)
    need(len({r["serial_sha256"] for r in rows})==36, "duplicate boots")
    out.mkdir(exist_ok=False)
    table(out/"boots.csv",rows); table(out/"clients.csv",clients); table(out/"histograms.csv",bins)
    summary=[]
    for arm in ARMS:
        rs=[r for r in rows if r["arm"]==arm]
        summary.append(dict(arm=arm,boots=len(rs),transactions=sum(r["commits"] for r in rs),
                     **{k:median(r[k] for r in rs) for k in METRICS},
                     total_retries=sum(r["retries"] for r in rs),total_1213=sum(r["retry_1213"] for r in rs),
                     zero_client_boots=sum(r["zero_clients"]>0 for r in rs)))
    table(out/"by-arm.csv",summary)
    pairs=[];effects=[]; idx={(r["block"],r["arm"]):r for r in rows}
    for left,right in (("plain","coop"),("plain","pi"),("plain","both"),("pi","both"),
                       ("coop","both"),("legacy","both"),("sensor","both"),("pi","legacy")):
        for k in METRICS[:-1]:
            values=[]
            for b in range(1,7):
                a,z=idx[b,left][k],idx[b,right][k]
                delta=100*(z/a-1)
                values.append(delta)
                pairs.append(dict(left=left,right=right,metric=k,block=b,a=a,b=z,pct=delta))
            effects.append(dict(left=left,right=right,metric=k,n=6,median_pct=median(values),min_pct=min(values),max_pct=max(values),
                                increased=sum(x>0 for x in values),decreased=sum(x<0 for x in values)))
    table(out/"pairs.csv",pairs); table(out/"effects.csv",effects)
    print("36 cold boots, 288 clients, all raw histograms and fixed-checksum warm-ups verified")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("source",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();main(a.source,a.out)
