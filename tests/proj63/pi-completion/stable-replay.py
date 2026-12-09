"""Audit matched stable-clock boots; an optional runner retries complete blocks."""
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from runpy import run_path
from statistics import median

folder=Path(sys.argv[1])
base=folder/"formal"
plan=json.loads((base/"plan.json").read_text())
parse=run_path(str(Path(__file__).with_name("analyze-next.py")))["parse"]
keys=("med","p99","dispatch","cpu","bg_rate","maxgap","fast","l_ns","h_ns","w_ns")
writer=csv.writer(sys.stdout,lineterminator="\n")
writer.writerow(("candidate","reference","blocks","p99_wins","zero_candidate","zero_reference",*keys))
results=[]
for i,group in enumerate(plan["groups"],1):
    for retry in range(4):
        run=base if not retry else folder/f"block-{i}-retry-{retry}"
        if not run.exists():
            if len(sys.argv)<3: break
            subprocess.run(["bash",sys.argv[2],str(run),group],check=True,stdout=sys.stderr)
        curr=json.loads((run/"plan.json").read_text())
        # boot.py builds this initramfs deterministically from the recorded payloads.
        for key,h in plan["inputs"].items():
            if curr["inputs"][key]!=h: raise ValueError(key)
        if curr["cpus"]!=plan["cpus"]: raise ValueError("cpu list")
        block=1 if retry else i
        verified={}
        good=True
        for pos,arm in enumerate(group,1):
            tag=f"{block:02}-{pos}-{arm}"
            text=(run/(tag+".serial")).read_text()
            if folder.name.startswith(("page-service","page-continuation")) and "PAGE_SERVICE bytes=16384 pages=64 warm=1 expected=independent" not in text: raise ValueError("service")
            clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",text)
            if clocks!=["tsc","tsc"]: good=False
            verified[arm]=parse(run,tag,arm,curr["inputs"],True)
        if good:
            results.append(verified)
            break
    else: print(f"Clock retries exhausted at {i}",file=sys.stderr)
for a,b in (("9","0"),("r","9"),("r","0"),("f","e"),("f","9"),("e","0"),("f","0"),("h","g"),("h","f"),("g","e"),("j","e"),("j","f"),("k","e"),("k","f")):
    pairs=[(r[a],r[b]) for r in results if a in r and b in r]
    if pairs:
        writer.writerow((a,b,len(pairs),sum(x["p99"]<=.95*y["p99"] for x,y in pairs),sum(x["zero_intervals"] for x,y in pairs),sum(y["zero_intervals"] for x,y in pairs),
                          *(round(median(x[k]/y[k] for x,y in pairs),5) for k in keys)))
