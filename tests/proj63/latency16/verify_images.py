"""Check frozen timing binaries, Kbuild flags, core postimages and PI switches."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from candidate import compose, LAB, ROOT

HERE = Path(__file__).resolve().parent
P0 = ROOT / 'kernel/patches/p0-1215'
OPTIONS = ['MUTEX_PI', 'RWSEM_PI', 'RWSEM_READER_PI', 'RWLOCK_PI', 'RWLOCK_READER_PI']


def require(ok, name):
    if not ok:
        raise ValueError(name)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def manifest(path):
    return {p: h for h, p in (line.split() for line in path.read_text().splitlines())}


def fixture(directory):
    raw = (directory / 'bench.c').read_bytes()
    opts = {'LOCAL_CASE': int(b'P63LOCAL' in raw), 'CLOCK_LOCAL': 2 if b'P63OFFSET' in raw else int(b'P63APIC' in raw),
            'SERVICE': 3 if b'P63JOBS id=%u cpu=2' in raw else 2 if b'P63JOBS' in raw else int(b'P63SERVICE' in raw), 'EVENTS': 0}
    if b'P63PAD' in raw:
        opts['SEPARATE_LINES'] = 1
    if b'P63AGED' in raw:
        opts['AGED_ONCE'] = 1
    if b'P63XM' in raw:
        opts['EXTRA_MEDIUM'] = 1
    expected = subprocess.check_output([HERE / 'fixture.sh'],
        env={**os.environ, 'EXTRA_MEDIUM':'0', 'SEPARATE_LINES':'0', 'AGED_ONCE':'0', 'GRANT_TRACE':'0', 'DISPATCH_TRACE':'0', **{k:str(v) for k,v in opts.items()}})
    require(expected == raw, str(directory) + ' unexpected fixture or diagnostic code')
    return dict(options=opts, sha256=sha(raw))


def layout(d, bank):
    # Locate the fixture's BSS as a group, since other translation units
    # can have identically named file-local symbols. Check the linked map
    # and actual object extents, including independent X and H mutexes.
    names = {'primary','bridge','reference','sem','typed','inside','row',
             'loops','mode','kind','workers'}
    if bank:
        names.add('bank')
    obj = {n: (int(x,16),int(z,16)) for x,z,n in re.findall(
        r'^([a-f0-9]+) ([a-f0-9]+) b (\w+)$',(d/'bench.nm').read_text(),re.M) if n in names}
    require(set(obj)==names, 'fixture BSS names')
    symbols = re.findall(r'^([a-f0-9]+) b (\w+)$',(d/'System.map').read_text(),re.M)
    bases = {n:{int(x,16)-obj[n][0] for x,k in symbols if k==n} for n in names}
    base, = set.intersection(*bases.values())
    used = set()
    result = {}
    for name,(offset,size) in obj.items():
        start = base+offset
        lines = set(range(start//64, (start+size+63)//64))
        require(not start%64 and size>0 and used.isdisjoint(lines), 'shared line '+name)
        used.update(lines)
        result[name] = dict(address=hex(start),size=size)
    return result


def inspect(img):
    d = img.parent
    arm = d.name
    require(arm in ('N','P','O','B','C','Z'), 'unknown build arm')
    for rel, h in manifest(d/'SHA256SUMS').items():
        require(sha((d/rel).read_bytes()) == h, str(d/rel))
    config = dict(re.findall(r'^CONFIG_(\w+)=(.*)$', (d/'.config').read_text(), re.M))
    enabled = {k.removeprefix('PROJ63_') for k in config if k.startswith('PROJ63_')}
    expected = set() if arm in ('N','O','Z') else set(OPTIONS[:4] if arm=='B' else OPTIONS)
    require(enabled == expected and all(config['PROJ63_'+k]=='y' for k in enabled), 'PI switches')
    require(all(config.get(k)=='y' for k in ('X86_64','SMP','PREEMPT','RT_MUTEXES','KVM_GUEST')) and
            not any(k in config for k in ('PREEMPT_RT','LOCK_STAT','DEBUG_RT_MUTEXES')), 'control config')
    baseconf = {k:v for k,v in config.items() if not k.startswith('PROJ63_')}
    spec = manifest(P0/('preimage.sha256' if arm=='N' else 'postimage.sha256'))
    cand = None
    if arm in ('C','Z'):
        cand = json.loads((d/'candidate.json').read_text())
        replay = compose([p[:2] for p in cand['patches']], cand['us'] or 32, True)
        require(replay['patches']==cand['patches'] and all(
            replay['output'][p]==v for p,v in cand['output'].items()), 'candidate mismatch')
        if arm=='Z':
            from candidate import SELECTED
            require(cand==compose(SELECTED,32,True),'wrong disabled source')
        spec.update(replay['output'])
    fixture_info = fixture(d)
    spec['kernel/locking/p63bench.c'] = fixture_info['sha256']
    mk = 'kernel/locking/Makefile'
    core = LAB / ('N' if arm=='N' else 'P')
    raw = (core/mk).read_bytes().split(b'obj-y += p63')[0]
    require(sha(raw)==spec[mk], str(core) + ' Makefile')
    spec[mk] = sha(raw+b'obj-y += p63bench.o\n')
    source = manifest(d/'source.sha256')
    for p, h in source.items():
        require(h == (spec[p] if p in spec else sha((core/p).read_bytes())), str(d)+' '+p)
    members = [Path(p).name for p in (d/'members.txt').read_text().splitlines()]
    require(all(x in members for x in ('mutex.o','rtmutex_api.o','rwsem.o','qrwlock.o','p63bench.o'))
            and [x for x in members if x.startswith(('p63','proj63'))]==['p63bench.o']
            and ('ww_rt_mutex.o' in members)==('MUTEX_PI' in enabled), str(d)+' linked tests')
    flags = {}
    for obj in ('p63bench','mutex','rtmutex_api','rwsem'):
        cmd = (d/f'commands/{obj}.cmd').read_text().splitlines()[0]
        cmd = re.sub(r'/[^\s=]*?/results/dec16/'+arm+r'(?=/)', '@SRC', cmd)
        flags[obj] = sha(cmd.encode())
    details = {}
    if fixture_info['options'].get('SEPARATE_LINES'):
        require(config['X86_L1_CACHE_SHIFT']=='6', 'cache line size')
        details['layout'] = layout(d, 'RWSEM_PI' in enabled)
    return dict(**details, path=str(img), arm=arm, image_sha256=sha(img.read_bytes()),
        config_sha256=sha((d/'.config').read_bytes()), common_config=sha(json.dumps(baseconf,sort_keys=True).encode()),
        toolchain=(d/'compile.h').read_text().strip(), pi=sorted(enabled), candidate=cand,
        members=members, source=source, fixture=fixture_info, normalized_commands=flags)


def verify(root):
    plan = root if isinstance(root, dict) else json.loads((root/'plan.json').read_text())
    all_images = {}
    for label,path in plan['images'].items():
        d=inspect(Path(path))
        require(d['image_sha256']==plan['sha256'][label], 'plan hash ' + label)
        all_images[label]=d
    for key in ('toolchain','common_config','normalized_commands'):
        require(len({json.dumps(r[key],sort_keys=True) for r in all_images.values()})==1,
                f'inconsistent {key}')
    return all_images


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    print(json.dumps(verify(p.parse_args().run),indent=2,ensure_ascii=False))
