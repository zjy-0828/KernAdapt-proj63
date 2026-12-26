# SPDX-License-Identifier: MIT
"""Recheck the exact stage3 window populations, including unfinished trials."""
from pathlib import Path
import sys,csv,re
SCENES=[(2,0,0,-1),(2,1,0,-1),(2,0,1,-1),(2,1,1,-1),(2,1,0,-1),(1,1,0,-1),
        (2,1,0,0),(2,1,0,1),(3,1,0,0),(3,1,0,1),(8,1,0,0),(8,1,0,1)]
def check(path):
    w=csv.writer(sys.stdout,lineterminator='\n')
    w.writerow('batch arm block window writers_low_completed pending_low pending_all low_peak_ns peak_ns drain_ns'.split())
    for batch in range(1,4):
        for arm in 'QG':
            data=[]
            for b in range(1,13):
                f=path/f'{batch}-{b}-{arm}.log'
                if not f.exists(): continue
                s=f.read_text(errors='replace')
                if 'GUEST_DONE' not in s: continue
                lines=s.splitlines()
                mode=3 if b<=8 else 2
                expected=['R2ARM group='+str(int(arm=='G')),'KA_PRESSURE END','GUEST_DONE','reboot: Restarting system']
                if ([x for x in lines if x.startswith(('R2ARM ', 'KA_PRESSURE END','GUEST_DONE','reboot: Restarting system'))]!=expected
                    or re.search(r'BUG:|WARNING:|Call Trace:|Kernel panic|Oops:|soft lockup|scheduling while atomic',s)
                    or len([x for x in lines if x.startswith(f'KA_PRESSURE BEGIN {mode} 1 1 950000 1000000 ')])!=1):
                    raise ValueError(f)
                windows=[list(map(int,l.split()[2:])) for l in s.splitlines() if l.startswith('KA_PRESSURE WINDOW ')]
                if [r[0] for r in windows]!=list(range(0 if b<=8 else 4,12)): raise ValueError(f)
                for key in windows:
                    k,n,mixed,pace,slow,t,end,finish=key
                    if ((n,mixed,pace,slow)!=SCENES[k] or end-t!=(250000000 if k<4 else 2000000000)
                        or t<=0 or finish<end): raise ValueError((f,key))
                    raw=[list(map(int,l.split()[2:])) for l in s.splitlines() if l.startswith(f'KA_PRESSURE ROW {k} ')]
                    if (len(raw)!=n+3 or any(len(x)!=23 or x[1]!=i or x[8]>1 or x[11]<x[10] or x[12]<x[11] or x[12]>finish for i,x in enumerate(raw))
                        or any(x[20]<x[19] or x[19]<x[18] or x[18]<end for x in raw[-3:])): raise ValueError((f,key))
                    if ([x[3] for x in raw[-3:]]!=[3,4,5] or
                        [x[4] for x in raw[-3:]]!=([60,50,40] if mixed else [50]*3)):
                        raise ValueError((f,key,'writer placement or priority'))
                    low=raw[-1]
                    row=[batch,arm,b,k,low[6]+low[7],low[8],sum(r[8] for r in raw),low[14]-low[13],max(r[14]-r[13] for r in raw),finish-end]
                    data.append(row)
                    w.writerow(row)
            print(batch,arm,'windows',len(data),'zero',sum(x[4]==0 for x in data),'pending windows',sum(bool(x[6]) for x in data),'W2pending',sum(x[5] for x in data),'peak',max([x[7] for x in data] or [0]),'maxdrain',max([x[9] for x in data] or [0]),file=sys.stderr)
            if len(data)!=128 and '--partial' not in sys.argv: raise ValueError('incomplete window series')
if __name__=='__main__':check(Path(sys.argv[1]))
