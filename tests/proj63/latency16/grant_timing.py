"""Event ordering for mixed cases. Run after full replay, using all measured rows."""
from argparse import ArgumentParser
from collections import Counter
from csv import DictWriter
import json
from pathlib import Path
import re

from phases import Row
from stats import EXTENDED


def counts(root):
    plan = json.loads((root / 'plan.json').read_text())
    cfg = {k: int(v, 0) for k, v in re.findall(r'p63\.(\w+)=(\S+)', plan['params'])}
    for block, order in enumerate(plan['order'], 1):
        for arm in order:
            path = root / f'{block:02}-{arm}'
            seen = set()
            log = (path / 'serial.log').read_text()
            with (path / 'rows.bin').open('rb') as src:
                for case, weight, end in re.findall(r'P63DONE id=(10|18) loops=(\d+) rows=(\d+)', log):
                    i, loops = int(case), int(weight)
                    if (i, loops) in seen:
                        raise ValueError(path)
                    seen.add((i, loops))
                    src.seek((int(end) - cfg['n']) * EXTENDED.size)
                    c = Counter()
                    for j in range(cfg['n']):
                        r = Row(*EXTENDED.unpack(src.read(EXTENDED.size)))
                        if r[:3] != (i, loops, cfg['warm'] + j) or r.xtry >= r.attempt:
                            raise ValueError((path, i, loops, j))
                        gap = r.got - r.l0_end
                        c.update(h_first=int(r.got < r.xgot),
                                 h_m_release_x=int(r.got < r.mend0 < r.l0_released < r.xgot),
                                 x_before_m=int(r.xgot < r.mend0),
                                 two_ms_to_2_2_ms=int(2000000 <= gap < 2200000),
                                 h_before_x_release=int(r.got < r.xdrop),
                                 x_first=int(r.xgot < r.got))
                    yield dict(boot=path.name, arm=arm, id=i, loops=loops, n=cfg['n'], **c)
            if seen != {(i, cfg[l]) for i in (10, 18) for l in ('short', 'long')}:
                raise ValueError(path)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('output', type=Path)
    opts = p.parse_args()
    data = list(counts(opts.root))
    with opts.output.open('w') as f:
        w = DictWriter(f, fieldnames=data[0], lineterminator='\n')
        w.writeheader()
        w.writerows(data)
    for i, l, a in sorted({(r['id'], r['loops'], r['arm']) for r in data}):
        group = [r for r in data if (r['id'], r['loops'], r['arm']) == (i, l, a)]
        print(i, l, a, {k: sum(x[k] for x in group) for k in list(data[0])[4:]})
