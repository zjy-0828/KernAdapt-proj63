"""Report actual guest clock and all paired metrics, including per-arm stall vetoes."""
import csv
from pathlib import Path
import re
import statistics
import sys

run,summary=map(Path,sys.argv[1:3])
rows=list(csv.DictReader((summary/"boots.csv").open()))
by={(int(r["block"]),r["arm"]):r for r in rows}
assert len(by)==24
writer=csv.writer(sys.stdout,lineterminator="\n")
keys=("med","p99","dispatch","cpu","bg_rate","maxgap","fast")
writer.writerow(("candidate","native","clock","p99_wins","native_zero_intervals","candidate_zero_intervals",*keys))
for cand,native in (("K","B"),("9","0")):
    clocks=set()
    for log in run.glob("*.serial"):
        if log.stem[-1] not in (cand,native): continue
        t=log.read_text(errors="replace")
        before=re.findall(r"GUEST_CLOCK before (\S+)",t)
        after=re.findall(r"GUEST_CLOCK after (\S+)",t)
        assert len(before)==1 and before==after
        clocks.update(before)
    assert len(clocks)==1
    pairs=[(by[i,cand],by[i,native]) for i in range(1,7)]
    ratios=[[float(c[k])/float(b[k]) for c,b in pairs] for k in keys]
    writer.writerow((cand,native,clocks.pop(),sum(v<=.95 for v in ratios[1]),sum(int(b["zero_intervals"]) for c,b in pairs),sum(int(c["zero_intervals"]) for c,b in pairs),*[round(statistics.median(v),5) for v in ratios]))
