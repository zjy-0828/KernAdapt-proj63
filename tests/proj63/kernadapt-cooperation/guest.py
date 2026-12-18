#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cold-boot one diskless KVM guest. Preserve QMP, scheduler identity and serial bytes."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAB = Path(os.environ.get('KA_LAB', ROOT / 'results/coop')).resolve()
sys.path.insert(0, str(HERE.parent / 'latency16'))
from boot import Monitor, snapshot, digest, save, CPUS

FAIL = re.compile(rb'Kernel panic|BUG:|WARNING: CPU:|Oops:|watchdog: .*lockup|rcu: .*stall|KA_FAIL |sched_ext:.*(error|abort)|blocked for more than|soft lockup', re.I)
DUMP = re.compile(rb'KA_DUMP ([a-z0-9_]+) addr=([a-f0-9]+) bytes=(\d+) rows=(\d+) stride=(\d+)\r?\n')


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def command(out, flavor, mode, test, params):
    qroot = Path(os.environ.get('QEMU_ROOT', Path.home() / 'proj63-runtime/qemu/usr'))
    if not qroot.exists():
        qroot = Path('/usr')
    qemu = qroot / 'bin/qemu-system-x86_64'
    bios = qroot / 'share/seabios/bios-256k.bin'
    kernel = LAB / flavor / 'arch/x86/boot/bzImage'
    initrd = LAB / 'guest.cpio'
    env = {}
    if qroot != Path('/usr'):
        lib = qroot / 'lib/x86_64-linux-gnu'
        env = dict(LD_LIBRARY_PATH=f'{lib}:{qroot.parent}/lib/x86_64-linux-gnu',
                   QEMU_MODULE_DIR=str(lib / 'qemu'))
    need(re.fullmatch(r'[a-zA-Z0-9_-]+', mode) and re.fullmatch(r'[a-zA-Z0-9_-]+', test), 'label')
    need(all(re.fullmatch(r'ka\.[a-z_]+=[0-9]+', a) for a in params), 'numeric fixture arguments only')
    args = ['console=ttyS0,115200', 'loglevel=7', 'panic=-1', 'no_hash_pointers',
            'schedstats=enable', 'clocksource=kvm-clock', f'ka.mode={mode}', f'ka.test={test}', *params]
    if test == 'regress':
        need(flavor == 'diag', 'diagnostic image required')
        args += ['p63.check=1', 'p63.guard=1', 'p63.chaincheck=1', 'p63.assistcheck=1']
    cmd = [str(qemu), '-machine', 'pc,accel=kvm', '-cpu', 'host', '-S', '-smp', '6',
           '-m', '512M', '-nodefaults', '-display', 'none', '-no-reboot', '-nic', 'none',
           '-L', str(qroot / 'share/qemu'), '-bios', str(bios), '-qmp', 'stdio',
           '-serial', 'file:serial.log', '-kernel', str(kernel), '-initrd', str(initrd),
           '-append', ' '.join(args)]
    files = [qemu, bios, kernel, initrd, LAB / flavor / '.config', LAB / 'bpf/scx_lockcoop',
             LAB / 'bpf/scx_lockcoop.bpf.o', HERE / 'guest.py', HERE / 'init', HERE.parent / 'latency16/boot.py']
    return cmd, env, {str(f): digest(f) for f in files}


def execute(out, flavor, mode, test, params=(), timeout=120):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    result = dict(ok=False, start_ns=time.time_ns(), start_mono_ns=time.monotonic_ns())
    try:
        cmd, env, hashes = command(out, flavor, mode, test, params)
        save(out/'identity.json', dict(command=cmd, env=env, cwd=str(out), sha256=hashes, flavor=flavor,
              mode=mode, test=test, params=params, timeout=timeout, host=list(os.uname()),
              host_boot=digest(Path('/proc/sys/kernel/random/boot_id')), **result))
        with (out/'stderr.log').open('wb') as err, (out/'qmp.jsonl').open('wb', buffering=0) as log:
            vm = subprocess.Popen(cmd, env={**os.environ, **env}, cwd=out, bufsize=0,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
            try:
                q = Monitor(vm, log, timeout)
                need(not q.call('query-status')['running'] and q.call('query-kvm')['enabled'], 'not paused KVM')
                cpus = tuple(map(int, os.environ.get('KA_CPUS', ','.join(map(str, CPUS))).split(',')))
                threads = {r['cpu-index']: r['thread-id'] for r in q.call('query-cpus-fast')}
                need(set(threads) == set(range(6)) and len(cpus) == 6 and len(set(cpus)) == 6, 'topology')
                targets = {vm.pid: int(os.environ.get('KA_MAIN_CPU', '0')), **{threads[i]: c for i, c in enumerate(cpus)}}
                need(len(targets) == len(set(targets.values())) == 7, 'affinity')
                for tid, cpu in targets.items():
                    os.sched_setaffinity(tid, {cpu})
                snapshot(out, 'before', targets)
                q.call('cont')
                with (out/'serial.log').open('rb') as serial:
                    tail = b''
                    while True:
                        tail = tail[-512:] + serial.read()
                        if re.search(rb'KA_DONE rc=\d+\r?\n', tail):
                            break
                        need(vm.poll() is None, 'guest terminated prematurely')
                        time.sleep(min(q.left(), 0.02))
                q.call('stop')
                need(not q.call('query-status')['running'], 'guest still running')
                snapshot(out, 'after', targets)
                raw = (out/'serial.log').read_bytes()
                for name, addr, size, rows, stride in DUMP.findall(raw):
                    size, rows, stride, addr = int(size), int(rows), int(stride), int(addr, 16)
                    dest = out/(name.decode()+'.bin')
                    need(0 < size == rows * stride and addr + size <= 512 * 1024**2
                         and not dest.exists(), 'bad memory export')
                    q.call('pmemsave', val=addr, size=size, filename=str(dest))
                    need(dest.stat().st_size == size, 'short export')
                q.call('quit')
                need(vm.wait(timeout=q.left()) == 0, 'QEMU error')
            finally:
                if vm.poll() is None:
                    vm.terminate()
                    try:
                        vm.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        vm.kill()
                        vm.wait()
        need(not FAIL.search(raw) and b'KA_DONE rc=0' in raw and b'KA_CLEAN state=disabled' in raw,
             'guest rejected; inspect serial')
        result['ok'] = True
    except BaseException:
        result['error'] = traceback.format_exc()
        raise
    finally:
        result.update(end_ns=time.time_ns(), end_mono_ns=time.monotonic_ns())
        result['files'] = {p.name:digest(p) for p in sorted(out.iterdir()) if p.is_file()}
        save(out/'result.json', result)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('flavor', choices=('diag','off','measure'))
    p.add_argument('mode')
    p.add_argument('test')
    p.add_argument('params', nargs='*')
    p.add_argument('--timeout', type=int, default=120)
    a = p.parse_args()
    with (LAB/'guest.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = execute(a.out, a.flavor, a.mode, a.test, a.params, a.timeout)
    print('KVM completed', a.out, round((r['end_mono_ns']-r['start_mono_ns'])/1e9, 3), 's')
