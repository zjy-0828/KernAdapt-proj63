#!/usr/bin/env python3
"""Join matched formal and independent results for the two primary metrics."""
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

formal, independent, out = map(Path, sys.argv[1:])
mapping = dict(old_on_off="old_gap", new_on_off="new_gap", on_new_old="on_change",
               off_new_old="off_change", normalized_on_new_old="ratio_of_ratios")
with (formal/"summary.csv").open() as f:
    primary = {(r["load"], r["metric"]):r for r in csv.DictReader(f) if r["kind"]=="rwlock"}
with (independent/"summary.csv").open() as f:
    repeat = list(csv.DictReader(f))
joined=[]
for row in repeat:
    load, metric, contrast = row["load"], row["metric"], row["contrast"]
    a=primary[load, metric]
    col=mapping[contrast]
    joined.append(dict(load=load,metric=metric,contrast=contrast,formal_blocks=a["blocks"],
        formal_paired_pct=a[col],formal_lower=a[col+"_negative"],independent_blocks=row["blocks"],
        independent_paired_pct=row["median_pct"],independent_lower=row["lower"],
        independent_min=row["minimum"],independent_max=row["maximum"]))
with out.open("x",newline="") as f:
    w=csv.DictWriter(f,fieldnames=list(joined[0]))
    w.writeheader()
    w.writerows(joined)
fmeta=[json.loads(p.read_text()) for p in formal.glob("[0-9][0-9]-*.json")]
rmeta=[json.loads(p.read_text()) for p in independent.glob("*/[0-9][0-9]-*.json")]
assert len(fmeta)==40 and len(rmeta)==48
assert len({m["serial_sha256"] for m in fmeta+rmeta})==88
end=max(datetime.fromisoformat(m["started_utc"]).timestamp()+m["host_elapsed_s"] for m in fmeta)
start=min(datetime.fromisoformat(m["started_utc"]).timestamp() for m in rmeta)
assert end<=start
print(f"Distinct serials for all 88 new boots. Nonoverlap in seconds: {start-end:.3f}")
for directory in (formal,independent):
    with (directory/"boots.csv").open() as f:
        rs=[r for r in csv.DictReader(f) if r["kind"]=="rwlock" and r["load"]=="solo"]
    wall={}
    for r in rs:
        k=r["arm"] if directory==formal else r["version"]+("on" if r["arm"]=="rwlock" else "off")
        wall.setdefault(k,[]).append(float(r["wall_ns"]))
    print(directory.name, "pooled solo ops/s", {k:round(512e9*len(v)/sum(v)) for k,v in wall.items()})
    print("direct change from pooled wall times",round(100*(sum(wall["oldon"])/sum(wall["newon"])-1),3))

