"""Offline P0 source equivalence. Run with python3 -B, optionally --require-image."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
P0 = 'kernel/patches/p0-1215/'
REVS = ['2b35893a962987959c99762af96886c0fe455393',
        'ab926dd696698c0a1a59f84f97df3d32ce4560d8',
        '1ffef4f2c8960ad3a1a0e947c3e39d9c2e336a41']
MK = 'kernel/locking/Makefile'
BENCH = b'obj-y += p63bench.o\n'


def need(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=ROOT)


def blob(rev, path):
    return git('show', rev + ':' + path)


def manifest(name):
    path = P0 + name + '.sha256'
    raw = blob(REVS[-1], path)
    need(raw == blob(REVS[1], path) == (ROOT / path).read_bytes(), path)
    return {p: h for h, p in (line.split() for line in raw.decode().splitlines())}


def inputs():
    series = {}
    need(not git('ls-tree', REVS[0], P0), 'unexpected early P0')
    for i, (name, h) in enumerate(manifest('patches').items()):
        path = ('patches/proj63/' if i < 2 else P0) + name
        data = (ROOT / "kernel" / path if i < 2 else ROOT / path).read_bytes()
        for rev in REVS[0 if i < 2 else 1:]:
            need(data == blob(rev, path), rev + path)
        need(sha(data) == h, name)
        series[path] = data
    need(len(series) == 5, 'series')
    v5 = 'kernel/locking/rwlock/linux-6.18-v5.patch'
    raw = blob(REVS[0], v5)
    need(all(blob(r, v5) == raw for r in REVS), v5)
    pieces = re.split(rb'(?m)(?=^diff )', raw)
    clean = b''.join(p for p in pieces if p and not p.splitlines()[0].endswith(b'.orig'))
    need(clean == list(series.values())[2], 'V5 normalization')
    return series, sha(raw)


def audit(base, strict):
    series, raw = inputs()
    pre, post = manifest('preimage'), manifest('postimage')
    need(len(pre) == 17 and len(post) == 28, 'manifest sizes')
    bench = {}
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for p, h in pre.items():
            data = (base / 'N' / p).read_bytes()
            if p == MK and data.endswith(BENCH):
                data = data[:-len(BENCH)]
            need(sha(data) == h, 'N/' + p)
            (tree / p).parent.mkdir(parents=True, exist_ok=True)
            (tree / p).write_bytes(data)
        for patch in series.values():
            subprocess.run(['patch', '--batch', '--no-backup-if-mismatch', '--forward', '--fuzz=0', '-p1'],
                           cwd=tmp, input=patch, check=True, stdout=subprocess.PIPE)
        need({str(p.relative_to(tree)) for p in tree.rglob('*') if p.is_file()} == set(post),
             'patch output paths')
        for p, h in post.items():
            data = (tree / p).read_bytes()
            need(sha(data) == h, 'replayed ' + p)
            actual = (base / 'P' / p).read_bytes()
            if p == MK and actual.endswith(BENCH):
                actual = actual[:-len(BENCH)]
            need(actual == data, 'P/' + p)
        for kind in ('rwlock', 'rwsem'):
            fixture = (tree / f'kernel/locking/proj63_{kind}_fixture.c').read_bytes()
            need(fixture == blob(REVS[0], f'tests/proj63/{kind}-vm/fixture.c'), kind)
    for arm in ('N', 'P'):
        if (base / arm / MK).read_bytes().endswith(BENCH):
            data = (base / arm / 'kernel/locking/p63bench.c').read_bytes()
            need(data == Path(__file__).with_name('bench.c').read_bytes(), arm + ' bench')
            bench[arm] = sha(data)
    obj = base / 'obj-P'
    config = (obj / '.config').read_bytes()
    options = dict(re.findall(r'^CONFIG_(\w+)=(.*)$', config.decode(), re.M))
    active = {k for k in options if k.startswith('PROJ63_')}
    expected = {'PROJ63_' + k for k in
                'MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI'.split()}
    need(active == expected and all(options.get(k) == 'y' for k in
         expected | {'RT_MUTEXES', 'SMP', 'PREEMPT'}) and 'PREEMPT_RT' not in options, 'config')
    archive = obj / 'kernel/locking/built-in.a'
    members = []
    if archive.exists():
        members = [Path(x).name for x in subprocess.check_output(
            ['ar', 't', str(archive)], text=True).splitlines()]
        need({'mutex.o', 'rwsem.o', 'ww_rt_mutex.o', 'rtmutex_api.o'} <= set(members)
             and not any(n.startswith('proj63_') for n in members), 'locking archive')
    image = obj / 'arch/x86/boot/bzImage'
    digest = sha(image.read_bytes()) if image.is_file() and image.stat().st_size else None
    if strict:
        need(digest and members and ('p63bench.o' in members) == ('P' in bench), 'build pending')
    flags = {}
    binaries = {}
    for arm in ('N', 'P', 'O'):
        directory = base / ('obj-' + arm)
        cmd = directory / 'kernel/locking/.p63bench.o.cmd'
        if not cmd.is_file():
            continue
        flag = cmd.read_text().splitlines()[0].replace(str((base/arm).resolve()), '@')
        flags[arm] = sha(flag.encode())
        binaries[arm] = {p:sha((directory / p).read_bytes()) for p in
                         ('.config','arch/x86/boot/bzImage','kernel/locking/p63bench.o')}
        switches = {k:v for k,v in re.findall(r'^CONFIG_(\w+)=(.*)$', (directory/'.config').read_text(), re.M)
                    if not k.startswith('PROJ63_')}
        need(switches == {k:v for k,v in options.items() if not k.startswith('PROJ63_')},
             'non-project config difference')
    need(len(set(flags.values())) <= 1, 'compiler command drift')
    perf = [git('rev-parse',r+':tests/proj63/perf-vm').decode().strip() for r in REVS]
    need(len(set(perf)) == 1, 'historical timer change')
    return dict(historical_timer_tree=perf,normalized_command_sha256=flags, builds=binaries,
                revisions=REVS, early_packaged=False, raw_v5_sha256=raw,
                normalization='drop .orig diffs, share patches 4 and 5 from ' + REVS[1],
                patches={k: sha(v) for k, v in series.items()}, native=pre, normalized_P=post,
                bench_sha256=bench, config_sha256=sha(config), project_y=sorted(active),
                locking_members=members, P_bzImage_sha256=digest,
                scope='shared normalized P0 inputs, one P build snapshot, no historical binary claim')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-image', action='store_true')
    parser.add_argument('--base', type=Path, default=ROOT / 'results/dec16')
    args = parser.parse_args()
    print(json.dumps(audit(args.base, args.require_image), indent=2))
