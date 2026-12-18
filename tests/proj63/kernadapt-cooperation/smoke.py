#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Short live admission, never a performance comparison."""
import argparse
from contextlib import nullcontext
from pathlib import Path
from suite import lane, execute, save, require, diagnostic, verify_case, read
from pilot import tests
from metrics import extract


def subset():
    source=diagnostic()
    measures=dict(tests())
    tags=('off-default','off-legacy','macro-off-actions','bare','online','logout','reject','recovered','precommit','undo',
          'kind1','kind2','kind3','kind4','kind6','chain-K2','chain-K3','chain-K4','chain-K5',
          'wrongbirth','mask','budget','reinit','stream-K4','r8-both-C','r9-both-C','r8-signal-C',
          'r9-fifo_short-L','r9-third-C')
    return {**{k:source[k] for k in tags},'timed':measures['quiet-K3']}


def smoke(d,replay):
    jobs=subset()
    if replay:
        require(read(d/'plan.json')==jobs,'admission inputs')
    else:
        d.mkdir(parents=True,exist_ok=False)
        save(d/'plan.json',jobs)
    output={}
    for k,spec in jobs.items():
        if not replay:
            print('Boot',k,flush=True)
            execute(d/k,**spec)
        output[k]=verify_case(k,d/k,spec) if k!='timed' else extract(d/k,spec)
    if replay:
        require(read(d/'summary.json')==output,'smoke replay drift')
    else:
        save(d/'summary.json',output)
    print(len(output),'cold boots verified; smoke only')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--replay',action='store_true')
    arg=p.parse_args()
    with (nullcontext() if arg.replay else lane()):
        smoke(arg.root,arg.replay)
