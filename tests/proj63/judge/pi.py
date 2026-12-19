# SPDX-License-Identifier: MIT
"""Offline PI witnesses from KernAdapt's archived Linux 6.18 diagnostics (AI-assisted).

The stricter local-workspace general_check.py also reads rows.bin and guest
identity files. This portable check covers only recorded serial events and
the enabled/disabled configurations. Diagnostic times are not benchmarks.
"""
from collections import deque
import gzip
import hashlib
from pathlib import Path
import re
import sys
import zlib

CHECKS = Path(__file__).resolve().parents[3] / 'evidence/proj63/2026-12-16-latency/checks'
SWITCHES = ('MUTEX', 'RWSEM', 'RWSEM_READER', 'RWLOCK', 'RWLOCK_READER')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def serial(name, checks=CHECKS):
    manifest = 'selected-raw.sha256' if name == 'selected-diag' else 'disabled-raw.sha256'
    lines = (checks / manifest).read_text(encoding='ascii').splitlines()
    raw = gzip.decompress((checks / 'serial' / (name + '.log.gz')).read_bytes())
    digests = [sha for sha, path in (line.split() for line in lines)
               if path == f'raw/{name}/serial.log']
    require(digests == [hashlib.sha256(raw).hexdigest()], f'{name}: serial SHA-256')
    return raw.decode('utf-8')


def config_bits(config):
    bits = ''
    for switch in SWITCHES:
        key = f'CONFIG_PROJ63_{switch}_PI'
        values = re.findall(rf'^(?:{key}=.*|# {key} is not set)$', config, re.M)
        # Kconfig hides the dependent reader/rwlock switches when prerequisites are off.
        if values == [f'{key}=y']:
            bits += '1'
        else:
            require(values == [f'# {key} is not set'] or
                    (not values and switch not in ('MUTEX', 'RWSEM')), key)
            bits += '0'
    return bits


class Events:
    """Consume all matching records in order, including duplicate or malformed events."""
    def __init__(self, log):
        require('Linux version 6.18.0 ' in log and
                not re.search(r'Kernel panic|BUG:|WARNING:|P63\w+ FAIL', log), 'guest health')
        self.rows = deque(re.findall(
            r'^\[\s*\d+\.\d+\] P63((?:CHECK|GUARD|CHAIN|WAKECANCEL|WAKE|REL|BEGIN|DONE|DUMP)\b.*)$',
            log.replace('\r', ''), re.M))

    def expect(self, pattern):
        line = self.rows.popleft() if self.rows else '<end>'
        match = re.fullmatch(pattern, line)
        require(match, f'expected {pattern}, got {line}')
        return tuple(map(int, match.groups()))


def chain(events, withdraw_both):
    # chain_check.c: the bridge holds B and blocks on A. Both the bridge
    # and A's owner inherit the active donor's internal priority (99 - FIFO).
    case = int(withdraw_both)
    phases = [(1, 1), (2, 2), (3, 3), (4, 3), (4, 2)]
    if withdraw_both:
        phases.append((5, 1))
    fifo = {1: 20, 2: 55, 3: 80}
    for phase, donor in phases:
        prio = 99 - fifo[donor]
        events.expect(f'CHAIN edge case={case} phase={phase} donor={donor} '
                      f'owner_prio={prio} bridge_prio={prio} next={2 if donor == 3 else -1}')
    remaining = 1 if withdraw_both else 2
    events.expect(f'CHAIN case={case} highest_rc=-4 second_rc={-4 if withdraw_both else 0} '
                  f'x_after_a={99 - fifo[remaining]} x_order=1 second_order={0 if withdraw_both else 2} '
                  'restored=1 clean=1 reusable=1')


