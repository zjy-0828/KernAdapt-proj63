# SPDX-License-Identifier: MIT
"""Descriptive paired effects on the replayed matrix, never a selection gate.

AI-assisted. These are companion endpoints, not a new performance score.
Use only the same two arms in the same twelve blocks. A positive effect
means a shorter duration, fewer switches, a higher rate or more locality.
"""
import csv
from math import isclose, isfinite
from statistics import median

WAIT = 't.wait.p50'
BACKGROUND = 't.M_finish.p50'
RATE = 'm.ordinary_rate'
GAP = 'm.M1_max_gap'
SWITCHES = 'm.switches'
LOCAL = 'm.same_pct'

# Include the cost of mere observation, the action in isolation and the
# comparison with default PI. Stream and reader studies have different costs.
VIEWS = (
    ('chain', 'K0/K1', WAIT, BACKGROUND),
    ('chain', 'K1/K2', WAIT, BACKGROUND),
    ('chain', 'K0/K2', WAIT, BACKGROUND),
    ('chain', 'K2/K4', WAIT, BACKGROUND),
    ('chain', 'K0/K4', WAIT, BACKGROUND),
    ('quiet', 'K1/K3', LOCAL, SWITCHES),
    ('periodic', 'K0/K4', RATE, 'm.M_rate'),
    ('hot', 'K0/K4', RATE, SWITCHES),
    ('r8-ext', 'O/C', WAIT, GAP),
    ('r9-ext', 'O/C', WAIT, GAP),
    ('r8-fifo', 'F/L', WAIT, GAP),
    ('r9-fifo', 'F/L', WAIT, GAP),
)


def paired_effect(row):
    """Return None for a failed clock gate, never turn it into a zero."""
    metric = row['metric']
    gate = row['qualified']
    if gate not in (('0', '1') if metric.startswith('t.') else ('',)):
        raise ValueError(f'{metric}: invalid eligibility')
    unit = 'pp' if metric == LOCAL else 'higher_pct' if metric.endswith('_rate') else 'lower_pct'
    a, b = float(row['benchmark']), float(row['treatment'])
    if (row['unit'] != unit or not all(map(isfinite, (a, b))) or min(a, b) < 0
            or (unit != 'pp' and not a) or (unit == 'pp' and max(a, b) > 100)):
        raise ValueError(f'{metric}: invalid unit or denominator')
    effect = b - a if unit == 'pp' else 100 * (b - a) / a
    if unit == 'lower_pct':
        effect = -effect
    if not isclose(effect, float(row['change']), rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError(f'{metric}: inconsistent change')
    return None if gate == '0' else effect


def summarize(rows, views=VIEWS):
    by_key = {(s, p, m): {} for s, p, first, second in views for m in (first, second)}
    for row in rows:
        key = row['scene'], row['pair'], row['metric']
        if key not in by_key:
            continue
        block = int(row['block'])
        if block in by_key[key]:
            raise ValueError(f'{key}: duplicate block {block}')
        by_key[key][block] = paired_effect(row)

    def series(key):
        values = by_key[key]
        if values.keys() != set(range(1, 13)):
            raise ValueError(f'{key}: expected 12 paired blocks')
        if None in values.values():
            if any(value is not None for value in values.values()):
                raise ValueError(f'{key}: inconsistent timing eligibility')
            return None
        return [values[i] for i in range(1, 13)]

    for scene, pair, first, second in views:
        x, y = (series((scene, pair, m)) for m in (first, second))
        # Ties do not count as primary wins. Do not classify a failed timing gate.
        counts = None
        if x is not None and y is not None:
            wins = sum(v > 0 for v in x)
            cost = sum(a > 0 and b < 0 for a, b in zip(x, y))
            counts = (wins, cost)
        yield (scene, pair, first, second), (median(x) if x else None, median(y) if y else None, counts)


def show(path):
    def fmt(key, v):
        if v is None:
            return 'N/A'
        return f'{v:+.2f}' + ('pp' if key == LOCAL else '%')

    with path.open(encoding='utf-8', newline='') as f:
        table = list(summarize(csv.DictReader(f)))
    print('\nPaired effects vs first arm | + = improvement | 12 blocks | N/A = timing gate failed')
    print('Workload Pair    Primary                 Companion                Wins  Wins with cost')
    for (scene, pair, a, b), (x, y, counts) in table:
        wins, cost = counts if counts is not None else ('-', '-')
        print(f'{scene:8} {pair:7} {a:15} {fmt(a, x):>8}  {b:15} {fmt(b, y):>8}  {wins:>3}   {cost:>3}')
    print('Wins with cost = primary improved and companion worsened in the same block.'
          '\nDescriptive counts only. No pooling, significance claim or policy decision.')
