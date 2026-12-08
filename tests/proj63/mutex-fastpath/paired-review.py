"""Apply the existing strict four-boot audit to four DEED blocks, then pair neighbors."""
import csv
import json
from pathlib import Path
import statistics
import subprocess
import sys

root=Path(sys.argv[1])
output=Path(sys.argv[2])
output.mkdir(exist_ok=True,parents=True)
d_sha='a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af'
e_sha='64bf1dda7d5c5d42a5aa360528d8f65087e1ab87383796e895c7d9204502526e'
kernel='ac60bbe0aef27c38b284d9885b4fff33ce2ff5751871f60c0220283f1690a9fd'
initrd='063848a4b90abd6fa1a25cb49f523ddf5238a05b13aab49c78df28bfe0a7c432'
pairs=[]
for b in range(1,5):
    block=root/f'block-{b}'
    subprocess.run([sys.executable,Path(__file__).with_name('analyze-perf.py'),block,
                    '--frozen-d',d_sha,'--combined-e',e_sha],check=True,stdout=subprocess.DEVNULL)
    with (block/'boots.csv').open() as f:boots=list(csv.DictReader(f))
    if len(boots)!=4 or any(row['kernel']!=kernel or row['initrd']!=initrd for row in boots):
        raise ValueError('input identity or incomplete block')
    for first,second in (boots[:2],boots[2:]):
        d,e=(first,second) if first['arm']=='D' else (second,first)
        row=dict(pair=len(pairs)+1,block=b,order=first['arm']+second['arm'],D_boot=d['boot'],E_boot=e['boot'])
        for input_key,metric in [('ns_per_pair','pair_ns'),('median_wait_ns','wait_ns'),('max_wait_ns','max_wait_ns')]:
            dv,ev=float(d[input_key]),float(e[input_key])
            row.update({f'D_{metric}':dv,f'E_{metric}':ev,f'change_{metric}':ev-dv,
                        f'change_{metric}_pct':100*(ev/dv-1)})
        pairs.append(row)
with (output/'pairs.csv').open('w',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=list(pairs[0]))
    writer.writeheader()
    writer.writerows(pairs)
summary={}
for k in pairs[0]:
    if not isinstance(pairs[0][k],float): continue
    values=[row[k] for row in pairs]
    summary[k]=dict(median=statistics.median(values),min=min(values),max=max(values),negative=sum(v<0 for v in values))
(output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
