"""Replay all scheduled cold boots; evaluate the frozen application gates."""
import argparse
import csv
import json
import statistics
from pathlib import Path
from study import parsed, require

METRICS=("mean_ns","p95_ns","p99_ns","cpu_us","maxrss_kib")

def replay(source, out):
    plan=json.loads((source/"plan.json").read_text())
    rows=[]; failures=[]; traces=set()
    for block,group in enumerate(plan["groups"],1):
        for position,arm in enumerate(group,1):
            tag=f"{block:02}-{position:02}-{arm}"
            try:
                folder=source/tag
                meta=json.loads((folder/"boot.json").read_text())
                require(meta["id"]==source.name+"-"+tag and meta["arm"]==arm and meta["block"]==block,"arm/boot identity")
                require(meta["uart"] not in traces,"repeated serial")
                traces.add(meta["uart"])
                rows.append(parsed(folder,plan))
            except (OSError,ValueError) as exc:failures.append([tag,str(exc)])
    require(rows==json.loads((source/"rows.json").read_text()) and failures==json.loads((source/"failures.json").read_text()),"independent UART reconstruction")
    out.mkdir()
    if rows:
        with (out/"boots.csv").open("x",newline="") as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n");w.writeheader();w.writerows(rows)
    if len(plan["groups"])!=8:
        return
    verdict={}
    for baseline in ("D","B"):
        pairs=[]
        for block in range(1,9):
            by_arm={x["arm"]:x for x in rows if x["block"]==block}
            if baseline in by_arm and "E" in by_arm:
                pairs.append({k:by_arm["E"][k]/by_arm[baseline][k] for k in METRICS})
        checks={}
        for k in METRICS:
            values=sorted(r[k] for r in pairs)
            valid=len(values)==8
            median=statistics.median(values) if values else None
            gate=valid and (values[6]<0.95 if k=="mean_ns" else median<=1 and values[6]<=1.05)
            checks[k]=dict(median=median,ratios=[r[k] for r in pairs],passed=gate)
        verdict[baseline]=dict(paired=len(pairs),metrics=checks,
                               passed=not failures and all(x["passed"] for x in checks.values()))
    (out/"decision.json").write_text(json.dumps(dict(failures=failures,against=verdict),indent=2)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path);p.add_argument("out",type=Path)
    args=p.parse_args();replay(args.source,args.out)
