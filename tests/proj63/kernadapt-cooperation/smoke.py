#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Short live admission, never a performance comparison."""
import argparse
from contextlib import nullcontext
from pathlib import Path
from subprocess import check_output
import re
from receipt import check,sha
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


def lock_inputs(out, root):
    """Verify the rebuild used the accepted postimages, including the F series."""
    kernel=root/'kernel/patches'
    study=root/'evidence/proj63/2026-12-16-latency/checks/selected-core.json'
    frozen=read(study)
    stage=kernel/'latency16'
    expected={f:h for h,f in (v.split() for v in
        (kernel/'p0-1215/postimage.sha256').read_text().splitlines())}
    expected.update(frozen['output'])
    recorded=(out/'lock-files.sha256').read_text().splitlines()
    require(len(recorded)==len(expected)==28 and
            {f:h for h,f in (r.split() for r in recorded)}==expected,
            'rebuild lock layer differs from frozen F')
    require(list(frozen['patches'])==(stage/'series').read_text().splitlines() and
            all(sha(stage/f)==h for f,h in frozen['patches'].items()),
            'rebuild patch input drift')


def clean_rebuild(out,*,snapshot=False):
    """Check the archived, freshly built, short run separately from the study."""
    root=Path(__file__).resolve().parents[3]
    revision=(out/'source.txt').read_text().strip()
    require(re.fullmatch('[0-9a-f]{40}',revision), 'dirty source receipt')
    git=['git','--no-replace-objects','-C',str(root)]
    if not snapshot:
        check_output([*git,'merge-base','--is-ancestor',revision,'HEAD'])
    lock_inputs(out,root)
    sources=read(out/'sources.json')
    require(all((root/k).resolve().is_relative_to(root) and sha(root/k)==h
                for k,h in sources.items()), 'deployment input drift')
    loader='src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c'
    require(loader in sources and any(k.endswith('/same_lock.c') for k in sources),
            'incomplete build fingerprint')
    ready={k:v for v,k in (s.split() for s in (out/'ready.sha256').read_text().splitlines())}
    lines=(out/'verified-build.txt').read_text().splitlines()
    require(len(ready)==len(lines) and set(lines)=={k+': OK' for k in ready},
            'missing build check')
    meta=check(out/'plain-guest')
    plain=read(out/'plain-guest/identity.json')
    previous=read(out/'plain-guest/result.json')['end_mono_ns']
    periods=[]
    require(meta['mode']=='base' and meta['test']=='regress' and
            ready['diag/arch/x86/boot/bzImage']==meta['kernel'] and
            ready['bpf/scx_lockcoop.bpf.o']!=meta['bpf'], 'legacy guest provenance')
    host=read(out/'host.json')
    require(not host['errors'] and meta['pin']==host['pin'], 'different deployment topology')
    ids={meta['serial']}
    for d in (out/'smoke').glob('*/identity.json'):
        item=read(d)
        hashes={Path(k).name:h for k,h in item['sha256'].items()}
        flavor=item['flavor']
        receipt=read(d.parent/'result.json')
        recorded=receipt['files']['serial.log']
        require(item['host_boot']==plain['host_boot'] and check(d.parent)['pin']==host['pin'],
                'rebuild guest topology or host changed')
        periods.append((receipt['start_mono_ns'],receipt['end_mono_ns']))
        require(hashes['bzImage']==ready[flavor+'/arch/x86/boot/bzImage'] and
                hashes['.config']==ready[flavor+'/.config'] and
                all(hashes[Path(k).name]==ready[k] for k in
                    ('bpf/scx_lockcoop.bpf.o','bpf/scx_lockcoop','guest.cpio')) and
                recorded not in ids, 'mixed or repeated deployment boot')
        ids.add(recorded)
    require(len(ids)==31, 'incomplete cold rebuild')
    for begin,end in sorted(periods):
        require(previous<begin<end, 'rebuild admission overlap')
        previous=end
    smoke(out/'smoke',True)
    print('Rebuild record (ancestry unchecked)' if snapshot else 'Clean rebuild',revision,'includes the separate legacy loader and 30 admission boots')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--replay',action='store_true')
    p.add_argument('--clean-replay',action='store_true',help='replay a packaged clean deployment')
    p.add_argument('--snapshot',action='store_true',help='check deployment data without Git ancestry')
    arg=p.parse_args()
    if arg.snapshot and not arg.clean_replay:
        p.error('snapshot requires --clean-replay')
    if arg.clean_replay:
        clean_rebuild(arg.root,snapshot=arg.snapshot)
    else:
        with (nullcontext() if arg.replay else lane()):
            smoke(arg.root,arg.replay)
