"""Compare measured W service with the full W thread clock in qualified file boots."""
import csv
import json
from pathlib import Path
import re
import sys
from runpy import run_path

parse=run_path(str(Path(__file__).with_name("analyze-next.py")))["fields"]
out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("block","arm","helped","w_service_cpu_ns","w_other_cpu_ns","l_cpu_ns","h_cpu_ns","both_bg_cpu_ns","process_cpu_ns"))
root=Path(sys.argv[1])
for i,g in enumerate(json.loads((root/"formal/plan.json").read_text())["groups"],1):
    for retry in range(4):
        d=root/(f"block-{i}-retry-{retry}" if retry else "formal")
        n=1 if retry else i
        texts=[(d/f"{n:02}-{j}-{a}.serial").read_text() for j,a in enumerate(g,1)]
        if all(re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",t)==["tsc","tsc"] for t in texts): break
    else: raise ValueError("no qualified block")
    for a,t in zip(g,texts):
        rs=[parse(s) for s in t.splitlines() if s.startswith("FIXTURE_ROW mode=1 ")]
        m=parse(next(s for s in t.splitlines() if s.startswith("FIXTURE_MODE mode=1 ")))
        assert len(rs)==m["n"]==128
        service=sum(r["service_cpu_ns"] for r in rs)
        assert m["w_ns"]>=service
        out.writerow((i,a,sum(r["helped"] for r in rs),*[round(x/128,2) for x in
               (service,m["w_ns"]-service,m["l_ns"],m["h_ns"],m["bg0_cpu"]+m["bg1_cpu"],m["cpu_ns"])]))
