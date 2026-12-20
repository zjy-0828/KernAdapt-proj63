#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the continuous holdout's registration, membership and one-clock chronology.

Run alongside control_stats.py, verify_decisions.py and recovery.py. Those replay
the actual guest records, decisions and EMFILE recovery. No guest or Git needed.
"""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
OLD = REPO / 'evidence/proj63/2026-12-18-kernadapt-cooperation'
REV = '881153f82d51a4c455d7b02554b9ceb677e290b1'
FIRST = 'd0fa3673824e5413faf99c0d8c206fd79e576885c55a5bc5536909dcf1b261d7'
CURRENT = '6579d8167418d776da8679787292bb6a1b91d6eac42b25dd2687396fc73ae70e'
METHODS = '7a35dd8d8d6253eef19a08c1b83dc8e8c30892874bbfef89750aedcaf0362ecf'
HOST = 'af269a303f912454e6738561911d9d0cd9f3778f2efa1496fc57fbbaffcb1aeb'


def require(ok, where):
    if not ok:
        raise ValueError(f'continuous holdout mismatch: {where}')


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def registration(root, evidence):
    methods = evidence / 'methods.sha256'
    require((evidence/'revision').read_bytes() == (REV+'\n').encode(), 'source revision')
    require(digest(methods) == METHODS and digest(evidence/'host.json') == HOST, 'preflight files')
    entries = [s.split('  ', 1) for s in methods.read_text().splitlines()]
    require(len({name for _, name in entries}) == len(entries) == 9, 'method inventory')
    for expected, name in entries:
        require(digest(REPO/name) == expected, name)

    reg = evidence / 'registered'
    for name in ('plan.json', 'plan.sha256', 'training.json'):
        require(digest(root/name) == digest(reg/name), name)
    require(digest(reg/'plan.json') == CURRENT and
            (reg/'plan.sha256').read_bytes() == (CURRENT+'  plan.json\n').encode(), 'plan seal')
    plan = read(reg/'plan.json')
    base = OLD / 'registration/control'
    require(digest(base/'plan.json') == FIRST, 'original holdout plan')
    old = read(base/'plan.json')
    resumed = read(OLD/'registration/resumed/plan.json')
    require(plan == dict(old, host=plan['host'], ts=plan['ts'], utc=plan['utc']) and
            plan['host'] not in (old['host'], resumed['host']) and
            plan['utc'] > resumed['utc'] > old['utc'], 'inputs or host epochs')
    require(plan['training'] == digest(reg/'training.json') == digest(base/'training.json') and
            plan['qa'] == digest(OLD/'qualification/diagnostic.json') and
            plan['pilot'] == digest(OLD/'qualification/pilot.json'), 'prior evidence')
    for name, expected in plan['code'].items():
        require(digest(REPO/name) == expected, name)
    host = read(evidence/'host.json')
    require(not host['errors'] and host['kvm_api'] == 12 and host['pin'] == plan['pin'] and
            len({host['main'], *host['pin']}) == 7, 'host configuration')
    return plan, host


def previous_serials():
    with (OLD/'control-report/signals.csv').open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    require(Counter(r['segment'] for r in rows) == {'initial':385, 'resumed':105}, 'old segments')
    serials = {r['serial'] for r in rows}
    failure = read(OLD/'analyses/control-recovery.json')
    serials.update(failure[k] for k in ('profile_serial', 'rejected_serial', 'serial'))
    require(len(serials) == 493, 'old boot identities')
    return serials


def check(root, evidence):
    plan, host = registration(root, evidence)
    batches = plan['batches']
    require(len(batches) == 98 and not (root/'resumed').exists(), 'not one continuous run')
    for name in plan['names']:
        orders = [c['order'] for c in batches if c['name'] == name]
        require(orders[:2] == ['ABC', 'CBA'] and
                Counter(orders[2:]) == {''.join(p):2 for p in permutations('ABC')}, name)
    cases = [dict(key='rejection', order='B'), *batches]
    summary = read(root/'summary.json')
    require(set(summary) == {c['key'] for c in cases}, 'summary inventory')
    require(set(root.rglob('closed.json')) == {root/k/'closed.json' for k in summary}, 'closures')
    prior = previous_serials()
    serials, boots = set(), set()
    # Compare only readings on this boot's host monotonic clock.
    last = plan['ts']
    for case in cases:
        key = case['key']
        d = root/key
        order = case['order']
        require(order == read(d/'committed.json')['order'] == summary[key]['order'] and
                summary[key]['closure'] == digest(d/'closed.json'), key)
        times = [last]
        for arm in ('observe', *order, 'confirm'):
            if arm == 'confirm':
                times.extend([read(d/'assessed.json')['mono_ns'], read(d/arm/'committed.json')['mono_ns']])
            if arm != 'observe':
                require(read(d/arm/'manifest.json')['protocol'] == CURRENT, d/arm)
            boot = d/arm/'boot'
            boots.add(boot)
            ident, result = read(boot/'identity.json'), read(boot/'result.json')
            require(ident['host_boot'] == plan['host'] and ident['host'][2] == host['kernel'] and
                    ident['host'][4] == host['machine'] and result['ok'] is True and
                    result['files']['identity.json'] == digest(boot/'identity.json') and
                    ident['start_mono_ns'] == result['start_mono_ns'], boot)
            for point in ('before', 'after'):
                threads = read(boot/f'schedstat.{point}.json')
                require({r['cpu'] for r in threads.values()} == {host['main'], *host['pin']}, boot)
            serial = digest(boot/'serial.log')
            require(serial == result['files']['serial.log'] and serial not in prior and
                    serial not in serials, boot/'serial.log')
            serials.add(serial)
            times.extend([result['start_mono_ns'], result['end_mono_ns']])
            if arm == 'observe':
                times.extend([read(d/'collected.json')['mono_ns'], read(d/'committed.json')['mono_ns']])
        times.append(read(d/'closed.json')['mono_ns'])
        require(all(a < b for a, b in zip(times, times[1:])), f'overlap or late decision at {key}')
        last = times[-1]
    require(len(serials) == len(boots) == 493, 'boot count')
    for name in ('identity.json', 'result.json', 'serial.log'):
        require({p.parent for p in root.rglob(name)} == boots, name)
    print('Verified 9 methods, 14 screens, 84 balanced blocks and 3 recovery boots.')
    print('493 distinct new guests, one host epoch, strictly ordered closures. Plan', CURRENT)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('CONTROL_ROOT', type=Path)
    parser.add_argument('EVIDENCE_ROOT', type=Path)
    args = parser.parse_args()
    check(args.CONTROL_ROOT, args.EVIDENCE_ROOT)
