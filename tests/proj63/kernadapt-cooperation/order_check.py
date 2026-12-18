#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exploratory order counts after the registered endpoints, never a selection gate."""
from pathlib import Path
import sys
from stats import out_csv
from receipt import read,require,sha
import struct


def order_check(root,out):
    measurements=read(root/'measurements.json')
    rows=[]
    for key,r in measurements.items():
        scene,phase,name=key.split('/')
        require(scene in ('chain','quiet') and root.name=='formal-'+scene,
                'expected chain or quiet input')
        data=root/key/'samples.bin'
        result=read(data.parent/'result.json')
        require(result['ok'] and sha(data)==result['files'][data.name] and
                sha(data.parent/'serial.log')==result['files']['serial.log']==r['meta']['serial'],
                'changed guest data')
        # same_lock.c: X first switch 13, switch CPU 14, L end/drop 37/38,
        # X get and CPU 39/40, M start/end 48/49.
        raw=list(struct.iter_unpack('<71Q',data.read_bytes()))
        require(len(raw)==1280 and all(x[0]==i and x[1]==int(i<256) for i,x in enumerate(raw)),'sample IDs')
        batch=raw[256:]
        row=dict(phase=phase,block=int(name[:2]),arm=name[-2:],serial=r['meta']['serial'],n=len(batch),
                 X_on_anchor=sum(x[40]==1 for x in batch))
        require(row['X_on_anchor']==r['metrics']['got_same'],'acquisition position disagreement')
        if scene=='quiet':
            require(all(x[14] in (1,2) and x[40] in (1,2) and not x[48] and not x[49]
                        for x in batch),'unexpected placement or background activity')
            row.update(X_first_anchor=sum(x[14]==1 for x in batch),
                       X_anchor_both=sum(x[14]==x[40]==1 for x in batch),
                       X_distinct_cpus=sum(x[14]!=x[40] for x in batch))
            require(row['X_first_anchor']==r['metrics']['first_same'],'switch position disagreement')
        else:
            row.update(M_before_L_end=sum(x[48]<x[37] for x in batch),
                 M_between_L_end_and_X_switch=sum(x[37]<=x[48]<x[49]<=x[13] for x in batch),
                 M_between_L_drop_and_X_switch=sum(x[38]<=x[48]<x[49]<=x[13] for x in batch),
                 M_between_same_cpu=sum(x[38]<=x[48]<x[49]<=x[13] and x[14]==x[40]==1 for x in batch),
                 X_get_by_M_end=sum(x[39]<=x[49] for x in batch))
            require(row['M_before_L_end']==r['metrics']['preempted'],'preemption disagreement')
        rows.append(row)
    require(len(rows)==84,'not a complete batch')
    out_csv(out,rows,['phase','block','arm','serial','n'])
    for arm in sorted({b['arm'] for b in rows}):
        v=[b for b in rows if b['arm']==arm and b['phase']=='blocks']
        require(len(v)==12,'bad block count')
        print(arm,{k:sum(r[k] for r in v) for k in v[0] if k.startswith(('M_','X_'))})


if __name__=='__main__':
    order_check(*map(Path,sys.argv[1:3]))
