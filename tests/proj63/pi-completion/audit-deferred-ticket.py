"""Verify four pressure-gate smoke boots against the intended scheduler binaries."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

root, original = map(Path,sys.argv[1:])
out=csv.writer(sys.stdout)
out.writerow(("build","load","clock_before","clock_after","negative_hits","positive_hits","cpu_per_request_ns","bg0_batches","bg1_batches","zero_bg0","zero_bg1","max_observed_gap_ns"))
for build,tool in (("orig",original),("defer",root)):
    sha=hashlib.sha256((tool/"tool/scx_lockcoop").read_bytes()).hexdigest()
    for load in ("spare","busy"):
        run=root/f"{build}-{load}-on-test"
        raw=(run/"01-1-f.serial").read_bytes()
        meta=json.loads((run/"01-1-f.json").read_text())
        plan=json.loads((run/"plan.json").read_text())
        text=raw.decode()
        if not (meta["boot"] and hashlib.sha256(raw).hexdigest()==meta["sha"] and
                plan["inputs"]["progress"]==sha and sha+"  /progress" in text and
                "RQ_BACKLOG_GATE enabled=1" in text):
            raise ValueError(f"{run}: boot, digest or gate mismatch")
        rows=[dict((k,int(v)) for k,v in re.findall(r"(\w+)=(-?\d+)",line))
              for line in text.splitlines() if line.startswith("FIXTURE_ROW ")]
        for mode,n in ((0,8),(1,128)):
            sub=[r for r in rows if r["mode"]==mode]
            if [r["seq"] for r in sub]!=list(range(n)) or any(
                r["donate"]!=(-81 if mode else 20) or r["restored"]!=20 or
                r["helped"] not in ((0,1) if mode else (0,)) for r in sub):
                raise ValueError(f"{run}: donation, recovery or hits")
        summary,=[s for s in text.splitlines() if s.startswith("FIXTURE_MODE mode=1 n=128 ")]
        totals=dict((k,int(v)) for k,v in re.findall(r"(\w+)=(\d+)",summary))
        positive=[r for r in rows if r["mode"]==1]
        zeros=[sum(a[key]==b[key] for a,b in zip(positive,positive[1:])) for key in ("bg0","bg1")]
        clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\w+)",text)
        if len(clocks)!=2: raise ValueError(run)
        out.writerow((build,load,*clocks,0,sum(r["helped"] for r in rows),totals["cpu_ns"]/128,totals["bg0_work"],totals["bg1_work"],*zeros,max(totals["bg0_maxgap"],totals["bg1_maxgap"])))
