"""Paired diagnostic on the effect of guest HLT exits, no host power changes."""
import argparse
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time
from statistics import median

from candidate import LAB
from general_check import replay
from series import order, sha
from stats import capture, export
from verify_images import verify

HERE = Path(__file__).resolve().parent
# Each image appears once with normal idle and once with polling idle.
# Selection uses clock and repetition checks, never which lock wins.
ARMS = 'NCGI'
OPTIONS = dict(N='', C='', G='idle=poll ', I='idle=poll ')
PARAMS = ('p63.n=128 p63.u=10000 p63.warm=32 p63.mask=0x12120a '
          'p63.short=320000 p63.long=1600000 p63.med=4000000')


def expect(ok, what):
    if not ok:
        raise ValueError(what)


def run(root):
    root.mkdir()
    launcher = HERE/'boot.py'
    paths = {k:str(LAB/'images/apic1'/arm/'bzImage') for k,arm in zip(ARMS,'NCNC')}
    plan = dict(images=paths, order=order(ARMS,12), params=PARAMS, added=OPTIONS,
                sha256={k:sha(Path(p)) for k,p in paths.items()},
                launcher=sha(launcher), prepared_ns=time.time_ns())
    verify(plan)
    (root/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    for j, seq in enumerate(plan['order'], 1):
        for k in seq:
            name = f'{j:02}-{k}'
            print(time.strftime('%F %T'), name, flush=True)
            expect(sha(launcher)==plan['launcher'] and sha(Path(paths[k]))==plan['sha256'][k], 'drift')
            rc = subprocess.call([sys.executable,'-B',launcher,paths[k],root/name,
                                  OPTIONS[k]+PARAMS,'--timeout','120'])
            with (root/'outcomes.jsonl').open('a') as f:
                print(json.dumps(dict(name=name,rc=rc,end_ns=time.time_ns())), file=f)
            expect(rc==0, name)


def analyze(root):
    plan = json.loads((root/'plan.json').read_text())
    expect(plan['order']==order(ARMS,12) and plan['added']==OPTIONS and plan['params']==PARAMS,
           'plan mismatch')
    verify(plan)
    rows = []
    floors = {k:[] for k in ARMS}
    for j, seq in enumerate(plan['order'], 1):
        for k in seq:
            p = root/f'{j:02}-{k}'
            meta = json.loads((p/'identity.json').read_text())
            img = plan['images'][k]
            expect(meta['command'][-3:]==[img,'-append',
                'console=ttyS0,115200 loglevel=7 panic=-1 '+OPTIONS[k]+PARAMS]
                and meta['sha256'][img]==plan['sha256'][k], p)
            expect(('using polling idle threads' in (p/'serial.log').read_text())==bool(OPTIONS[k]),p)
            checked = replay(p)
            expect(checked['rows_ok'] and not checked['flags'] and checked['F_ns'],p)
            floors[k].append(checked['F_ns'])
            for (i,w), values in capture(p).items():
                rows.append(dict(boot=p.name,arm=k,block=j,id=i,loops=w,**values))
    export(root/'probe.csv',rows)
    for k in ARMS:
        v = floors[k]
        print(k,'F (ns)',v,'median',median(v),'maximum',max(v),
              'long/short strata passing 100x',
              *[sum(r['resolved'] for r in rows if r['arm']==k and r['loops']==l)
                for l in (1600000,320000)])
        for i in (1,3,9,12,17,20):
            data = [r for r in rows if r['arm']==k and r['id']==i and r['loops']==1600000]
            v = [r['p50'] for r in data]
            gaps = [abs(x-y)/min(x,y)*100 for x,y in zip(v[::2],v[1::2])]
            print(' ',i,'cold differences within 5%',sum(x<=5 for x in gaps),'/6',
                  'max gap',round(max(gaps),2),'p50',median(v),'handoff',median(r['tail_p50'] for r in data))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', type=str)
    parser.add_argument('--analyze',action='store_true')
    args = parser.parse_args()
    expect(args.name.replace('-','').isalnum(),'fresh name')
    root = LAB/args.name
    if not args.analyze:
        with (LAB/'series.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            run(root)
    analyze(root)
