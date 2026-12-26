"""Recompute the post hoc window-4 strata in Sec. 5.3. Run in the repository root."""
import csv
from pathlib import Path
from statistics import median
with Path("docs/data/q-windows.csv").open(encoding="utf-8",newline="") as f:
    rows=list(csv.DictReader(f))
pairs={}
for r in rows:
    key=(int(r["block"]),int(r["window"]))
    if r["arm"] in pairs.setdefault(key,{}):
        raise ValueError("duplicate block, window, arm")
    pairs[key][r["arm"]]=[int(r[k]) for k in ("w2_service","w2_pending","w2_peak_ns","w0_p99_ns")]
if len(pairs)!=128 or any(set(g)!={"R","Q"} for g in pairs.values()):
    raise ValueError("incomplete window groups")
for arm in ("R","Q"):
    v=[g[arm] for g in pairs.values()]
    print(arm, "zero service:",sum(r[0]==0 for r in v), "pending:",sum(r[1] for r in v),
          "peak ms:",max(r[2] for r in v)/1e6)
def change(q,r):return (q-r)/r*100
for idx in (1,4):
    z=[(b,g["R"][0],g["Q"][0],change(g["Q"][3],g["R"][3]))
       for (b,w),g in pairs.items() if w==idx]
    print("window",idx,"pairs",len(z),"W0 p99 change (%)",round(median(a[3] for a in z),2))
    if idx==4:
        for sv in (False,True):
            subset=[a for a in z if bool(a[1])==sv]
            print("R service positive:",sv,"blocks:",[a[0] for a in subset])
            for j,arm in [(1,"R"),(2,"Q")]:
                print(arm,"range",min(a[j] for a in subset),max(a[j] for a in subset))
            print("W0 p99 slower:",sum(a[3]>0 for a in subset),
                  "median change (%)",round(median(a[3] for a in subset),2))
            if sv:print("W2 median change (%)",round(median(change(a[2],a[1]) for a in subset),2))
