#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reproduce the withdrawal, then verify the two diagnostic series separately.

The parser for the old event format is pinned by Git object ID. Archive contents
are treated as data. No guest or binary from the recorded trials is executed.
"""
from pathlib import Path
import subprocess
import sys
from archive import SOURCE, sha, unpack
from pack_data import restore
from receipt import read, require, check
from raw import single, decode
from formal import series
from metrics import extract
from suite import verify_case
from stream import REQUEST

ROOT=Path(__file__).resolve().parents[3]
TEST=Path(__file__).resolve().parent.relative_to(ROOT)
V1='917a710da1d135f7fcc67e3e5917a01e77f54acf'
OLD=SOURCE/'first-run'


def same(a,b):
    def files(p):
        return {k.relative_to(p):sha(k) for k in p.rglob('*') if k.is_file()}
    require(files(a)==files(b),'different data in '+a.name)


def checked(root):
    git=['git','--no-replace-objects','-C',str(ROOT)]
    subprocess.run(git+['merge-base','--is-ancestor',V1,'HEAD'],check=True)
    with (root/'source.tar').open('xb') as out:
        subprocess.run([*git,'archive',V1,'--',str(TEST),'tests/proj63/latency16',
                        'src/lockcoop/src/sched_ext'],stdout=out,check=True)
    code=root/'source'
    unpack(root/'source.tar',code)
    mount=code/SOURCE.relative_to(ROOT)
    mount.parent.mkdir(parents=True)
    mount.symlink_to(OLD,target_is_directory=True)

    def run(script,*args):
        subprocess.run([sys.executable,'-B',str(code/TEST/(script+'.py')),*map(str,args)],
                       cwd=code,check=True)

    q=root/'qualified'
    unpack(OLD/'qualification/boots.tar.xz',q)
    run('binding',q)
    run('witnesses',q/'qa3',root/'witness')
    same(root/'witness',OLD/'witness')
    run('pilot',q/'pilotB','--replay')
    run('recount','--pilot',q/'pilotB')
    hashes=[sha(q/n/'summary.json') for n in ('qa3','pilotB')]
    require(hashes==[sha(OLD/'qualification'/n) for n in ('diagnostic.json','pilot.json')],
            'v1 qualification mismatch')
    for n in ('chain','quiet','periodic','hot','r8-ext','r9-ext','r8-fifo','r9-fifo'):
        plan=OLD/'registration'/n/'plan.json'
        p=read(plan)
        require(plan.with_suffix('.sha256').read_text()==sha(plan)+'  plan.json\n' and
                p['scenes']=={n:series(n)} and p['qualifications']==hashes and
                all(sha(code/TEST/k)==v for k,v in p['code'].items()) and
                sha(code/TEST/'protocol.md')==p['protocol'],'original plan '+n)
    dirs=[]
    for n in ('chain','quiet','periodic','hot'):
        restore(OLD/n,root/n)
        d=root/n/('formal-'+n)
        require(sha(d/'plan.json')==sha(OLD/'registration'/n/'plan.json'),'v1 batch mismatch')
        if n!='hot':
            dirs.append(d)
    run('stats',root/'report',*dirs)
    run('recount','--report',root/'report',*dirs)
    same(root/'report',OLD/'report')
    run('order_check',dirs[0],root/'chain-order.csv')
    require(sha(root/'chain-order.csv')==sha(OLD/'chain-order.csv'),'chain chronology')
    # The incomplete group must get as far as the original failing counter.
    hot=root/'hot/formal-hot'
    jobs=[d.parent for d in sorted(hot.rglob('identity.json'))]
    require([d.relative_to(hot).as_posix() for d in jobs]==
            [f'hot/screen/01-{i+1}-K{i}' for i in range(5)],'different stop point')
    require(not (hot/'measurements.json').exists(),'rejected group cannot have a full ledger')
    for i,d in enumerate(jobs):
        check(d)
        a=read(d/'identity.json')
        require({Path(k).name:v for k,v in a['sha256'].items()}==read(hot/'plan.json')['artifacts'],
                'v1 hot boot fingerprint')
        if i:
            val=single((d/'serial.log').read_text(),'KA_ACTION')
            require(val['proof_err']==(i==4),'different proof failure')
    reject=subprocess.run([sys.executable,'-B',str(code/TEST/'formal.py'),'replay',str(hot)],
                          cwd=code,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    require(reject.returncode and 'ValueError: counter mismatch' in reject.stderr and
            "'proof_err': 1" in reject.stderr,'original rejection missing')
    print('First run: 252 completed boots; reproduced the rejection of hot/screen/01-5-K4')


def diagnostics(root):
    restore(SOURCE/'debug-integrity',root/'debug')
    restore(SOURCE/'guard-check',root/'guard-check')
    rev=read(SOURCE/'registration/hot/plan.json')
    old=root/'debug'
    stamps={}
    for n in ('identity.sha256','pack.txt'):
        for line in (old/'debug-integrity'/n).read_text().splitlines():
            h,path=line.split()
            stamps[Path(path).name]=h
    dirs=sorted((old/'debug-hot').glob('*-K4'))
    require(len(dirs)==3,'diagnostic boot count')
    for i,d in enumerate(dirs):
        check(d)
        ident=read(d/'identity.json')
        hashes={Path(k).name:v for k,v in ident['sha256'].items()}
        require(ident['params']==series('hot')['jobs']['K4']['params'] and
                hashes=={k:stamps.get(k,v) for k,v in rev['artifacts'].items()},
                'different diagnostic build or workload')
        raw=(d/'serial.log').read_text()
        why=single(raw,'KA_INTEGRITY')
        val=single(raw,'KA_ACTION')
        require(val['proof_err']==why['write_edge']==sum(why.values())==(7 if i==2 else 0)
                and not val['missed'] and not val['lost'],'diagnostic counter mismatch')
        for role in 'lxyh':
            decode(d,raw,'s'+role,REQUEST)
    extra=root/'guard-check'
    one=extra/'guard/first'
    job=dict(mode='K4',flavor='diag',test='mutex',timeout=120,
             params=['ka.kind=1','ka.n=8','ka.fault=6'])
    result=verify_case('undo',one,job)
    require(result['restore']==13 and not result['write'],'lost rollback witness')
    guards=sorted((extra/'hot-guard').glob('*-K4'))
    require(len(guards)==6,'guard validation count')
    for d in guards:
        ident=read(d/'identity.json')
        require({Path(k).name:v for k,v in ident['sha256'].items()}==rev['artifacts'],'v2 K4 build')
        extract(d,series('hot')['jobs']['K4'])
    print('Integrity diagnostics: 3 discovery boots, 6 protected hot runs, one deliberate restoration test')


if __name__=='__main__':
    out=Path(sys.argv[1]).resolve()
    out.mkdir(parents=True,exist_ok=False)
    diagnostics(out)
    if '--diagnostics' not in sys.argv:
        checked(out)
