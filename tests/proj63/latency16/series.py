"""Run serial independent cold boots from fixed images, retaining all outcomes."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def order(arms,blocks):
    if len(set(arms))!=len(arms):
        raise ValueError('duplicate label')
    if blocks==2:
        # Mirror the order for a two-boot screening pair only.
        return [arms,arms[::-1]]
    if len(arms)==4:
        # Williams order, position and first-order carryover balance per cycle.
        base=['0132','1203','2310','3021']
    elif len(arms)==3:
        base=['012','210','120','021','201','102']
    elif len(arms)==2:
        base=['01','10']
    else:
        base=['0']
    if blocks>1 and blocks%len(base):
        raise ValueError('partial cycle')
    return [''.join(arms[int(j)] for j in base[i%len(base)]) for i in range(blocks)]


def run(args):
    images={x.split('=',1)[0]:Path(x.split('=',1)[1]).resolve(strict=True) for x in args.images}
    arms=''.join(images)
    if len(arms)!=len(args.images) or not 1<=len(arms)<=4 or not arms.isalpha():
        raise ValueError('expected one letter per arm')
    seq=order(arms,args.blocks)
    digest={k:sha(p) for k,p in images.items()}
    base=args.out.resolve()
    base.mkdir(parents=True,exist_ok=False)
    plan=dict(images={k:str(p) for k,p in images.items()},sha256=digest,params=args.params,
              order=seq,timeout=args.timeout,source=sha(Path(__file__)),launcher=sha(HERE/'boot.py'),
              protocol=sha(HERE/'PROTOCOL.md'),prepared_ns=time.time_ns(),
              prepared_mono_ns=time.monotonic_ns(),host_boot=sha(Path('/proc/sys/kernel/random/boot_id')))
    (base/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    failed=0
    for number,cycle in enumerate(seq,1):
        for label in cycle:
            name=f'{number:02}-{label}'
            if sha(images[label])!=digest[label]:
                raise ValueError('image drift: '+label)
            print(time.strftime('%F %T'),name,flush=True)
            cmd=[sys.executable,str(HERE/'boot.py'),str(images[label]),str(base/name),
                 args.params,'--timeout',str(args.timeout)]
            rc=subprocess.call(cmd)
            with (base/'outcomes.jsonl').open('a') as f:
                print(json.dumps(dict(name=name,rc=rc,end_ns=time.time_ns(),end_mono_ns=time.monotonic_ns())),file=f)
            if rc:
                failed+=1
                if failed>=2:
                    raise RuntimeError('two failures; pause for investigation')
    return bool(failed)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('params')
    p.add_argument('images',nargs='+')
    p.add_argument('--blocks',type=int,required=True)
    p.add_argument('--timeout',type=int,default=450)
    a=p.parse_args()
    with (HERE.parents[2]/'results/dec16/series.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        sys.exit(run(a))
