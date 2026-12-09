"""Publish boot medians for the preselected 16 generations; retain clock mismatches."""
from pathlib import Path
from statistics import median
import csv
import hashlib
import json
import re
import sys
root=Path(sys.argv[1])
out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("boot","clock","samples","wait_cpu_ns","post_cpu_ns","service_cpu_ns"))
for path in sorted(root.glob("*.serial")):
    raw=path.read_bytes()
    meta=json.loads(path.with_suffix(".json").read_text())
    if not meta["boot"] or meta["sha"]!=hashlib.sha256(raw).hexdigest(): raise ValueError(path)
    text=raw.decode()
    rows=[dict(re.findall(r"(\w+)=(\d+)",s)) for s in text.splitlines() if s.startswith("WORKER_NOTIFY ")]
    if [int(x["gen"]) for x in rows]!=list(range(10001,10129,8)): raise ValueError(path)
    clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",text)
    out.writerow((path.stem,"/".join(clocks),len(rows),*[median(int(x[k]) for x in rows) for k in ("wait_cpu","post_cpu","service_cpu")]))
