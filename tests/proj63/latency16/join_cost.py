"""Diagnose the last reader and switch counts in already replayed cold boots.

The primary paired statistics always retain both exit orders and all switches.
Only an association can be inferred here. H.nv also covers its release.
"""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
import re

from phases import Row
from stats import EXTENDED, rank


def capture(root):
    plan = json.loads((root / 'plan.json').read_text())
    cfg = {k: int(v, 0) for k, v in re.findall(r'p63\.(\w+)=(\S+)', plan['params'])}
    arms = list(plan['images'])
    cases = {i for i in (9, 12, 17, 20, 24, 25, 26, 27) if cfg['mask'] & (1 << i)}
    pooled = defaultdict(list)
    for block, order in enumerate(plan['order'], 1):
        if sorted(arms) != sorted(order):
            raise ValueError('unbalanced block')
        for arm in order:
            path = root / f'{block:02}-{arm}'
            log = (path / 'serial.log').read_text()
            offset = 0
            done = set()
            with (path / 'rows.bin').open('rb') as f:
                for match in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)', log):
                    i, loops, end = map(int, match)
                    if i in cases:
                        if end - offset != cfg['warm'] + cfg['n'] or (i, loops) in done:
                            raise ValueError((path, i, loops))
                        done.add((i, loops))
                        f.seek((offset + cfg['warm']) * EXTENDED.size)
                        for seq in range(cfg['warm'], cfg['warm'] + cfg['n']):
                            r = Row(*EXTENDED.unpack(f.read(EXTENDED.size)))
                            if r[:3] != (i, loops, seq) or not r.attempt < max(r.l0_end, r.l1_end) < r.got:
                                raise ValueError((path, i, loops, seq))
                            last = int(r.l1_end > r.l0_end)
                            pooled[arm, i, loops, last, int(r.hnv > 0)].append((
                                r.got - max(r.l1_end, r.l0_end), abs(r.l0_end - r.l1_end),
                                r.got - r.attempt, r.l1_prio, r.hnv))
                    offset = end
            if done != {(i, cfg[w]) for i in cases for w in ('short', 'long')}:
                raise ValueError('missing stages ' + str(path))
    for (a, i, loops, last, switched), g in sorted(pooled.items()):
        tail, gap, wait, prio, nv = zip(*g)
        row = dict(arm=a, id=i, loops=loops, last=last, h_switched=switched, n=len(g),
                   reader1_prio19=prio.count(19), h_nv_ge2=sum(t >= 2 for t in nv))
        for name, values in [('tail', tail), ('end_gap', gap), ('h_wait', wait)]:
            levels = sorted(values)
            for q in (50, 95, 99, 100):
                row[f'{name}_ns_p{q}'] = rank(levels, q)
        yield row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    rows = list(capture(args.root))
    with args.output.open('w') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(sum(r['n'] for r in rows), 'requests split by last work end and H voluntary switches')
