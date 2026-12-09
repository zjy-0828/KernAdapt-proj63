"""Audit matched stable-clock boots; an optional runner retries complete blocks."""
import csv
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from runpy import run_path
from statistics import median

cli=argparse.ArgumentParser()
cli.add_argument("folder",type=Path)
cli.add_argument("runner",nargs="?")
cli.add_argument("--gate-json",type=Path)
cli.add_argument("--conditional-ack",action="store_true",help="require generation-conditional completion in every arm")
args=cli.parse_args()
folder=args.folder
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
            if args.runner is None: break
            subprocess.run(["bash",args.runner,str(run),group],check=True,stdout=sys.stderr)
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
            verified[arm]=parse(run,tag,arm,curr["inputs"],True,conditional_ack=args.conditional_ack)
        if good:
            results.append(verified)
            break
    else: print(f"Clock retries exhausted at {i}",file=sys.stderr)
gates={}
for a,b in (("9","0"),("r","9"),("r","0"),("f","e"),("f","9"),("e","0"),("f","0"),("h","g"),("h","f"),("g","e"),("j","e"),("j","f"),("k","e"),("k","f")):
    pairs=[(r[a],r[b]) for r in results if a in r and b in r]
    if pairs:
        writer.writerow((a,b,len(pairs),sum(x["p99"]<=.95*y["p99"] for x,y in pairs),sum(x["zero_intervals"] for x,y in pairs),sum(y["zero_intervals"] for x,y in pairs),
                          *(round(median(x[k]/y[k] for x,y in pairs),5) for k in keys)))

        # Use full precision and all qualified arms exactly as in analyze-next.
        ratios={k:median(x[k]/y[k] for x,y in pairs) for k in keys}
        checks={
            "six_matched_blocks":len(pairs)==len(results)==len(plan["groups"])==6,
            "H_P99":sum(x["p99"]<=0.95*y["p99"] for x,y in pairs)>=5,
            "H_typical":ratios["med"]<1,
            "W_dispatch":ratios["dispatch"]<1,
            "cpu_per_request":ratios["cpu"]<=1.05,
            "slow_background":ratios["bg_rate"]>=0.95,
            "maximum_gap":ratios["maxgap"]<=1.05,
            "uncontended":ratios["fast"]<=1.05,
            "progress_every_arm":all(row["zero_intervals"]==0 for block in results for row in block.values()),
            "candidate_intervened":all(x["hits"]>0 for x,_ in pairs),
        }
        gates[f"{a}/{b}"]={"checks":checks,"pass_measured_gate":all(checks.values())}
if args.gate_json:
    args.gate_json.write_text(json.dumps(gates,indent=2)+"\n")
