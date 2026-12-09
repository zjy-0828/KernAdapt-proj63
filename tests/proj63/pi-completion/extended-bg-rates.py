"""Recompute background arithmetic throughput over complete extended positive phases."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

root = Path(sys.argv[1])
writer = csv.writer(sys.stdout)
writer.writerow(("tag","clock_before","clock_after","wall_ns","bg0_batches","bg1_batches","bg0_batches_s","bg1_batches_s","slower_batches_s"))
for index, group in enumerate(json.loads((root/"plan.json").read_text())["groups"],1):
    if len(sys.argv)>2 and index>int(sys.argv[2]):
        break
    for pos,arm in enumerate(group,1):
        tag=f"{index:02}-{pos}-{arm}"
        raw=(root/(tag+".serial")).read_bytes()
        meta=json.loads((root/(tag+".json")).read_text())
        if not meta["boot"] or hashlib.sha256(raw).hexdigest()!=meta["sha"]:
            raise ValueError(tag)
        lines=[s for s in raw.decode().splitlines() if s.startswith("FIXTURE_MODE mode=1 ")]
        if len(lines)!=1:
            raise ValueError(tag)
        row=dict((k,int(v)) for k,v in re.findall(r"(\w+)=(\d+)",lines[0]))
        if row["n"]!=1024 or row["wall_ns"]<=0:
            raise ValueError(tag)
        work=[row["bg0_work"],row["bg1_work"]]
        rates=[round(n*1e9/row["wall_ns"],2) for n in work]
        clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\w+)",raw.decode())
        if len(clocks)!=2:
            raise ValueError(tag)
        writer.writerow((tag,*clocks,row["wall_ns"],*work,*rates,min(rates)))
