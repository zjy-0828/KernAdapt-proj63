# SPDX-License-Identifier: MIT
"""Strict, offline receipt checks shared by every cooperation workload."""
import hashlib
import json
from pathlib import Path
import re
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text())


def one(pattern, text):
    hits = re.findall(pattern, text, re.M)
    require(len(hits) == 1, f'{pattern} matched {len(hits)} times')
    return hits[0]


def fields(line):
    parts = [item.split('=', 1) for item in line.split() if '=' in item]
    require(len(parts) == len(dict(parts)), 'duplicate field')
    return dict(parts)


def check(root):
    root = Path(root)
    ident, result = (read(root / f'{name}.json') for name in ('identity', 'result'))
    expected = {p.name: sha(p) for p in root.iterdir() if p.name != 'result.json' and p.is_file()}
    require(result['files'] == expected and result['ok'] is True, f'failed or mutated boot {root}')
    require(expected.keys() >= {'serial.log','qmp.jsonl','identity.json','stderr.log',
                                'schedstat.before.json','schedstat.after.json'}, 'missing files')
    require(result['start_mono_ns'] == ident['start_mono_ns'] < result['end_mono_ns'], 'bad host time')
    mode, test = ident['mode'], ident['test']
    cmd = ident['command']
    require('pc,accel=kvm' in cmd and '-S' in cmd and cmd[cmd.index('-smp')+1] == '6', 'KVM arguments')
    hashes = ident['sha256']
    for arg in ('-kernel', '-initrd', '-bios'):
        require(cmd[cmd.index(arg)+1] in hashes, 'unbound '+arg)
    lines = [json.loads(line) for line in (root / 'qmp.jsonl').read_bytes().splitlines()]
    requests = {line['id']: line for line in lines if 'execute' in line}
    answers = {line['id']: line['return'] for line in lines if 'return' in line}
    def answer(name):
        key, = [k for k,v in requests.items() if v['execute'] == name]
        return answers[key]
    require(answer('query-kvm') == {'enabled': True, 'present': True}, 'not KVM')
    require([answers[k]['status'] for k,v in requests.items() if v['execute'] == 'query-status']
            == ['prelaunch','paused'], 'QMP state')
    require(answer('cont') == answer('stop') == {} and any(v['execute']=='quit' for v in requests.values()),
            'QMP lifecycle')
    threads = sorted(answer('query-cpus-fast'), key=lambda r:r['cpu-index'])
    require([t['cpu-index'] for t in threads] == list(range(6)), 'wrong CPU count')
    before, after = (read(root/f'schedstat.{k}.json') for k in ('before','after'))
    require(before.keys() == after.keys() and len(before) == 7, 'thread count')
    for group in (before, after):
        require(len({v['cpu'] for v in group.values()}) == 7, 'CPU overlap')
        for key,v in group.items():
            require(v['affinity'] == [v['cpu']] == before[key]['affinity'], 'thread moved')
    pin = [before[str(t['thread-id'])]['cpu'] for t in threads]
    busy = sum(int(v['schedstat'].split()[0]) - int(before[k]['schedstat'].split()[0])
               for k,v in after.items())
    raw = (root / 'serial.log').read_text(errors='strict')
    require('Linux version 6.18.0 ' in raw and 'Hypervisor detected: KVM' in raw and
            'Switched to clocksource kvm-clock' in raw, 'guest kernel/clock')
    reject = test=='reject'
    if reject:
        require(mode=='K4' and raw.count('libbpf:')==1 and
                "libbpf: failed to initialize skeleton BPF object 'scx_lockcoop': -EMFILE" in raw and
                'Too many open files' in raw and 'Could not open LOCKCOOP_SKEL' in raw and
                'LOCKCOOP_READY' not in raw and 'BPF scheduler "' not in raw, 'unexpected rejection')
        one(r'^KA_REJECT code=1 limit=16 state=disabled seq=0$', raw)
        one(r'^KA_SANITY mutex=1 rwsem=1 sem_reader=1 typed=1 typed_reader=1 class=FAIR rounds=256 bad=0$', raw)
        one(r'^KA_CLEAN state=disabled seq=0$', raw)
    scan=raw.replace('libbpf: failed to initialize skeleton BPF object', 'expected EMFILE') if reject else raw
    require(not re.search(r'Kernel panic|BUG:|WARNING: CPU:|Oops:|KA_FAIL |watchdog: .*lockup|'
                          r'rcu: .*stall|sched_ext:.*(error|abort)|blocked for more than|soft lockup|'
                          r'libbpf:.*(fail|error)|(?:lost|map_fail|map_failed|failed|underflow|ambiguous)=[1-9]',
                          scan, re.I), 'kernel, verifier, loss or accounting fault')
    one(rf'^KA_BEGIN mode={mode} test={test} state=disabled seq=0 rt_us=950000$', raw)
    one(r'^KA_DONE rc=0$', raw)
    if not reject:
        active = mode != 'K0'
        status = 'enabled seq=1' if active else 'disabled seq=0'
        pid = one(rf'^KA_ONLINE pid=(\d+) state={status}$', raw)
        one(rf'^KA_AFTER pid={pid} state={status}$', raw)
        one(rf'^KA_CLEAN state=disabled seq={int(active)}$', raw)
        require((int(pid) > 1) == active, 'pid mismatch')
        if active:
            for expr in (r'^KA_UNLOAD rc=0 state=disabled seq=1$', r'^LOCKCOOP_READY attached=1$',
                         r'^EXIT: unregistered from user space$', r'^MUTEX_PI_TOTAL .* failed=0$',
                         r'^LockBoost profile=.* allow_inf=no$', r'^map_fail=0 .* underflow=0 .*'):
                if expr.startswith('^map_fail'):
                    require(re.search(expr, raw, re.M), 'missing map counters')
                else:
                    one(expr, raw)
            require(len(re.findall('sched_ext: BPF scheduler "lockcoop" enabled',raw)) == 1
                    and len(re.findall('sched_ext: BPF scheduler "lockcoop" disabled',raw)) == 1, 'SCX reset')
            require(raw.index('KA_ONLINE') < raw.index('KA_AFTER') < raw.index('KA_UNLOAD') < raw.index('KA_CLEAN'),
                    'incorrect attach order')
            for hook in ('lock_enter','lock_exit','unlock_enter','fentry','fexit'):
                one(rf'^MUTEX_(?:ORDINARY|INTERRUPT)_LINK hook={hook} tracing=1 id=[1-9]\d* prog=[1-9]\d* btf=[1-9]\d*$', raw)
            if mode == 'base':
                one(r'^MUTEX_PI_STATUS lost=0 map_failed=0$', raw)
        else:
            require('MUTEX_PI_' not in raw and 'BPF scheduler "' not in raw, 'baseline attached')
        if test == 'regress':
            for marker in ('CHECK','GUARD','CHAIN','ASSIST'):
                one(rf'P63{marker} PASS$',raw)
        if test in ('regress','sanity'):
            enabled = int(ident['flavor'] != 'off')
            cls = 'EXT' if active else 'FAIR'
            one(rf'^KA_SANITY mutex={enabled} rwsem={enabled} sem_reader={enabled} typed={enabled} '
                rf'typed_reader={enabled} class={cls} rounds=256 bad=0$', raw)
        if 'KA_METER ' in raw:
            boot = fields(one(r'^(KA_METER .*)$', raw))
            require(all((int(boot[n])>0)==active for n in ('attach_ns','detach_ns')), 'activation clock')
            val=int(ident['flavor']!='off')
            one(rf'^KA_POST KA_SANITY mutex={val} rwsem={val} sem_reader={val} typed={val} '
                rf'typed_reader={val} class=FAIR rounds=256 bad=0$',raw)
    return dict(mode=mode, test=test, flavor=ident['flavor'], pin=pin, host_cpu_ns=busy,
                kernel=hashes[cmd[cmd.index('-kernel')+1]], initrd=hashes[cmd[cmd.index('-initrd')+1]],
                bpf=next(h for p,h in hashes.items() if p.endswith('/scx_lockcoop.bpf.o')),
                serial=expected['serial.log'])


if __name__ == '__main__':
    for folder in sys.argv[1:]:
        print(Path(folder).name, json.dumps(check(folder), sort_keys=True))
