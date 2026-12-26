# SPDX-License-Identifier: MIT
"""Verify complete SPROG serial. 0 progress, 1 zero service, 2 invalid evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROLES = ('W0', 'W1', 'W2', 'R0')
SCENES = ('equal', 'burst', 'continuous', 'continuous_reversed')
ERROR = re.compile(r'BUG:|WARNING:|Call Trace:|Oops:|Kernel panic|SPROG FAIL|GUEST_FAIL|'
                   r'KASAN:|KCSAN:|UBSAN:|soft lockup|hard LOCKUP|scheduling while atomic|'
                   r'possible circular locking|possible recursive locking|inconsistent lock state|'
                   r'general protection fault|INFO: task .* blocked for', re.I)


def check(ok, line, why):
    if not ok:
        raise ValueError(f'line {line}: {why}')


def totals(rows):
    count = sum(r['served'] for r in rows)
    cpu = sum(r['runtime_ns'] for r in rows)
    return dict(actor_windows=len(rows), zero=sum(not r['served'] for r in rows),
                served=count, minimum=min(r['served'] for r in rows),
                pending=sum(r['pending'] for r in rows),
                max_wait_ns=max(r['peak_ns'] for r in rows),
                sum_wait_ns=sum(r['sum_wait_ns'] for r in rows),
                runtime_ns=cpu, cpu_ns_per_in_window_acquisition=cpu/count if count else None)


def verify(raw):
    lines = raw.decode('utf8').splitlines()
    records = []
    for i, value in enumerate(lines, 1):
        check(not ERROR.search(value), i, value[:200])
        value = re.sub(r'^\[\s*[0-9]+\.[0-9]+\]\s*', '', value)
        if value.lstrip().startswith(('SPROG', 'GUEST_', 'reboot: Restarting')):
            records.append((i, value))
    it = iter(records)

    def take(tag, size=0):
        line, value = next(it, (len(lines)+1, ''))
        if not size:
            check(value == tag, line, f'expected {tag}, got {value[:120]!r}')
            return
        parts = value.split()[2:]
        check(value.startswith('SPROG ' + tag + ' ') and len(parts) == size and
              all(re.fullmatch('[0-9]{1,20}', v) for v in parts), line, f'invalid {tag}')
        values = list(map(int, parts))
        check(max(values) < 2**64, line, 'u64 overflow')
        return line, values

    take('SPROG BEGIN 1 6 8 200000000')
    windows, failures = [], []
    previous = 0
    for k in range(8):
        line, (window, scene, spin, start, end, done) = take('WINDOW', 6)
        check((window, scene, spin) == (k, k//2, (k ^ (k//2)) & 1), line, 'wrong arm or scene')
        check(previous < start and end-start == 200000000 and done >= end, line, 'bad interval')
        previous = done
        arm = 'spin' if spin else 'native'
        rows = []
        for j, role in enumerate(ROLES):
            line, (wi, actor, pid, cpu, fifo, served, pending, restored, bursts,
                   first, req, got, drop, peak_req, peak_got, wait, runtime) = take('ROW', 17)
            expected = 40 if scene == 0 else (10, 60, 60, 20)[j]
            check((wi, actor, cpu, fifo) == (k, j, 4-j if scene == 3 else j+1, expected)
                  and 0 < pid < 2**31, line, 'role, CPU, priority or PID mismatch')
            check(start <= first <= req < end and req <= got <= drop <= done, line, 'bad timestamps')
            check(pending == int(got >= end) and 0 < restored == served+pending < 2**32,
                  line, 'pending or restored mismatch')
            check(first <= peak_req <= req and peak_req <= peak_got <= got and
                  ((peak_req == req and peak_got == got) or (peak_req < req and peak_got <= req)),
                  line, 'bad peak interval')
            peak = peak_got-peak_req
            check(got-req <= peak <= wait <= min(peak*restored, got-first),
                  line, 'bad wait accounting')
            if restored == 1:
                check(first == req and peak_req == req, line, 'sole request mismatch')
            expected_bursts = 0
            if scene == 1 and j in (1, 2):
                expected_bursts = (served - int(not pending and drop >= end)) // 16
            check(bursts == expected_bursts and 0 < runtime < 2**63, line, 'burst or CPU mismatch')
            rows.append(dict(role=role, line=line, pid=pid, cpu=cpu, fifo=fifo, served=served,
                             pending=pending, restored=restored, bursts=bursts, first_ns=first,
                             last_req_ns=req, last_got_ns=got, last_drop_ns=drop,
                             peak_req_ns=peak_req, peak_got_ns=peak_got, peak_ns=peak,
                             sum_wait_ns=wait, runtime_ns=runtime))
            if not served:
                failures.append(dict(window=k, scene=SCENES[scene], arm=arm, role=role,
                                     line=line, reason='zero in-window acquisitions',
                                     raw=lines[line-1]))
        check(len({r['pid'] for r in rows}) == 4, line, 'duplicate PID')
        windows.append(dict(window=k, scene=SCENES[scene], arm=arm, start_ns=start,
                            end_ns=end, done_ns=done, drain_ns=done-end, rows=rows, **totals(rows)))
    for tag in ('SPROG END', 'GUEST_DONE', 'reboot: Restarting system'):
        take(tag)
    extra = next(it, None)
    if extra:
        raise ValueError(f'unexpected extra record {extra}')
    arms = {}
    for arm in ('native', 'spin'):
        wins = [w for w in windows if w['arm'] == arm]
        rows = [r for w in wins for r in w['rows']]
        arms[arm] = dict(**totals(rows), zero_windows=sum(w['zero'] > 0 for w in wins),
                         max_drain_ns=max(w['drain_ns'] for w in wins),
                         by_role={role: totals([r for r in rows if r['role'] == role])
                                  for role in ROLES})
    return dict(status='FAIL' if failures else 'PASS', arms=arms, windows=windows, errors=failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('serial', type=Path)
    path = parser.parse_args().serial
    out = dict(serial=str(path))
    try:
        raw = path.read_bytes()
        out['sha256'] = hashlib.sha256(raw).hexdigest()
        out.update(verify(raw))
    except (ValueError, OSError) as exc:
        out.update(status='INVALID', errors=[dict(reason=str(exc))])
    print(json.dumps(out, indent=2))
    return {'PASS': 0, 'FAIL': 1, 'INVALID': 2}[out['status']]


if __name__ == '__main__':
    raise SystemExit(main())
