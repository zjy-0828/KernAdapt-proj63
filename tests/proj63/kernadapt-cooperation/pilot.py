#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Final-image smoke and admission feasibility, separate from planned data."""
from suite import spec,K,R,save,lane,read,Path,execute,require
from metrics import extract
import sys


def tests():
    for label,test,params in (
        ('chain','mutex',dict(kind=3,work=27200000,hot=8192,trylock=1,bg=6500000,grant=3500)),
        ('quiet','mutex',dict(kind=1,work=4200000,hot=16384,bg=0)),
        ('periodic','stream',dict(kind=7,work=4000000,hot=4096,pause=22,bg=1500000,flag=32768)),
        ('hot','stream',dict(kind=7,work=1400000,hot=16384,pause=9,bg=0,mask=22,flag=32768)),
        ('r8-ext','reader',dict(kind=8,work=29000000,window=94,bg=6500000,grant=3500)),
        ('r9-ext','reader',dict(kind=9,work=29000000,window=94,bg=6500000,grant=3500)),
        ('r8-fifo','reader',dict(kind=8,work=4000000,window=94,bg=6500000,grant=3500,flag=1)),
        ('r9-fifo','reader',dict(kind=9,work=4000000,window=94,bg=6500000,grant=3500,flag=1))):
        for arm in (R if test=='reader' else K):
            n=dict(window=6) if test=='stream' else dict(n=64,warm=16)
            yield label+'-'+arm,spec(test,arm,{**params,**n,'trace':0},'measure')


def pilot(root,replay):
    jobs=dict(tests())
    if replay:
        require(read(root/'plan.json')==jobs,'pilot plan')
    else:
        root.mkdir(parents=True,exist_ok=False)
        save(root/'plan.json',jobs)
    data={}
    for k,v in jobs.items():
        if not replay:
            print('Run',k,flush=True)
            execute(root/k,**v)
        r=data[k]=extract(root/k,v)
        print(k,r['G'],r['cells'].get('wait',r['cells'].get('ordinary_wait'))['p50'],
              *[r['actions'].get(x,0) for x in ['write','nest_dsq','peer_grants','deny']],
              r['metrics'].get('ordinary_rate',0),r['metrics'].get('jobs',0),flush=True)
    if not replay:
        save(root/'summary.json',data)
    else:
        require(data==read(root/'summary.json'),'pilot results')
    print(len(data),'pilots verified')


if __name__=='__main__':
    if '--replay' in sys.argv:
        pilot(Path(sys.argv[1]),True)
    else:
        with lane():
            pilot(Path(sys.argv[1]),False)
