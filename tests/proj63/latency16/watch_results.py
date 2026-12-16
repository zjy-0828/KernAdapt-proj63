"""Review each diagnostic writer's maximum against its actual completed call."""
import argparse
import csv
from pathlib import Path
import re
from tiers import inspect


def collect(root):
    inspect(root)
    found=[]
    with (root/'tiers-rows.csv').open() as f:
        rows=list(csv.DictReader(f))
    for r in rows:
        if int(r['fifo']) >= 50:
            continue
        text=(root/r['boot']/'serial.log').read_text()
        label='P63WATCH lock={lock} readers={readers} cpu={cpu} '.format(**r)
        trace,=re.findall(label+r'(.*)',text)
        state=dict(k.split('=') for k in trace.split())
        ns=list(map(int,state['ns'].split(',')))
        assert len(ns)==8 and int(state['missing'])==0
        assert int(state['n'])==sum(int(r[k]) for k in ('first','second','post'))
        assert int(r['all_max_ns'])==ns[7]-ns[0]
        assert bool(int(state['slot']))==bool(ns[3])==bool(int(state['hint'])&1)
        if ns[3]:
            assert ns[2]<=ns[3]<=ns[4]
        intervals=('lookup','pass','reserve','gate','readers','release')
        entry={k:r[k] for k in ('boot','lock','readers','fifo','all_max_ns')}
        for i,phase in enumerate(intervals):
            entry[phase+'_ns']=ns[[1,2,4,5,6,7][i]]-ns[[0,1,2,4,5,6][i]]
        found.append(dict(**entry,**state))
    with (root/'watched.csv').open('w') as file:
        w=csv.DictWriter(file,fieldnames=list(found[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(found)
    print('Longest calls, ms. Precheck / pass / reserve / gate / drain / return.')
    for d in sorted(found,key=lambda v:-int(v['all_max_ns']))[:10]:
        print(*(d[k] for k in ('boot','lock','readers','fifo','hint','slot')),
               *(round(d[k+'_ns']/1e6,3) for k in intervals))
    print('Total count above 5 ms per internal phase',
          *map(sum,zip(*(map(int,d['far'].split(',')) for d in found))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    collect(p.parse_args().root)
