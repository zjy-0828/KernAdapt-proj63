import csv
from pathlib import Path
import re
import statistics
import sys

writer=csv.writer(sys.stdout,lineterminator="\n")
writer.writerow(["boot","n","median_pre_ns","median_dispatch_ns","median_service_ns","median_after_ns","median_total_ns"])
for f in sorted(Path(sys.argv[1]).glob("*.serial")):
    text=f.read_text(errors="replace")
    waits=dict((int(i),int(t)) for i,t in re.findall(r"FIXTURE_ROW mode=1 seq=(\d+).*?wait_ns=(\d+)",text))
    rows=[tuple(map(int,r)) for r in re.findall(r"CRITICAL seq=(\d+) before=(\d+) dispatch=(\d+) service=(\d+) after=(\d+)",text)]
    if [r[0] for r in rows]!=list(range(128)) or any(sum(r[1:])!=waits[r[0]] for r in rows):
        raise ValueError(f"unmatched critical interval in {f}")
    writer.writerow([f.stem,len(rows),*[statistics.median(v) for v in list(zip(*rows))[1:]],statistics.median(waits.values())])