def diagnostics(events, notify):
    expect = events.expect
    expect('CHECK native rwlock read_write=1 preempt=1 irqsave=1 bh=1 restored=1')
    for lock in ('mutex', 'rwsem'):
        expect(f'CHECK {lock} cancel rc=-4 prio=120,59,24,59,120')
    expect('CHECK rwsem downgrade shared=1 exclusive_after=1')
    expect('CHECK progress reads=256 writes=256')
    expect('CHECK typed readers=79,74 donor=24 restored=79,74')
    expect('CHECK PASS')

    for case, rc in enumerate((-4, -4, 0, 0)):
        expect(f'GUARD case={case} rc={rc} next={1 if rc else 2} restored=1 exclusive=1')
    expect('GUARD count anon_last=1 cancel_sleep=1 next_sleep=1 next=1 clear=1')
    outcomes = expect(r'GUARD race cancel=(\d+) acquire=(\d+)')
    require(sum(outcomes) == 32, 'missing guard race outcomes')
    expect('GUARD PASS')
    chain(events, False)
    chain(events, True)
    expect('CHAIN PASS')

    for case, (on_guard, on_count) in enumerate(((1, 0), (1, 1), (0, 1))):
        expect(f'WAKE case={case} guard_wake={on_guard} after_count={on_guard} '
               f'count_wait={on_count} writer_nv=[1-9][0-9]* restored=1 reusable=1')
    if notify:
        for phase, rc in enumerate((-4, 0)):
            expect(f'WAKECANCEL case={phase + 3} phase={phase} pending=1 rc={rc} '
                   'drained=1 writer_nv=[1-9][0-9]* restored=1 reusable=1')
        expect('WAKECANCEL PASS')
    expect('WAKE PASS')

    # release_check.c: once parked, the remote writer may run before M.
    waits = []
    for i in range(32):
        a, parked, start, end, got, returned = expect(
            f'REL i={i} depth=1 M_count=(?:0|-2147483648) L_prio=89 '
            r'attempt=(\d+) parked=(\d+) M_start=(\d+) M_end=(\d+) got=(\d+) returned=(\d+)')
        require(0 < a < parked < start < end < returned and parked < got,
                f'REL round {i}: inconsistent release order')
        waits.append(got - a)
    expect(f'REL PASS mode=protected rounds=32 parked=32 exposed=0 protected=32 max_wait_ns={max(waits)}')


def verify(name, log, config):
    enabled = name != 'release-off'
    bits = '11111' if enabled else '00000'
    require(config_bits(config) == bits, 'PI config does not match guest profile')
    events = Events(log)
    if enabled:
        diagnostics(events, name == 'notify-cancel')
    else:
        require('P63JOBS' not in log, 'unexpected service with PI disabled')

    if enabled:
        n, u, short, long, med = 32, 64, 32000, 320000, 1500000
    else:
        n, u, short, long, med = 64, 10000, 320000, 1600000, 4000000
    events.expect(f'BEGIN n={n} u={u} warm=8 mask=fffffff short={short} long={long} '
                  f'med={med} pi={bits}')
    rows = 0
    for case in range(28):
        for loops in ((0,) if case in (0, 5, 13, 21) else (short, long)):
            rows += 8 + (n if loops else u)
            events.expect(f'DONE id={case} loops={loops} rows={rows}')
    events.expect(f'DUMP addr=[0-9a-f]+ bytes={rows * 456} rows={rows} stride=456')
    require(not events.rows, 'unexpected trailing events')


def main():
    for name in ('selected-diag', 'notify-cancel', 'release-off'):
        config = 'disabled.config' if name == 'release-off' else 'selected-core.config'
        try:
            verify(name, serial(name), (CHECKS / config).read_text(encoding='utf-8'))
        except (OSError, EOFError, ValueError, zlib.error) as error:
            sys.exit(f'{name}: {error}')
    print('PI serial replay | switches 11111 / 00000 | 28 cases per guest')
    print('mutex + rwsem cancellation: 120 -> 59 -> 24 -> 59 -> 120')
    print('A owner and B bridge: 19 -> 44 (donor retained) -> 79 (both withdrawn)')
    print('Readers: exclusion, anonymous last exit, signal/wakeup, 64 protected releases')


if __name__ == '__main__':
    main()
