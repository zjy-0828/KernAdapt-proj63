"""Summarize per-block ratios and sampled caller CPU without pooling boots."""
from pathlib import Path
import csv,statistics as st,sys
root=Path(sys.argv[1])
rows=list(csv.DictReader((root/"safe-run/boots.csv").open()))
by={(r["arm"],int(r["block"])):r for r in rows}
writer=csv.writer(sys.stdout,lineterminator="\n")
keys="med dispatch p99 p999 cpu bg_rate maxgap fast".split()
writer.writerow(["contrast",*keys])
for a,b in ("KB","YB","YN","YK","ZJ","YZ","KJ","NB"):
    writer.writerow([a+"/"+b,*[round(st.median(float(by[a,i][k])/float(by[b,i][k]) for i in range(1,7)),4) for k in keys]])
