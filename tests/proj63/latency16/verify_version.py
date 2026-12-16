"""Independent offline replay. Supply a batch directory with plan.json and NN-arm folders."""
from functools import lru_cache
from itertools import permutations
import hashlib
import json
from pathlib import Path
import re
from statistics import median
from struct import Struct
import sys

ROW = Struct('<40Q')
IDS = [4, 6, 14]
ROLES = dict(G='2b35893', A='ab926dd', I='1ffef4f')
FILES = ('identity.json', 'result.json', 'schedstat.before.json', 'schedstat.after.json',
         'serial.log', 'qmp.jsonl', 'rows.bin', 'stderr.log')


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(data):
    return hashlib.sha256(data).hexdigest()


@lru_cache(None)
def checksum(n):
    # Compose powers of the affine burn recurrence modulo 2**32.
    a, b, x = 1664525, 1013904223, 1
    while n:
        if n & 1:
            x = (a*x + b) & 0xffffffff
        a, b = a*a & 0xffffffff, (a+1)*b & 0xffffffff
        n >>= 1
    return x





def monitor(raw, result, cwd):
    q = list(map(json.loads, raw['qmp.jsonl'].splitlines()))
    check('QMP' in q[0] and [x['event'] for x in q if 'event' in x] ==
          ['RESUME', 'STOP', 'SHUTDOWN'], 'QMP events')
    pairs = [x for x in q[1:] if 'event' not in x]
    names = 'qmp_capabilities query-status query-kvm query-cpus-fast cont stop query-status pmemsave quit'
    check(len(pairs) == 18, 'QMP length')
    for i, name in enumerate(names.split(), 1):
        args = dict(val=result['addr'], size=result['bytes'], filename=cwd + '/rows.bin') if i == 8 else {}
        check(pairs[2*i-2] == dict(execute=name, arguments=args, id=i) and
              pairs[2*i-1]['id'] == i and 'return' in pairs[2*i-1], name)
    check(pairs[5]['return'] == dict(enabled=True, present=True) and
          not pairs[3]['return']['running'] and not pairs[13]['return']['running'], 'KVM')
    cpus = {x['cpu-index']: str(x['thread-id']) for x in pairs[7]['return']}
    check(set(cpus) == set(range(6)) and len(set(cpus.values())) == 6, 'vCPU')
    pre, post = [json.loads(raw['schedstat.' + p + '.json']) for p in ('before', 'after')]
    check(pre.keys() == post.keys() and len(pre) == 7, 'host tasks')
    for tid, target in [(cpus[i], 2*i+2) for i in range(6)] + [(next(iter(set(pre)-set(cpus.values()))), 0)]:
        for snap in (pre, post):
            check(snap[tid]['cpu'] == target and snap[tid]['affinity'] == [target], 'affinity')


def clocks(serial):
    rows = re.findall(r'P63CLOCK phase=(\d+) cpu=(\d+) cs=5 seq=(\d+) set=(\d+) hres=1 '
                      r'min=(\d+) max=(\d+) bad=0 change=0$', serial, re.M)
    samples = re.findall(r'P63D (\d+) (\d+) (\d+) ([0-9,]+)$', serial, re.M)
    check(len(rows) == serial.count('P63CLOCK') == 12 and len(samples) == 192 and
          len({row[2:4] for row in rows}) == 1, 'clock continuity')
    for j, (a, b, _, _, lo, hi) in enumerate(rows):
        check((int(a), int(b)) == divmod(j, 6), 'clock CPU')
        values = []
        for phase, cpu, offset, csv in samples[16*j:16*j+16]:
            v = list(map(int, csv.split(',')))
            check((a, b, len(values)) == (phase, cpu, int(offset)) and len(v) == 32, 'clock chunk')
            values.extend(v)
        check(0 < min(values) == int(lo) and max(values) == int(hi), 'clock range')
    return max(int(x[-1]) for x in rows)



EXTENDED = Struct('<57Q')


def layout(stride):
    check(stride in (ROW.size, EXTENDED.size), 'unsupported stride')
    return ROW if stride == ROW.size else EXTENDED


def actor_ids(s, hcpu=3):
    roles = re.findall(r'P63ACT role=(\d+) pid=(\d+) cpu=(\d+) fifo=(\d+)$', s, re.M)
    check(len(roles) == s.count('P63ACT') == 6 and len({r[1] for r in roles}) == 6, 'actors')
    for i, (r, pid, cpu, fifo) in enumerate(roles):
        check(int(pid) > 0 and (int(r), int(cpu), int(fifo)) ==
              (i, (1, 2, 4, 1, 2, hcpu)[i], (10, 10, 20, 40, 40, 80)[i]), 'actor identity')
    return tuple(int(r[1]) for r in roles)


