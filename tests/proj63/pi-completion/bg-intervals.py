"""Classify frozen progress vetoes and the work completed by the other thread."""
from pathlib import Path
import csv
import json
import sys
from runpy import run_path
from statistics import median

base=Path(sys.argv[1])
parse=run_path(str(Path(__file__).with_name("analyze-next.py")))["fields"]
writer=csv.writer(sys.stdout,lineterminator="\n")
writer.writerow(("boot","no_bg0_only","no_bg1_only","both_idle","other_batches_median","h_wait_ns_median_stalled","h_wait_ns_median_other"))
for path in sorted(json.loads((base/"clock-eligible.json").read_text()).values()):
    for uart in sorted((base/path).glob("*.serial")):
        rows=[parse(s) for s in uart.read_text().splitlines() if s.startswith("FIXTURE_ROW mode=1 ")]
        assert len(rows)==128
        counts=[0,0,0]
        peer=[];stalled=[];other=[]
        for a,b in zip(rows,rows[1:]):
            x,y=[b[k]-a[k] for k in ("bg0","bg1")]
            if min(x,y)>0:
                other.append(b["wait_ns"])
                continue
            assert min(x,y)==0
            counts[2 if x==y else int(y==0)]+=1
            if x!=y: peer.append(x+y)
            stalled.append(b["wait_ns"])
        writer.writerow((path+"/"+uart.stem,*counts,*[median(v) if v else "" for v in (peer,stalled,other)]))
