#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Audit a continuous control report from small receipts after binary replay.

Run as continuous/check_tables.py CONTROL_ROOT REPORT_DIR. The rejection
exercise and policy replay are separate checks. No guest or reporter imports.
"""
import argparse
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recount
from check_segments import SCENES, totals
from recount import j, matches, ok, read_table

ACTIONS = ('write nest_dsq total_ns debited_ns cancel restore restored_ns retry_rt '
           'deny peer_grants peer_denies peer_ns').split()
STRATEGIES = dict(A='off', B='always', C='adaptive')
PAIRS = ('A/B', 'A/C', 'B/C')
SLOTS = [('screen', i) for i in (1, 2)] + [('blocks', i) for i in range(1, 13)]


class Tables:
    """Consume rows by identity. Missing, duplicate and unused rows all fail."""
    def __init__(self, report):
        self.rows = {}
        self.counts = {}
        cycle = 'scene phase block'
        guest = cycle + ' arm'
        pair = 'scene pair metric'
        for name, fields in (
            ('signals', guest), ('cycles', cycle), ('decisions', guest),
            ('boots', guest), ('times', guest + ' endpoint'), ('tallies', 'scene arm'),
            ('gates', 'scene arm endpoint'), ('arms', 'scene arm metric'),
            ('pairs', pair), ('differences', pair + ' block')
        ):
            rows = self.rows[name] = {}
            for row in read_table(report, name + '.csv'):
                key = tuple(row[k] for k in fields.split())
                ok('segment' not in row and key not in rows, (name, key))
                rows[key] = row
            self.counts[name] = len(rows)

    def take(self, name, key, **expected):
        row = self.rows[name].pop(tuple(map(str, key)))
        for field, value in expected.items():
            same = (matches(row[field], value) if isinstance(value, float)
                    else row[field] == ('' if value is None else str(value)))
            ok(same, (name, key, field, row[field], value))

    def finish(self):
        for name, rows in self.rows.items():
            if rows:
                raise ValueError(('extra row', name, next(iter(rows))))
        print('Continuous control, 2 screens + 12 formal blocks per workload:',
              ', '.join(f'{k}={v}' for k, v in self.counts.items()))


def cycle(root, key, order, host, serials, tables):
    scene, phase, block = key
    path = f'{scene}/{phase}/{block:02d}'
    base = root / path
    ready = j(base / 'collected.json')['mono_ns']
    commit = j(base / 'committed.json')
    mark = j(base / 'assessed.json')
    close = j(base / 'closed.json')
    guard = commit['mono_ns'] - ready
    records, choices = {}, {}
    for arm in ('observe', *order, 'confirm'):
        d = base / arm
        r = records[arm] = j(d / 'measurement.json')
        serial = r['meta']['serial']
        wall = r['end'] - r['start']
        ok(serial not in serials and r['host_boot'] == host and wall == r['elapsed_ns'] > 0, (path, arm))
        serials.add(serial)
        choices[arm] = 'K1' if arm == 'observe' else j(d / 'decision.json')['guest_profile']
        tables.take('signals', (*key, arm), chosen=choices[arm], serial=serial, wall=wall,
                    path=path, host_cpu_ns=r['meta']['host_cpu_ns'], **r['meter'])
    obs = records['observe']
    start, stop = obs['start'], close['mono_ns']
    confirm = records['confirm']['elapsed_ns']
    guests = sum(r['elapsed_ns'] for r in records.values())
    ok(close['op'] == choices['confirm'] == mark['apply'] == mark['verdicts']['C']['next'], path)
    ok(commit['order'] == order and guard > 0 and stop - start >= guests, path)
    tables.take('cycles', key, path=path, order=order, start_ns=start, closed_ns=stop,
                whole_ns=stop-start, guests_ns=guests, outside_guests_ns=stop-start-guests,
                before_targets_ns=commit['mono_ns']-start, decision_and_guard_ns=guard,
                confirmation_ns=confirm)
    for pos, arm in enumerate(order, 1):
        r = records[arm]
        v = mark['verdicts'][arm]
        a, m = r['actions'], r['metrics']
        k = (*key, arm)
        chosen = choices[arm]
        meta = dict(pos=pos, chosen=chosen, serial=r['meta']['serial'],
                    path=path+'/'+arm, kernel=r['meta']['kernel'])
        natural = v.get('default_variation', [])
        variation = any(s.endswith('_regression') for s in natural)
        active = any(s.endswith('_regression') for s in v['reasons'])
        ok(active == v['regression'] and (not natural or v['decision'] == 'default'), k)
        c = arm == 'C'
        event = dict(arm=arm, strategy=STRATEGIES[arm], basis_serial=obs['meta']['serial'],
                     recommended_next=v['next'], applied_next=close['op'] if c else '',
                     confirmation_ns=confirm if c else '', verdict=v['decision'],
                     reasons='|'.join(v['reasons']), default_variation='|'.join(natural),
                     natural_exceeds=int(variation), regression=int(active),
                     threshold_exceeded=int(active or variation),
                     clock_warning=int(any(s.endswith('clock') for s in natural + v['reasons'])),
                     profile_ns=obs['elapsed_ns'] if c else 0,
                     decode_ns=ready-obs['end'] if c else 0, decision_and_guard_ns=guard if c else 0,
                     activation_ns=sum(r['meter'].values()) + m.get('service_start', 0) + m.get('service_stop', 0),
                     wall_ns=r['elapsed_ns'], service=m.get('service', 0), jobs=m.get('jobs', 0),
                     service_cpu=m.get('helper_cpu', 0), lockcoop=int(r['meta']['mode'] != 'K0'),
                     unused_service=int(chosen == 'L' and not m.get('jobs', 0)),
                     writes=a.get('write', 0), placements=a.get('nest_dsq', 0), peer=a.get('peer_grants', 0))
        tables.take('decisions', k, **meta, **event, **{'effect.'+s: x for s, x in v['effects'].items()})
        # Only actual actions are comparable when the default has no attached probes.
        projected = dict(r, actions={s: a.get(s, 0) for s in ACTIONS})
        tables.take('boots', k, **meta, **dict(recount.vars_for(projected)))
        for ep, cell in r['cells'].items():
            ok(cell['precise'] == (cell['minimum'] // 100 > r['G']), (k, ep))
            tables.take('times', (*k, ep), **meta, G=r['G'], **cell)
        yield arm, projected, {**meta, **event}


def unit_for(metric):
    if metric.startswith('t.'):
        _, endpoint, stat = metric.split('.')
        return 'delta' if stat == 'n' or endpoint in ('window_ns', 'overlap') else 'lower_pct'
    if metric == 'm.same_pct':
        return 'pp'
    if metric == 'm.throughput' or metric.endswith('_rate'):
        return 'higher_pct'
    costs = ('m.jobs', 'm.helper_runs', 'm.service_start', 'm.service_stop', 'm.cpu',
             'm.switches', 'm.migrations', 'm.backlog', 'm.drained')
    if (metric.startswith('boot.') and metric != 'boot.G') or metric in costs or metric.endswith(
            ('_cpu', '_max_gap', '_peak_compute_gap', '_switches', '_migrations', '_skipped')):
        return 'lower_pct'
    return 'delta'


def summaries(tables, scene, groups):
    gates, series = {}, {}
    for arm in STRATEGIES:
        records = groups[scene, arm]
        for ep in records[0]['cells']:
            cells = [r['cells'][ep] for r in records]
            x, y = (q['p50'] for q in cells[:2])
            low = min(x, y)
            stable = low > 0 and 20 * abs(x-y) <= low
            bad = [f'{"screen" if p == "screen" else "block"}-{i}'
                   for (p, i), q in zip(SLOTS, cells) if not q['precise']]
            gates[arm, ep] = int(stable and not bad)
            tables.take('gates', (scene, arm, ep), screen1=x, screen2=y,
                        drift_pct=100*abs(y-x)/low if low > 0 else None, stable=int(stable),
                        failed_clock=len(bad), failed_ids='|'.join(bad), precise=int(not bad),
                        qualified=gates[arm, ep])
        values = [dict(recount.vars_for(r)) for r in records[2:]]
        series[arm] = {k: [v[k] for v in values] for k in values[0]}
        for k in series[arm]:
            gate = gates[arm, k.split('.')[1]] if k.startswith('t.') else None
            tables.take('arms', (scene, arm, k), n=12, qualified=gate)

    for pair in PAIRS:
        a, b = pair.split('/')
        for k in series[a].keys() & series[b].keys():
            key = scene, pair, k
            x, y = series[a][k], series[b][k]
            unit = unit_for(k)
            gate = min(gates[s, k.split('.')[1]] for s in (a, b)) if k.startswith('t.') else None
            missing = 0
            for i, (left, right) in enumerate(zip(x, y), 1):
                diff = change = right - left
                if unit.endswith('_pct'):
                    change = diff * (100 if unit == 'higher_pct' else -100) / left if left > 0 and right >= 0 else None
                    missing += change is None
                tables.take('differences', (*key, i), unit=unit, qualified=gate, benchmark=left,
                            treatment=right, change=change, raw_delta=diff)
            tables.take('pairs', key, unit=unit, qualified=gate, benchmark=median(x), treatment=median(y),
                        n=12-missing, undefined=None if unit == 'delta' else missing)


def run(root, report):
    plan = j(root / 'plan.json')
    cases = {(c['name'], c['phase'], c['block']): c for c in plan['batches']}
    ok(not (root / 'resumed').exists() and len(cases) == len(plan['batches']) == len(SCENES)*14,
       'expected a single continuous plan')
    tables = Tables(report)
    groups, events, serials = defaultdict(list), defaultdict(list), set()
    for scene in SCENES:
        orders = []
        for phase, block in SLOTS:
            key = scene, phase, block
            case = cases[key]
            ok(case['key'] == f'{scene}/{phase}/{block:02d}', key)
            orders.append(case['order'])
            for arm, record, event in cycle(root, key, case['order'], plan['host'], serials, tables):
                groups[scene, arm].append(record)
                if phase == 'blocks':
                    events[scene, arm].append(event)
        ok(orders[:2] == ['ABC', 'CBA'] and Counter(orders[2:]) ==
           Counter({''.join(p): 2 for p in permutations('ABC')}), (scene, 'balance'))
        for arm in STRATEGIES:
            # Reuse the cost-inclusive tally, with all twelve formal blocks.
            tables.take('tallies', (scene, arm), **totals(events[scene, arm], segmented=True))
        summaries(tables, scene, groups)
    recount.verify_summary(report, groups, {scene: PAIRS for scene in SCENES})
    tables.finish()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('control_root', type=Path, metavar='CONTROL_ROOT')
    parser.add_argument('report_dir', type=Path, metavar='REPORT_DIR')
    args = parser.parse_args()
    run(args.control_root, args.report_dir)
