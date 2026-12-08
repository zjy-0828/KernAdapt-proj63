"""Compare only matched, valid MariaDB boots within a predeclared block."""
import argparse
import csv
import json
import statistics
from pathlib import Path

METRICS = ("tps", "p50_ms", "p95_ms", "p99_ms", "p999_bin_ms", "guest_busy_pct")

def compare(study, results, left, right):
    blocks = json.loads((study/"plan.json").read_text())["rows"]
    with (results/"boots.csv").open() as source:
        rows = {(int(r["block"]), r["arm"]):r for r in csv.DictReader(source)}
    output = []
    for metric in METRICS:
        pairs = []
        for block, order in enumerate(blocks, 1):
            if left not in order or right not in order:
                raise ValueError("requested contrast was not scheduled in every block")
            a, b = rows.get((block,left)), rows.get((block,right))
            if a is not None and b is not None and a.get(metric) and b.get(metric):
                pairs.append((block,float(a[metric]),float(b[metric])))
        if pairs:
            delta = [100*(b/a-1) for _,a,b in pairs]
            output.append(dict(left=left,right=right,metric=metric,planned=len(blocks),matched=len(pairs),
                               blocks=",".join(str(i) for i,_,_ in pairs),
                               left_median=statistics.median(a for _,a,_ in pairs),
                               right_median=statistics.median(b for _,_,b in pairs),
                               paired_pct=statistics.median(delta),min_pct=min(delta),max_pct=max(delta),
                               above=sum(x>0 for x in delta),below=sum(x<0 for x in delta)))
    return output

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("study","results","out"):
        p.add_argument(arg,type=Path)
    p.add_argument("left")
    p.add_argument("right",nargs="+")
    a=p.parse_args()
    rows = [row for other in a.right for row in compare(a.study,a.results,a.left,other)]
    if not rows:
        p.error("no complete paired observations")
    with a.out.open("x",newline="") as target:
        writer = csv.DictWriter(target,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
