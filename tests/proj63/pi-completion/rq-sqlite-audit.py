"""Validate service identity and per-arm placement before comparing SQLite timings."""
import argparse
import csv
import json
from pathlib import Path
import re
import subprocess
import sys

def placement_matches(serial, expected_bg):
    records = [line.split() for line in serial.splitlines() if line.startswith("PLACEMENT ")]
    return records == [["PLACEMENT", "H=0", "L=1", "W=0,2", f"BG={expected_bg}"]]


parser = argparse.ArgumentParser()
parser.add_argument("folder", type=Path)
parser.add_argument("load", choices=("busy", "spare"))
parser.add_argument("--bg", choices=("2", "2,3"), default="2", help="expected background CPU list")
args = parser.parse_args()
folder, load = args.folder, args.load
subprocess.run([sys.executable,str(Path(__file__).with_name("sqlite-result-audit.py")),str(folder)],check=True,stdout=subprocess.DEVNULL)
plan=json.loads((folder/"plan.json").read_text())
writer=csv.writer(sys.stdout)
writer.writerow(("tag","load","clock_before","clock_after","hits","cpu_per_request_ns","bg0_rate","bg1_rate","donor_batches"))
for i,group in enumerate(plan["groups"],1):
    for j,arm in enumerate(group,1):
        tag=f"{i:02}-{j}-{arm}"
        raw=(folder/(tag+".serial")).read_bytes()
        t=raw.decode()
        state="disabled" if arm=="e" else "enabled"
        if (arm not in ("e","f") or f"PC_BEFORE {state}" not in t or
                f"PC_AFTER {state}" not in t or not placement_matches(t, args.bg)):
            raise ValueError(f"{tag}: scheduling state or placement")
        if arm=="f" and ("RQ_BACKLOG_GATE enabled=1" not in t or plan["inputs"]["progress"]+"  /progress" not in t):
            raise ValueError(f"{tag}: pressure gate or loaded scheduler")
        match=re.search(r"DONOR_BUSY enabled=(\d+) cpu=0 policy=OTHER batches=(\d+)",t)
        enabled,batches=map(int,match.groups())
        if enabled!=(load=="busy") or (batches>0)!=(load=="busy"):
            raise ValueError(f"{tag}: workload")
        clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\w+)",t)
        if len(clocks)!=2: raise ValueError(tag)
        line,=[s for s in t.splitlines() if s.startswith("FIXTURE_MODE mode=1 n=128 ")]
        totals=dict((k,int(v)) for k,v in re.findall(r"(\w+)=(\d+)",line))
        hits=sum(map(int,re.findall(r"^FIXTURE_ROW mode=1 .*? helped=(\d+)",t,re.M)))
        writer.writerow((tag,load,*clocks,hits,totals["cpu_ns"]/128,
                         *(totals[k]*1e9/totals["wall_ns"] for k in ("bg0_work","bg1_work")),batches))
