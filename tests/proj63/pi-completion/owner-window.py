"""Per-boot request latency and thread CPU. P99.9 is unresolved at n=128."""
import csv
import math
from pathlib import Path
import re
import statistics
import sys

out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("boot","n","H_p50_ns","H_p95_ns","H_p99_ns","max_ns","W_dispatch_p50_ns","L_cpu_ns_per_request","H_cpu_ns_per_request","W_cpu_ns_per_request"))
for file in sorted(Path(sys.argv[1]).glob("*.serial")):
    lines=file.read_text(errors="replace").splitlines()
    def numeric(line):
        return {k:int(v) for k,v in re.findall(r"(\w+)=(-?\d+)",line)}
    rows=[numeric(s) for s in lines if s.startswith("FIXTURE_ROW mode=1 ")]
    mode=numeric(next(s for s in lines if s.startswith("FIXTURE_MODE mode=1 ")))
    assert [r["seq"] for r in rows]==list(range(128)) and mode["n"]==128
    waits=sorted(r["wait_ns"] for r in rows)
    out.writerow((file.stem,len(rows),statistics.median(waits),waits[math.ceil(.95*128)-1],waits[-2],waits[-1],statistics.median(r["dispatch_ns"] for r in rows),*[mode[k]/128 for k in ("l_ns","h_ns","w_ns")]))
