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
SELECTED=tuple(x[:2] for x in (PATCH/'series').read_text().splitlines())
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


def compose(numbers,us,check_only,release_probe=False,watch=False,peer=False,wake=False,grant=False,poll=False,count=False,dispatch=False,join=False,owner=False,off=False):
    if len(set(numbers))!=len(numbers) or ('04' in numbers and '03' not in numbers):
        raise ValueError('04 requires 03, no duplicate patches')
    if '06' in numbers and numbers!=['06']:
        raise ValueError('local park is a separate experiment')
    for child,parent in [('10','09'),('11','10'),('12','11'),('12','08'),('13','12'),('14','13'),('15','01'),('16','11'),('16','04'),('17','14'),('18','17'),
                         ('19','17'),('20','17'),('21','17'),('22','17'),
                         ('23','20'),('23','21'),('23','22'),('24','20'),('24','22'),('25','17'),
                         ('26','20'),('27','08'),('28','05'),('28','21'),('28','22'),('29','25'),('30','22'),('31','23'),('32','30'),('33','11'),('34','30'),('35','31'),('35','25'),
                         ('36','21'),('36','22'),('38','16'),('38','30'),('38','37'),
                         ('39','36'),('39','20'),('40','39'),('40','25'),
                         ('41','05'),('41','22'),('42','22'),('43','25'),('44','38'),('45','39'),('46','45'),('47','45'),
                         ('48','08'),('48','23'),('49','48'),('50','43'),('51','46'),('52','45'),('53','36'),('54','36'),
                         ('55','48'),('55','45'),('56','40'),('57','56'),('58','25'),
                         ('59','55'),('60','55'),('59','40'),('60','40'),('61','58'),('62','58'),
                         ('63','56'),('64','63'),('65','58')]:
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
    if '35' in numbers and set(numbers) & {'18','24','26'}:
        raise ValueError('35 is a distinct dispatch experiment')
    if '40' in numbers and set(numbers) & {'35','24','18'}:
        raise ValueError('40 needs the normal service dispatch and join')
    if '55' in numbers and set(numbers) & {'46', '47', '49', '52'}:
        raise ValueError('55 chooses a separate direct-guard and local-service policy')
    if '52' in numbers and set(numbers) & {'46','47'}:
        raise ValueError('52 is a separate local-service dispatch strategy')
    if '46' in numbers and set(numbers) & {'35','40','44','47'}:
        raise ValueError('46 uses a separate first-guard observation')
    if '47' in numbers and '40' in numbers:
        raise ValueError('47 is measured separately from the assisted join trial')
    if '27' in numbers and '48' in numbers:
        raise ValueError('48 replaces the older order hint')
    if '59' in numbers and '60' in numbers:
        raise ValueError('59 and 60 require different signaling mechanisms')
    if '58' in numbers and '43' in numbers:
        raise ValueError('58 tests the original waiter spin, without 43')
    if '50' in numbers and set(numbers) & {'35', '40', '44', '46'}:
        raise ValueError('50 needs the unmodified writer-gate wrapper')
    if {'62','65'} <= set(numbers):
        raise ValueError('62 and 65 independently change the top waiter sample')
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
    if owner:
        if '58' not in numbers or any((join,release_probe,watch,peer,wake,grant,poll,count,dispatch)):
            raise ValueError('the X observer requires a separate late owner kernel')
        from owner_trace import probe
        probe(files)
    if join:
        if ('40' not in numbers or '57' in numbers or
            any((release_probe,watch,peer,wake,grant,poll,count,dispatch))):
            raise ValueError('join diagnosis requires an isolated #40 or #56 build')
        from join_probe import probe
        probe(files)
    if dispatch:
        if '39' not in numbers or grant or count or wake or poll or peer:
            raise ValueError('dispatch diagnosis is isolated on #39')
        from dispatch_probe import probe
        probe(files)
    if grant:
        from grant_probe import probe
        probe(files)
    if peer:
        if '35' not in numbers:
            raise ValueError('partner probe requires deferred service dispatch')
        def hook(name,tag,new):
            f='kernel/locking/'+name+'.c'
            if files[f].count(tag)!=1:
                raise ValueError('unexpected partner anchor '+name)
            files[f]=files[f].replace(tag,new)
        # The rtmutex code is included in rwsem.c in this private,
        # non-RT build. The observer runs outside all guard wait locks.
        tag=b'#define PROJ63_RWSEM_LOCAL_PI\n'
        hook('rwsem',tag,tag+b'extern void p63_peer_event(unsigned int phase);\n')
        tag=b'visited = proj63_first_guard(&slots[0].guard, &a->kick);'
        hook('rwsem',tag,b'p63_peer_event(0);\n\t\t'+tag)
        hook('rtmutex',b'\t\tcomplete(pending);',
             b'\t\tp63_peer_event(1);\n\t\tcomplete(pending);\n\t\tp63_peer_event(2);')
        tag=b'\tif (kick)\n\t\tcomplete(kick);'
        hook('rwsem',tag,b'\tif (kick) {\n\t\tp63_peer_event(3);\n\t\tcomplete(kick);\n\t}')
        tag=b'\t__rt_mutex_unlock(join);\n\treturn visited;'
        hook('rwsem',tag,b'\t__rt_mutex_unlock(join);\n\tif (delayed)\n\t\tp63_peer_event(4);\n\treturn visited;')
    if wake and '46' in numbers:
        from late_probe import probe
        probe(files)
    if wake:
        if '36' not in numbers:
            raise ValueError('last wake probe needs #36')
        rw='kernel/locking/rwsem.c'
        tag=b'static inline void __up_read(struct rw_semaphore *sem);\n'
        if files[rw].count(tag)!=1:
            raise ValueError('wake declaration')
        files[rw]=files[rw].replace(tag,tag+b'extern void p63_wake_event(struct rw_semaphore *, unsigned int);\n')
        tag=b'\t__up_read(sem);\n\trt_mutex_wake_up_q(&wqh);'
        if files[rw].count(tag)!=1:
            raise ValueError('wake release')
        files[rw]=files[rw].replace(tag,b'\tp63_wake_event(sem, 0);\n\t__up_read(sem);\n'
                                      b'\tp63_wake_event(sem, 1);\n\trt_mutex_wake_up_q(&wqh);')
        if '53' in numbers:
            key=b'\t\tif (proj63_publish_before_wake(sem, &s->guard))'
            if files[rw].count(key)!=1:
                raise ValueError('guard retirement probe')
            files[rw]=files[rw].replace(key,b'\t\tp63_wake_event(sem, 4);\n'+key)
        if '54' in numbers:
            key=b'atomic_cmpxchg(&rwb->readers, 1, 0) == 1) {\n'
            if files[rw].count(key)!=1:
                raise ValueError('guard/count probe')
            files[rw]=files[rw].replace(key,key+b'\t\tp63_wake_event(sem, 3);\n')
        rb='kernel/locking/rwbase_rt.c'
        if '42' in numbers:
            tag=b'\t\t/* The count wait is committed under wait_lock. */'
            change=tag+b'\n#ifdef rwbase_grant_deadline\n\t\tif (proj63_progress(rwb))\n' \
                      b'\t\t\tp63_wake_event(container_of(rwb, struct rw_semaphore, rwbase), 2);\n#endif'
        else:
            tag=b'\t\tif (proj63_progress(rwb))\n\t\t\tproj63_progress(rwb)->sleeping_for_count = true;'
            change=b'\t\tif (proj63_progress(rwb)) {\n' \
                   b'\t\t\tproj63_progress(rwb)->sleeping_for_count = true;\n' \
                   b'\t\t\tp63_wake_event(container_of(rwb, struct rw_semaphore, rwbase), 2);\n\t\t}'
        if files[rb].count(tag)!=1:
            raise ValueError('wake publication')
        files[rb]=files[rb].replace(tag,change)
    if count:
        from count_probe import probe
        probe(files,numbers)
    if poll:
        rt='kernel/locking/rtmutex.c'
        tag=b'\tif (!waiter->proj63_polling)\n'
        if '43' not in numbers or files[rt].count(tag)!=1:
            raise ValueError('poll handoff needs #43')
        files[rt]=files[rt].replace(tag,b'\t{\n'
             b'\t\textern void p63_poll_event(struct rt_mutex_base *, bool);\n\n'
             b'\t\tp63_poll_event(lock, waiter->proj63_polling);\n\t}\n'+tag)
        tag=(b'\t\t\t\traw_spin_unlock_irq_wake(&lock->wait_lock, wake_q);\n'
             b'\t\t\t\tagain = rtmutex_spin_on_owner_retry(lock, waiter, owner, &retry);\n')
        if files[rt].count(tag)!=1:
            raise ValueError('poll window needs the unlocked #43 spin')
        call=(b'\t\t\t\t{\n'
              b'\t\t\t\t\textern void p63_poll_window(struct rt_mutex_base *);\n\n'
              b'\t\t\t\t\tp63_poll_window(lock);\n'
              b'\t\t\t\t}\n')
        before,after=tag.split(b'\n',1)
        files[rt]=files[rt].replace(tag,before+b'\n'+call+after)
        if '50' in numbers:
            for tag,phase in ((b'\t\tp63_poll_event(lock, waiter->proj63_polling);\n',
                               b'waiter->proj63_polling ? 2 : 1'),
                              (b'\t\t\t\t\tp63_poll_window(lock);\n', b'0')):
                if files[rt].count(tag)!=1:
                    raise ValueError('gate poll probe anchor')
                pad=tag[:len(tag)-len(tag.lstrip())]
                call=(pad+b'{\n'+pad+b'\textern void p63_gate_event(struct rt_mutex_base *, unsigned int);\n\n'
                      +pad+b'\tp63_gate_event(lock, '+phase+b');\n'+pad+b'}\n')
                files[rt]=files[rt].replace(tag,tag+call)
    if release_probe and set(numbers) & {'59','60'}:
        from notify_probe import probe
        probe(files,'59' in numbers)
    if release_probe and '58' in numbers:
        from owner_probe import probe
        probe(files)
    if release_probe:
        # Deliberately widen one guard retirement in diagnostic kernels.
        rw='kernel/locking/rwsem.c'
        tag=b'if (likely(rt_mutex_cmpxchg_release(&s->guard, current, NULL)))'
        if '53' in numbers:
            tag=(b'if (likely(READ_ONCE(s->guard.owner) == current &&\n'
                 b'\t\t\t   rt_mutex_cmpxchg_release(&s->guard, current, NULL)))')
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
    if peer:
        record['peer']=True
    if wake:
        record["wake_probe"]=True
        if '46' in numbers:
            record['late_probe']=True
    if grant:
        record['grant_probe']=True
    if poll:
        record['poll_probe']=True
    if count:
        record['count_probe']=True
    if owner:
        record['owner_trace']=True
    if join:
        record['join_probe']=True
    if dispatch:
        record['dispatch_probe']=True
    if not check_only:
        if off and (tuple(numbers)!=SELECTED or us!=32 or set(record)!={'patches','us','output'}):
            raise ValueError('the disabled control must use the complete frozen series without probes')
        work=LAB/('Z' if off else 'C')
        meta=work/'.candidate.json'
        previous=json.loads(meta.read_text())['output'] if meta.exists() else PINS
        for name in PATHS:
            previous.setdefault(name, PINS[name])
        actual={p:sha((work/p).read_bytes()) for p in PATHS}
        if actual!=previous:
            raise ValueError(f'unaccounted edit to {work.name}, preserve for inspection')
        for name,data in files.items():
            if actual[name]!=sha(data):
                (work/name).write_bytes(data)
        meta.write_text(json.dumps(record,indent=2)+'\n')
    return record


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--set',default=','.join(SELECTED))
    p.add_argument('--us',type=int,choices=[4,8,16,32,64,96],default=32)
    p.add_argument('--check-only',action='store_true')
    p.add_argument('--release-probe',action='store_true')
    p.add_argument('--watch',action='store_true')
    p.add_argument('--peer-probe',action='store_true')
    p.add_argument('--wake-probe',action='store_true')
    p.add_argument('--grant-probe',action='store_true')
    p.add_argument('--poll-probe',action='store_true')
    p.add_argument('--count-probe',action='store_true')
    p.add_argument('--owner-trace',action='store_true')
    p.add_argument('--off',action='store_true',help='install the selected source in the dedicated disabled tree Z')
    p.add_argument('--join-probe',action='store_true')
    p.add_argument('--dispatch-probe',action='store_true')
    args=p.parse_args()
    numbers=[] if args.set=='p0' else args.set.split(',')
    print(json.dumps(compose(numbers,args.us,args.check_only,args.release_probe,args.watch,
                             args.peer_probe,args.wake_probe,args.grant_probe,args.poll_probe,args.count_probe,args.dispatch_probe,args.join_probe,args.owner_trace,args.off),indent=2))
