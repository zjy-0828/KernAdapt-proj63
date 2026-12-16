"""Compose a C variant on verified P0 files. No writes to the P source."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[3]
LAB=ROOT/'results/dec16'
PATCH=ROOT/'kernel/patches/latency16'
BASE=ROOT/'kernel/patches/p0-1215/postimage.sha256'
PATHS=['kernel/locking/'+n+'.c' for n in ('rtmutex','rtmutex_api','rwsem','rwbase_rt')]
PATHS += ["kernel/locking/rtmutex_common.h", "include/linux/rwsem.h", "include/linux/proj63_thread_rwlock_reader.h"]
PINS={p:h for h,p in (s.split() for s in BASE.read_text().splitlines()) if p in PATHS}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def apply(d,data,reverse=False):
    subprocess.run(['patch','-p1','--batch','--no-backup-if-mismatch','--fuzz=0',
                    '-R' if reverse else '--forward'],input=data,cwd=d,check=True,
                   stdout=subprocess.PIPE)


def compose(numbers,us,check_only,release_probe=False,watch=False):
    if len(set(numbers))!=len(numbers) or ('04' in numbers and '03' not in numbers):
        raise ValueError('04 requires 03, no duplicate patches')
    if '06' in numbers and numbers!=['06']:
        raise ValueError('local park is a separate experiment')
    for child,parent in [('10','09'),('11','10'),('12','11'),('12','08'),('13','12'),('14','13'),('15','01'),('16','11'),('16','04'),('17','14'),('18','17'),
                         ('19','17'),('20','17'),('21','17'),('22','17'),
                         ('23','20'),('23','21'),('23','22'),('24','20'),('24','22'),('25','17'),
                         ('26','20'),('27','08'),('28','05'),('28','21'),('28','22'),('29','25'),('30','22'),('31','23'),('32','30'),('33','11')]:
        if child in numbers and parent not in numbers[:numbers.index(child)]:
            raise ValueError(f'{child} requires {parent} first')
    if '18' in numbers and set(numbers) & {'19', '20'}:
        raise ValueError('18 is a distinct experiment')
    if '24' in numbers and set(numbers) & {'15', '18', '19'}:
        raise ValueError('24 selects a separate join slowpath')
    if '25' in numbers and set(numbers) & {'15', '19'}:
        raise ValueError('25 selects a distinct mutex wait loop')
    if '15' in numbers and '19' in numbers:
        raise ValueError('15 and 19 both change pending ownership')
    pieces=[]
    for number in numbers:
        path,=PATCH.glob(number+'-*.patch')
        content=path.read_bytes()
        if number=='01':
            if content.count(b'ktime_get_ns() + 32000;')!=1:
                raise ValueError('remote poll constant')
            content=content.replace(b'ktime_get_ns() + 32000;',f'ktime_get_ns() + {1000*us};'.encode())
        pieces.append((path.name,content))
    with TemporaryDirectory() as tmp:
        d=Path(tmp)
        (d/'kernel/locking').mkdir(parents=True)
        (d/'include/linux').mkdir(parents=True)
        for name in PATHS:
            base=(LAB/'P'/name).read_bytes()
            if sha(base)!=PINS[name]:
                raise ValueError('P0 drift '+name)
            (d/name).write_bytes(base)
        for _,data in pieces:
            apply(d,data)
        files={p:(d/p).read_bytes() for p in PATHS}
        for _,data in reversed(pieces):
            apply(d,data,True)
        if any(sha((d/name).read_bytes())!=PINS[name] for name in PATHS):
            raise ValueError('reverse mismatch')
    if release_probe:
        # Deliberately widen one guard retirement in diagnostic kernels.
        rw='kernel/locking/rwsem.c'
        tag=b'if (likely(rt_mutex_cmpxchg_release(&s->guard, current, NULL)))'
        ret=b'return true;' if '21' in numbers else b'return false;'
        origin=tag+b'\n\t\t\t'+ret
        probe=(tag+b' {\n\t\t\textern void p63_release_probe(struct rw_semaphore *sem);\n'
               b'\n\t\t\tp63_release_probe(sem);\n\t\t\t'+ret+b'\n\t\t}')
        if files[rw].count(origin)!=1:
            raise ValueError('release probe target')
        files[rw]=files[rw].replace(origin, probe)
    if watch:
        if '30' not in numbers:
            raise ValueError('writer watch requires pair reservations')
        from admit_watch import probe
        probe(files)
    record=dict(patches={k:sha(v) for k,v in pieces},us=us if '01' in numbers else None,
                output={k:sha(v) for k,v in files.items()})
    if release_probe:
        record['release_probe']=True
    if watch:
        record['watch']=True
    if not check_only:
        work=LAB/'C'
        meta=work/'.candidate.json'
        previous=json.loads(meta.read_text())['output'] if meta.exists() else PINS
        for name in PATHS:
            previous.setdefault(name, PINS[name])
        actual={p:sha((work/p).read_bytes()) for p in PATHS}
        if actual!=previous:
            raise ValueError('unaccounted edit to C; preserve for inspection')
        for name,data in files.items():
            if actual[name]!=sha(data):
                (work/name).write_bytes(data)
        meta.write_text(json.dumps(record,indent=2)+'\n')
    return record


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--set',default='01,02,03,04,05,08,09,10,11,12,13,14,16,17')
    p.add_argument('--us',type=int,choices=[4,8,16,32,64,96],default=32)
    p.add_argument('--check-only',action='store_true')
    p.add_argument('--release-probe',action='store_true')
    p.add_argument('--watch',action='store_true')
    args=p.parse_args()
    print(json.dumps(compose(args.set.split(','),args.us,args.check_only,args.release_probe,args.watch),indent=2))
