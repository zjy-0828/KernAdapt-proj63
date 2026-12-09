"""Verify UARTs with the frozen parser before reporting paired medians."""
import csv
import json
from pathlib import Path
import re
from runpy import run_path
from statistics import median
import sys

parse = run_path(str(Path(__file__).with_name("analyze-next.py")))["parse"]
folder = Path(sys.argv[1])
out = csv.writer(sys.stdout, lineterminator="\n")
keys = ("med","p99","dispatch","cpu","bg_rate","maxgap","fast","l_ns","h_ns","w_ns")
out.writerow(("series","candidate","ref","p99_wins","zero_candidate","zero_ref",*keys))
def collect(path):
    data = {}
    plan = json.loads((path/"plan.json").read_text())
    for block,group in enumerate(plan["groups"],1):
        for pos,arm in enumerate(group,1):
            tag=f"{block:02}-{pos}-{arm}"
            serial=(path/(tag+".serial")).read_text()
            if re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",serial)!=["tsc","tsc"]:
                raise ValueError(tag+" clock")
            data[block,arm]=parse(path,tag,arm,plan["inputs"],True)
    return data

def report(name,pairs,c,b):
    assert len(pairs)==6
    out.writerow((name,c,b,sum(x["p99"]<=0.95*y["p99"] for x,y in pairs),
                  sum(x["zero_intervals"] for x,y in pairs),sum(y["zero_intervals"] for x,y in pairs),
                  *(round(median(x[k]/y[k] for x,y in pairs),5) for k in keys)))
if len(sys.argv)>2:
    data=collect(folder/"charge")
    for c,b in (("9","0"),("q","9"),("q","0")):
        report("charge",[(data[i,c],data[i,b]) for i in range(1,7)],c,b)
else:
    eligible=json.loads((folder/"clock-eligible.json").read_text())
    data={(i,s):collect(folder/eligible[f"block-{i}-stride-{s}"]) for i in range(1,7) for s in (1,16)}
    for s in (1,16):
        report(s,[(data[i,s][1,"9"],data[i,s][1,"0"]) for i in range(1,7)],"K","native")
    for arm in ("9","0"):
        report(arm,[(data[i,16][1,arm],data[i,1][1,arm]) for i in range(1,7)],"16","1")
