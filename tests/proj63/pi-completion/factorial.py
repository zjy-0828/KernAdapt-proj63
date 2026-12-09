"""Within-block contrasts with both conditioning levels kept visible."""
import csv
from pathlib import Path
import statistics
import sys

rows=list(csv.DictReader(Path(sys.argv[1]).open()))
cols=("med","p99","p999","dispatch","cpu","bg_rate","maxgap","fast","l_ns","h_ns","w_ns")
arms={int(r["block"]):{} for r in rows}
for r in rows:
    arms[int(r["block"])][r["arm"]]=r
writer=csv.writer(sys.stdout,lineterminator="\n")
writer.writerow(("contrast","metric","median_ratio","min","max","blocks"))
for label,num,den in (("slow_helper_off","Q","P"),("slow_helper_on","K","J"),
                      ("helper_public","J","P"),("helper_slow","K","Q"),
                      ("audit","V","K"),("joint","K","P"),("interaction","K","J")):
    for col in cols:
        vals=[]
        for group in arms.values():
            if not all(k in group for k in (num,den)):continue
            ratio=float(group[num][col])/float(group[den][col])
            if label=="interaction":
                if "Q" not in group or "P" not in group:continue
                ratio/=float(group["Q"][col])/float(group["P"][col])
            vals.append(ratio)
        if vals: writer.writerow((label,col,statistics.median(vals),min(vals),max(vals),len(vals)))
