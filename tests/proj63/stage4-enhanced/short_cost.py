# SPDX-License-Identifier: MIT
"""Validate a KAX guest serial and emit one within-image report per boot."""
import argparse
import collections
import functools
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

N, OPS = 32, 4096
ORDER = (0, 1) + (0, 1, 1, 0) * 3
ARMS = ('Q', 'GROUP')
BAD = re.compile(r'(?im)\b(?:BUG:|WARNING:|Oops:|general protection fault|kernel panic|'
                 r'Call Trace:|KASAN:|KCSAN:|UBSAN:|soft lockup|hard LOCKUP|'
                 r'sleeping function called|possible circular locking dependency|'
                 r'rcu[^\n]*stall|INFO: task .* blocked|KAX FAIL|clocksource .*unstable)')


def require(ok, error):
    if not ok:
        raise ValueError(error)


@functools.lru_cache(None)
def work(x, n):
    for _ in range(n):
        x = (1664525 * x + 1013904223) & 0xffffffff
    return x


def quantile(data, p):
    return sorted(data)[(len(data) * p + 99) // 100 - 1]


def per_pair(totals, ops):
    means = [x / ops for x in totals]
    return dict(batch_means_ns=means, mean_ns=statistics.mean(means),
                median_batch_ns=statistics.median(means))


def inspect(data):
    raw = data.decode('utf-8')
    bad = BAD.search(raw)
    require(not bad, 'kernel diagnostic ' + (bad.group() if bad else ''))
    lines = raw.splitlines()
    require(lines.count('GUEST_DONE') == lines.count('KAX PASS') == 1, 'completion markers')
    require(lines.count('clocksource: Switched to clocksource kvm-clock') == 1, 'kvm-clock witness')
    require(lines.count('KAX BEGIN 2 12 32 4096 950000 1000000') == 1, 'configuration')
    require(lines.index('clocksource: Switched to clocksource kvm-clock') <
            lines.index('KAX BEGIN 2 12 32 4096 950000 1000000') <
            lines.index('KAX PASS') < lines.index('GUEST_DONE'), 'marker order')
    stream = iter(x for x in lines if 'KAX' in x)

    def record(tag, count, prefix=()):
        line = next(stream, '')
        require(re.fullmatch('KAX ' + tag + r'( [0-9]+){' + str(count) + '}', line),
                f'expected {tag}, got {line!r}')
        row = tuple(map(int, line.split()[2:]))
        require(row[:len(prefix)] == prefix, f'{tag}: expected {prefix}, got {row}')
        require(all(v < 2**64 for v in row), 'numeric overflow')
        return row[len(prefix):]

    record('BEGIN', 6, (2, 12, 32, 4096, 950000, 1000000))
    pids = set()
    for role, fifo in enumerate((10, 15, 80)):
        pid, cpu, priority = record('ROLE', 4, (role,))
        require(pid > 0 and pid not in pids and (cpu, priority) == (role + 1, fifo), 'actor')
        pids.add(pid)
    base = [record('BASE', 2, (b,))[0] for b in range(12)]
    require(min(base) > 0, 'zero CPU baseline')
    out = dict(status='PASS', scope='same-image rwsem API microbenchmark',
               serial_sha256=hashlib.sha256(data).hexdigest(), empty_probe_cpu=per_pair(base, N),
               solo=[], donation_handoff=[])
    for rw, operation in enumerate(('read', 'write')):
        solo = collections.defaultdict(list)
        for b, a in enumerate(ORDER):
            wall, cpu = record('SOLO', 5, (rw, b, a))
            require(min(wall, cpu) > 0, 'empty solo batch')
            if b >= 2:
                solo[a].append((wall, cpu))
        for a, name in enumerate(ARMS):
            wall, cpu = zip(*solo[a])
            out['solo'].append(dict(api=name, op=operation, pairs_per_batch=OPS,
                                    wall=per_pair(wall, OPS), cpu=per_pair(cpu, OPS)))
    last = 0
    for readers in (1, 2):
        for loops in (512, 4096, 32768):
            waits, batches, switches, winners = ([[], []] for _ in range(4))
            for b, a in enumerate(ORDER):
                total = 0
                for i in range(N):
                    req, got, cpu, nv, winner, prio, *peers = record('X', 19, (readers, loops, b, a, i))
                    require(last < req < got, f'bad writer sequence at {req}')
                    require(winner < readers and prio == 19, f'bad PI witness at {req}')
                    for j in range(readers):
                        held, start, pre, checksum = peers[4*j:4*j+4]
                        require(last < held < req < start < pre <= got, f'bad overlap at {req}')
                        require(checksum == work(2*i + 1 + j, loops), f'wrong work at {req}')
                    require(not any(peers[4*readers:]), 'inactive reader present')
                    last = got
                    total += cpu
                    if b >= 2:
                        waits[a].append(got - req)
                        switches[a].append(nv)
                        winners[a].append(winner)
                require(total > 0, 'empty writer runtime batch')
                if b >= 2:
                    batches[a].append(total)
            for a, name in enumerate(ARMS):
                values = waits[a]
                require(len(values) == 192 and len(batches[a]) == 6, 'wrong population')
                out['donation_handoff'].append(dict(api=name, readers=readers, steps=loops,
                    n=len(values), wait_p50_ns=quantile(values, 50),
                    wait_p99_ns=quantile(values, 99), wait_max_ns=max(values),
                    writer_cpu=per_pair(batches[a], N), switches=sum(switches[a]),
                    first_witness_counts=[winners[a].count(j) for j in range(readers)],
                    zero_switch_count=switches[a].count(0),
                    one_switch_count=switches[a].count(1),
                    multiple_switch_count=sum(x > 1 for x in switches[a])))
    record('PASS', 0)
    require(next(stream, None) is None, 'trailing records')
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('serial', type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.serial.read_bytes())
    except (OSError, ValueError) as exc:
        print(json.dumps(dict(status='HOLD', error=str(exc))), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
