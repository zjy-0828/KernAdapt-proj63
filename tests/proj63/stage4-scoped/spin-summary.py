# SPDX-License-Identifier: MIT
"""Summarize all six paired cold boots after strict serial verification."""
from pathlib import Path
from statistics import median
from math import ceil
import sys, json
from verify import verify

def quant(v):
    return dict(n=len(v), median_ns=median(v), p99_ns=sorted(v)[ceil(len(v)*.99)-1])

def one(cost, handoff):
    data=[]
    for key,path,tag in [('cost',cost,'SOLO'),('handoff',handoff,'HAND')]:
        raw=Path(path).read_text()
        verify(raw,key,None)
        data.append([list(map(int,x.split()[1:])) for x in raw.splitlines()
                     if x.startswith(tag+' ') and x.split()[1].isdigit()])
    batches,rows=data
    out={}
    for arm in (0,1):
        name=['native','spin'][arm]
        here=[r for r in rows if r[0]==arm and r[1]>=16]
        out[name]=dict(pair_batch_ns={op:median(t/8192 for i,j,t in batches if i>=8 and j==4*arm+k)
                                       for k,op in enumerate(['read','write','try_read','try_write'])},
                       high_first=sum(r[3]==0 for r in here),
                       release_to_high=quant([r[5] for r in here]),
                       release_to_all=quant([r[13] for r in here]))
    return out

if __name__=='__main__':
    root=Path(sys.argv[1])
    runs=[one(*(root/(k+'-'+suffix)/'serial.log' for k in ('cost','handoff')))
          for suffix in ('plain','r2','r3','r4','r5','r6')]
    print(json.dumps(runs,indent=2))
