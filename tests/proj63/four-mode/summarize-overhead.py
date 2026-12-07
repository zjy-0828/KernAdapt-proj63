"""Summarize the five independent blocks and pre-specified matched contrasts."""
import csv
import sys
from statistics import median
from pathlib import Path

data = {(int(b), a): (float(w), float(c))
        for b,a,w,c in csv.reader(Path(sys.argv[1]).read_text().splitlines())}
arms=('base','policy','sensor','action','trace')
assert set(data)=={(b,a) for b in range(1,6) for a in arms}
print('arm,wall_ns_per_pair,cpu_ns_per_pair')
for a in arms:
    print(a,*[round(median(data[b,a][i] for b in range(1,6)),3) for i in (0,1)],sep=',')
print('left,right,metric,median_diff_ns,median_percent,min_diff,max_diff,positive_blocks')
for left,right in [('base','sensor'),('policy','action'),('base','policy'),('sensor','action'),('action','trace')]:
    for i,metric in enumerate(('wall','cpu')):
        diffs=[data[b,right][i]-data[b,left][i] for b in range(1,6)]
        rel=[100*(data[b,right][i]/data[b,left][i]-1) for b in range(1,6)]
        print(left,right,metric,round(median(diffs),3),round(median(rel),2),round(min(diffs),3),round(max(diffs),3),sum(v>0 for v in diffs),sep=',')