def extension(x, actors, holders, extra, primary, expect, series):
    # H's target is the bridge in CHAIN. X and both L slots name the primary.
    if len(x) == 40:
        return
    expect(x[5] == actors[5] and x[53] == 19, 'H.pid_restore')
    for j in range(2):
        if j < holders:
            expect(x[40+j] == actors[j] and x[42+j] == primary > 0, f'L{j}.pid_object')
        else:
            expect(not any(x[40+j:50:2]), f'L{j}.unused_extension')
    if extra:
        expect(x[50:53] == (actors[2], primary, 79), 'X.pid_object_restore')
    else:
        expect(not any(x[50:53]), 'X.unused_extension')
    for role, offset, step in [('H', 54, 1)] + [(f'L{j}', 44+j, 2) for j in range(holders)]:
        values = x[offset:offset+3*step:step]
        expect(all(t < 2**63 for t in values), role+'.counter_wrap')
        if series is not None:
            for key, value in zip(('nvcsw', 'nivcsw', 'run_delay_ns'), values):
                series.setdefault(role+'.'+key, []).append(value)


def distributions(series):
    # Deltas bracket the worker body, including unlock. They are not a
    # decomposition of H wait. A zero does not establish schedstat availability.
    result = {}
    for name, values in series.items():
        v = sorted(values)
        result[name] = dict(n=len(v), nonzero=sum(bool(t) for t in v), min=v[0], max=v[-1],
                            total=sum(v), **{'p'+str(p): v[(len(v)*p+99)//100-1]
                                             for p in (50, 95, 99)})
    return result or None


def read_rows(data, floor, cases, warm, row=ROW, actors=None):
    records = row.iter_unpack(data)
    prev = 0
    objects = {}
    hpid = None
    metrics = {}
    for i, n in cases:
        series = {}
        waits = []
        for seq in range(warm + 1024):
            x = next(records)
            msg = f'{i}/{n}/{seq}'
            check(x[:3] == (i, n, seq), 'sequence ' + msg)
            hpid = hpid or x[5]
            check(x[5] == hpid > 0 and objects.setdefault(i, x[7]) == x[7] > 0, 'identity ' + msg)
            check(x[6] == x[38] == 3 and x[12] == 1 and x[15] == checksum(n) and
                  not any(x[16:37]) and x[39] == 0, 'CPU/checksum/unused ' + msg)
            if actors is not None:
                check(hpid == actors[5], 'H actor ' + msg)
            extension(x, actors, 1, False, x[7], lambda ok, why: check(ok, why+' '+msg),
                      series if seq >= warm else None)
            held, start, end, release = x[8:12]
            attempt, got, done = x[3], x[4], x[37]
            check(prev < held < start < end < release and held < attempt < end < got < done,
                  'contention/order ' + msg)
            check(x[13:15] == (19, 89), 'donation/restoration ' + msg)
            prev = max(done, release)
            if seq >= warm:
                waits.append(got-attempt)
        waits.sort()
        stats = {f'p{p}': waits[(len(waits)*p+99)//100-1] for p in (50, 95, 99)}
        metrics[f'{i}/{n}'] = dict(**stats, max=waits[-1], min=waits[0],
                                  clock_ok=waits[0]//100 > floor)
        if series:
            metrics[f'{i}/{n}']['scheduler'] = distributions(series)
    check(len(set(objects.values())) == 3, 'objects')
    return metrics


def boot(path, plan):
    warm = plan['warm']
    count = 6 * (warm + 1024)
    check([p for p in plan['params'].split() if p.startswith('p63.warm=')] ==
          [f'p63.warm={warm}'], 'warm parameter')
    raw = {k: (path / k).read_bytes() for k in FILES}
    meta, result = [json.loads(raw[k]) for k in FILES[:2]]
    cwd, cmd = meta['cwd'], meta['command']
    check(Path(cwd).name == path.name and not meta['self_test'] and not result['self_test'] and
          result['ok'] and not raw['stderr.log'] and result['end_ns'] > meta['start_ns'], 'exit')
    check(cmd[1:14] == '-machine pc,accel=kvm -cpu host -S -smp 6 -m 512M -nodefaults -display none -no-reboot'.split()
          and cmd[16] == '-bios' and cmd[18:22] == ['-qmp', 'stdio', '-serial', 'file:serial.log']
          and len(cmd) == 26 and len(meta['sha256']) == 4 and
          all(re.fullmatch('[0-9a-f]{64}', meta['sha256'][p]) for p in [cmd[0], cmd[17], cmd[-3]]),
          'QEMU identity')
    check(cmd[-4:] == ['-kernel', plan['image'], '-append',
          'console=ttyS0,115200 loglevel=7 panic=-1 ' + plan['params']] and
          meta['sha256'][cmd[-3]] == plan['sha256'], 'command')
    row = layout(result['stride'])
    check(0 < result['addr'] < 512*1024**2 - count*row.size and result['rows'] == count and result['stride'] == row.size and
          result['bytes'] == len(raw['rows.bin']) == count*row.size and
          result['sha256'] == digest(raw['rows.bin']), 'dump identity')
    monitor(raw, result, cwd)
    s = raw['serial.log'].decode('ascii').replace('\r', '')
    check(s.count('Kernel command line: ' + cmd[-1] + '\n') == 1 and
          'clocksource: Switched to clocksource kvm-clock' in s and
          not re.search(r'BUG:|WARNING:|Oops:|Kernel panic|Call Trace:', s), 'serial')
    params = dict(re.findall(r'p63\.(short|long)=(\d+)', cmd[-1]))
    a, b = int(params.get('short', 32000)), int(params.get('long', 320000))
    check(0 < a < b <= 0xffffffff, 'work sizes')
    cases = [(i, n) for i in IDS for n in (a, b)]
    check(re.findall('P63BEGIN .*', s) == [
        f'P63BEGIN n=1024 u=10000 warm={warm} mask=4050 short={a} long={b} med=1500000 pi=11111']
        and re.findall('P63DONE .*', s) == [f'P63DONE id={i} loops={n} rows={j*(warm+1024)}'
        for j, (i, n) in enumerate(cases, 1)] and re.findall('P63DUMP .*', s) ==
        [f"P63DUMP addr={result['addr']:x} bytes={count*row.size} rows={count} stride={row.size}"], 'metadata')
    floor = clocks(s)
    return dict(start=meta['start_ns'], end=result['end_ns'], sha256={k: digest(v) for k, v in raw.items()},
                F=floor, ns=read_rows(raw['rows.bin'], floor, cases, warm, row, actor_ids(s))), meta['sha256']

def analyze(root):
    raw = (root / 'plan.json').read_bytes()
    plan = json.loads(raw)
    order = plan['order']
    screen = order == ['XX']
    first = [''.join(p) for p in permutations('GAI')]
    check(plan['roles'] == ROLES and plan['ids'] == IDS and plan['warm'] in (32, 256) and
          plan['n'] == 1024 and (screen or order == first + first[::-1]), 'plan')
    names = ['01-X', '02-X'] if screen else [f'{i:02}-{c}' for i, block in enumerate(order, 1)
                                             for c in block]
    check({p.name for p in root.iterdir() if p.is_dir() and re.match(r'^\d+-', p.name)} ==
          set(names), 'boot set')
    boots = {}
    previous = 0
    identity = None
    for name in names:
        try:
            b, hashes = boot(root / name, plan)
            identity = identity or hashes
            check(hashes == identity and previous < b['start'], 'order or image')
            previous = b['end']
            boots[name] = b
        except Exception as exc:
            raise ValueError(f'{name}: {exc}') from exc
    check(len({bool('scheduler' in next(iter(b['ns'].values()))) for b in boots.values()}) == 1, 'mixed strides')
    check(len({b['sha256']['rows.bin'] for b in boots.values()}) == len(names), 'duplicate dumps')
    keys = boots[names[0]]['ns']
    report = dict(warm=plan['warm'], params=plan['params'], order=order, plan_sha256=digest(raw), identity=identity, roles=ROLES, boots=boots,
                  clock_ok=all(m['clock_ok'] for b in boots.values() for m in b['ns'].values()),
                  scope='same-image repeats only; descriptive statistics including failed gates')
    if screen:
        gaps = {}
        for key in keys:
            a, b = [boots[n]['ns'][key]['p50'] for n in names]
            gaps[key] = dict(gap_pct=100*abs(a-b)/min(a,b), ok=20*abs(a-b) <= min(a,b))
        report.update(screen=gaps, screen_ok=report['clock_ok'] and all(g['ok'] for g in gaps.values()))
    else:
        report['reduction_pct'] = comparisons(boots, keys)
    return report


def comparisons(boots, keys):
    out = {}
    for old, new in ('GA', 'GI', 'AI'):
        pair = out[old + '_to_' + new] = {}
        for key in keys:
            pair[key] = {}
            for metric in ('p50', 'p95', 'p99', 'max'):
                diffs = []
                for i in range(1, 13):
                    a, b = [boots[f'{i:02}-{arm}']['ns'][key][metric] for arm in (old, new)]
                    diffs.append(100*(a-b)/a)
                ordered = sorted(diffs)
                pair[key][metric] = dict(values=diffs, median=median(diffs),
                    iqr=median(ordered[6:])-median(ordered[:6]), worst=min(diffs),
                    improved=sum(x > 0 for x in diffs), ties=diffs.count(0))
    return out


if __name__ == '__main__':
    print(json.dumps(analyze(Path(sys.argv[1])), indent=2))
