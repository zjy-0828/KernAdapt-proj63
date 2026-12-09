from collections import Counter
import csv
import json
from pathlib import Path
from runpy import run_path
import sys

folder=Path(sys.argv[1])
mod=run_path(str(Path(__file__).with_name("analyze-next.py")))
plan=json.loads((folder/"plan.json").read_text())
out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("boot","cpu0","cpu2","migrations","hits","median_wait_ns","median_dispatch_ns","cpu_ns_per_request"))
for n,g in enumerate(plan["groups"],1):
    for j,a in enumerate(g,1):
        tag=f"{n:02}-{j}-{a}"
        parsed=mod["parse"](folder,tag,a,plan["inputs"],True,worker_mask="0,2")
        t=(folder/(tag+".serial")).read_text()
        assert "PAGE_SERVICE bytes=16384 pages=64 warm=1 expected=independent" in t
        rows=[mod["fields"](s) for s in t.splitlines() if s.startswith("FIXTURE_ROW mode=1 ")]
        assert all(r[x] in (0,2) for r in rows for x in ("cpu_begin","cpu_end"))
        counts=Counter(r["cpu_begin"] for r in rows)
        out.writerow((tag,counts[0],counts[2],sum(r["cpu_begin"]!=r["cpu_end"] for r in rows),
                      parsed["hits"],parsed["med"],parsed["dispatch"],parsed["cpu"]))
