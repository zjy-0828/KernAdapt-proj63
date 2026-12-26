# SPDX-License-Identifier: MIT
"""Audit both stage4 pressure arms. Exit 0 for progress, 1 for zero service,
2 for invalid evidence. A subset verdict applies only to the selected logs.
"""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import re
from statistics import median

from windows import SCENES

ERROR = re.compile(r'BUG:|WARNING:|Call Trace:|Kernel panic|Oops:|soft lockup|hard LOCKUP|'
                   r'scheduling while atomic|KCSAN:|KASAN:|UBSAN:|KA_PRESSURE FAIL|'
                   r'GUEST_FAIL|general protection fault|INFO: task .* blocked for', re.I)
UINT = 2**32


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


@lru_cache(None)
def coefficients(steps):
    # stage3/pressure.c work(seed, steps) is affine modulo 2**32.
    a, b = 1, 0
    for _ in range(steps):
        a = a * 1664525 % UINT
        b = (b * 1664525 + 1013904223) % UINT
    return a, b


def checksum(steps, offset, count):
    a, b = coefficients(steps)
    return (a * (count * offset + count * (count - 1) // 2) + b * count) % UINT


def role(row, hdr, index, line):
    scene, n, mixed, paced, slow, start, end, done = hdr
    (sc, i, pid, cpu, fifo, prime, first_half, second_half, pending, first, req,
     got, drop, peak_req, peak_got, observed, p99, gap, retry, acquired, released,
     total, boosts) = row
    reader = index < n
    j = index if reader else index - n
    expected = (1 + j % 2, 30) if reader else (3 + j, 60 - 10*j if mixed else 50)
    require((sc, i) == (scene, index) and pid > 0 and (cpu, fifo) == expected,
            'role, PID, placement or priority mismatch')
    require((0 < prime < start) if reader else prime == 0, 'bad prime')
    require(start <= first <= req < end and req <= got <= drop <= done,
            'bad request/acquisition/drop order')
    require(first <= peak_req <= req and peak_req <= peak_got <= got,
            'bad peak timestamps')
    require((peak_req == req and peak_got == got) or (peak_req < req and peak_got <= req),
            'overlapping peak and last acquisition')
    require(pending == int(got >= end), 'pending disagrees with cutoff')
    require(max(first_half, second_half, boosts, total) < UINT, 'counter overflow')
    count = first_half + second_half
    attempts = count + pending
    peak = peak_got - peak_req
    require(attempts and peak >= got - req and p99 <= peak, 'invalid count or peak')
    require(max(min(peak_got, end) - peak_req, min(got, end) - req)
            <= observed <= min(peak, end - first), 'invalid visible wait')
    require(first_half == 0 or first < (start + end)//2, 'late first half')
    if not pending:
        require(bool(second_half) == (got >= (start + end)//2), 'invalid last half')
    if attempts == 1:
        require(first == req == peak_req and got == peak_got and gap == 0,
                'invalid sole request')
    else:
        require(gap * (attempts - 1) <= req - first, 'invalid minimum gap')
        if paced and not reader:
            require(gap >= 200000, 'writer pacing violation')
    if attempts < 100:
        require(p99 == peak, 'invalid nearest-rank P99')
    if reader:
        require(retry == acquired == released == 0, 'unexpected reader retry')
    else:
        require(done <= retry <= acquired <= released, 'invalid post-drain retry')
    # Reader work includes priming but skips pending. Writers also work after cutoff.
    work = count + (1 if reader else pending)
    steps = (16384 if j == slow else 2048) if reader else 512
    require(boosts <= work and total == checksum(steps, j, work), 'work checksum or boosts')
    return dict(role=('R' if reader else 'W') + str(j), line=line, pid=pid,
                count=count, first_half=first_half, second_half=second_half,
                pending=pending, peak_ns=peak, p99_ns=p99, retry_start_ns=retry, retry_end_ns=released)


def parse(raw, arm, block):
    mode = 3 if block <= 8 else 2
    group = int(arm == 'G')
    lines = raw.decode('utf-8').splitlines()
    records = []
    for line, value in enumerate(lines, 1):
        if ERROR.search(value):
            raise ValueError(f'line {line}: {value[:160]}')
        if value.lstrip().startswith(('Command line:', 'Kernel command line:', 'R2ARM',
                                     'KA_PRESSURE', 'GUEST_', 'reboot: Restarting')):
            records.append((line, value))
    it = iter(records)
    line = 0

    def take(prefix):
        nonlocal line
        line, value = next(it, (len(lines)+1, ''))
        require(value.startswith(prefix), f'expected {prefix}, found {value[:80]!r}')
        return value

    def exact(value):
        require(take(value) == value, f'expected exact {value}')

    def numbers(kind, size):
        parts = take('KA_PRESSURE ' + kind + ' ').split()[2:]
        require(len(parts) == size and all(re.fullmatch(r'[0-9]{1,20}', x)
                or (kind == 'WINDOW' and i == 4 and x == '-1')
                for i, x in enumerate(parts)), f'invalid {kind} fields')
        values = list(map(int, parts))
        require(max(values) < 2**64, 'integer overflow')
        return values

    try:
        for prefix in ('Command line:', 'Kernel command line:'):
            modes = [x for x in take(prefix).split() if x.startswith('ka_pressure=')]
            require(modes == [f'ka_pressure={mode + 4*group}'], 'wrong boot mode')
        exact(f'R2ARM group={group}')
        begin = f'KA_PRESSURE BEGIN {mode} 1 1 950000 1000000 '
        require(re.fullmatch(begin + '[0-9a-f]{16}', take(begin)), 'invalid BEGIN')
        wins = []
        previous = 0
        for scene in range(0 if mode == 3 else 4, 12):
            hdr = numbers('WINDOW', 8)
            sc, n, _, _, _, start, end, done = hdr
            require(sc == scene and tuple(hdr[1:5]) == SCENES[scene], 'unexpected scene')
            duration = 250000000 if scene < 4 else 2000000000
            require(previous < start and end-start == duration and done >= end,
                    'wrong window order, duration or drain')
            rows = []
            for i in range(n + 3):
                row = numbers('ROW', 23)
                rows.append(role(row, hdr, i, line))
            require(len({r['pid'] for r in rows}) == len(rows), 'duplicate PID')
            previous = done
            for writer in reversed(rows[n:]):
                require(writer['retry_start_ns'] >= previous, 'wrong writer retry order')
                previous = writer['retry_end_ns']
            wins.append(dict(scene=scene, start_ns=start, end_ns=end, drain_ns=done-end, readers=rows[:n], writers=rows[n:]))
        for tag in ('KA_PRESSURE END', 'GUEST_DONE', 'reboot: Restarting system'):
            exact(tag)
        extra = next(it, None)
        require(extra is None, f'unexpected record {extra}')
        return wins
    except ValueError as exc:
        raise ValueError(f'line {line}: {exc}') from exc


def stats(rows):
    counts = [r['count'] for r in rows]
    return dict(samples=len(rows), zero=counts.count(0), total=sum(counts),
                minimum=min(counts), median=median(counts), maximum=max(counts),
                pending=sum(r['pending'] for r in rows),
                max_wait_ns=max(r['peak_ns'] for r in rows),
                median_window_p99_ns=median(r['p99_ns'] for r in rows),
                max_window_p99_ns=max(r['p99_ns'] for r in rows))


def summary(wins):
    readers = [r for w in wins for r in w['readers']]
    writers = [r for w in wins for r in w['writers']]
    rows = readers + writers
    return dict(windows=len(wins), readers=stats(readers), writers=stats(writers),
                by_role={k: stats([r for r in rows if r['role'] == k])
                         for k in sorted({r['role'] for r in rows})},
                any_zero_reader_windows=sum(any(not r['count'] for r in w['readers']) for w in wins),
                all_zero_reader_windows=sum(all(not r['count'] for r in w['readers']) for w in wins),
                pending_windows=sum(any(r['pending'] for r in w['readers'] + w['writers']) for w in wins),
                max_drain_ns=max(w['drain_ns'] for w in wins))


def audit(path, batches, blocks, details=False):
    seen = {}
    arms = {}
    errors = []
    for arm in 'QG':
        data = []
        for batch in batches:
            for block in blocks:
                name = f'{batch}-{block}-{arm}.log'
                try:
                    raw = (path/name).read_bytes()
                    wins = parse(raw, arm, block)
                    for w in wins:
                        key = (w['scene'], w['start_ns'], w['drain_ns'])
                        require(key not in seen, f"duplicate window {w['scene']} from {seen.get(key)}")
                        seen[key] = name
                except (ValueError, OSError) as exc:
                    raise ValueError(f'{name}: {exc}') from exc
                for w in wins:
                    w.update(batch=batch, block=block, file=name)
                    for r in w['readers'] + w['writers']:
                        if not r['count']:
                            errors.append(dict(file=name, scene=w['scene'], line=r['line'],
                                               role=r['role'], reason='zero service before cutoff'))
                data.extend(wins)
        arms[arm] = dict(overall=summary(data),
                         by_scene={s: summary([w for w in data if w['scene'] == s])
                                   for s in sorted({w['scene'] for w in data})},
                         by_batch={b: summary([w for w in data if w['batch'] == b])
                                   for b in batches})
        if details:
            arms[arm]['windows'] = data
    return dict(status='FAIL' if errors else 'PASS', arms=arms, errors=errors)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path)
    p.add_argument('--batches', nargs='+', type=int, default=[1, 2, 3])
    p.add_argument('--blocks', nargs='+', type=int, default=list(range(1, 13)))
    p.add_argument('--details', action='store_true', help='include per-window actor records')
    a = p.parse_args()
    try:
        for name, ids, limit in [('batches', a.batches, 3), ('blocks', a.blocks, 12)]:
            require(len(set(ids)) == len(ids) and min(ids) >= 1 and max(ids) <= limit,
                    f'{name} must be distinct IDs in 1..{limit}')
        result = audit(a.directory, a.batches, a.blocks, a.details)
        result.update(batches=a.batches, blocks=a.blocks,
                      scope='full' if len(a.batches)*len(a.blocks) == 36 else 'subset')
    except ValueError as exc:
        result = dict(status='INVALID', errors=[dict(reason=str(exc))])
    print(json.dumps(result))
    return {'PASS': 0, 'FAIL': 1, 'INVALID': 2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
