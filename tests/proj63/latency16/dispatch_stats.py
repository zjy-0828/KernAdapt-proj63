"""Read DIAG boots only. python3 -B dispatch_stats.py BOOT ... [--detail]

Default CSV is per boot, workload and window. --detail emits every retained row.
The last 1% includes the nearest-rank P99 sample, ties broken by sequence.
A miss means no dispatch and disjoint work windows in id20. An off-target
dispatch is a job in id17/26/27. Neither proxy proves a causal counterfactual.
Jobs reconciliation includes warmups and both workloads. A dispatch has
reason 1 independent of additional high bits. Times are guest nanoseconds.
"""
import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path
import re
from struct import Struct
import sys

from dispatch_probe import REASONS

ROW = Struct('<57Q')
IDS = (17, 20, 26, 27)


def read(path):
    log = (path / 'serial.log').read_text()
    n, warm = map(int, re.search(r'P63BEGIN n=(\d+) .*?warm=(\d+)', log).groups())
    jobs = {int(i): int(v) for i, v in re.findall(r'P63JOBS id=(\d+) .*?jobs=(\d+)', log)}
    total, stride = map(int, re.search(r'P63DUMP .*?rows=(\d+) stride=(\d+)', log).groups())
    raw = path / 'rows.bin'
    if stride != ROW.size or raw.stat().st_size != total * stride:
        raise ValueError(f'{path}: dump mismatch')
    groups, dispatched = defaultdict(list), Counter()
    with raw.open('rb') as f:
        while data := f.read(256 * stride):
            for r in ROW.iter_unpack(data):
                i, loops, seq, h, got = r[:5]
                if i not in IDS:
                    continue
                code = r[28]
                why = code & 255
                if why not in REASONS or why == 255 or code >> 29:
                    raise ValueError(f'{path} id={i} seq={seq}: bad code {code:#x}')
                dispatched[i] += why == 1
                rows = groups[i, loops]
                if seq != len(rows):
                    raise ValueError(f'{path} id={i} seq={seq}: reordered or missing row')
                a, b, c, d = r[9], r[10], r[17], r[18]
                if not (h <= a <= b <= got and h <= c <= d <= got):
                    raise ValueError(f'{path} id={i} seq={seq}: endpoints')
                overlap = max(0, min(b, d) - max(a, c))
                if i == 20:
                    label = (('sent_parallel' if overlap else 'sent_serial') if why == 1 else
                             ('unsent_overlap' if overlap else 'miss'))
                else:
                    label = 'off_target' if why == 1 else 'unsent'
                z = (code >> (8 if why == 2 else 16)) & 255
                sample = 'na'
                if why in (2, 13) and z & 1:
                    if not z & 2:
                        sample = 'curr_changed' if z & 4 else 'already_off'
                    elif not z & 64 or not z & 128:
                        sample = 'switch_during_sample'
                    else:
                        sample = 'resched' if z & 8 else 'still_current'
                rows.append(dict(seq=seq, wait=got-h, why=REASONS[why], code=hex(code),
                                 label=label, sample=sample, veto_a=code >> 27 & 1,
                                 extra_y=code >> 28 & 1, m0_curr=code >> 24 & 1,
                                 m1_curr=code >> 25 & 1, start0=a-h, start1=c-h,
                                 work0=b-a, work1=d-c, overlap=overlap,
                                 handoff=got-max(b, d), nv=r[54]))
    if not groups:
        raise ValueError(f'{path}: no target rows, verify DIAG')
    for i in dispatched:
        if jobs.get(i) != dispatched[i]:
            raise ValueError(f'{path}: id={i} jobs={jobs.get(i)} observed={dispatched[i]}')
    for (i, loops), rows in sorted(groups.items()):
        if len(rows) != n + warm:
            raise ValueError(f'{path}: incorrect sample count')
        yield dict(boot=str(path), id=i, loops=loops), sorted(
            rows[warm:], key=lambda r: (r['wait'], r['seq']))


def report(path, detail):
    for key, rows in read(path):
        rank = (99 * len(rows) + 99) // 100
        if detail:
            for j, r in enumerate(rows, 1):
                yield dict(key, rank=j, tail=int(j >= rank), **r)
            continue
        for name, group in (('all', rows), ('tail', rows[rank-1:])):
            labels = Counter(r['label'] for r in group)
            reasons = Counter(r['why'] for r in group)
            evidence = Counter(r['why'] + '/' + r['sample'] for r in group
                               if r['label'] == 'miss')
            yield dict(key, window=name, count=len(group), p99_ns=rows[rank-1]['wait'],
                       sent=reasons['dispatched'], miss=labels['miss'],
                       sent_serial=labels['sent_serial'], off_target=labels['off_target'],
                       veto_a=sum(r['veto_a'] for r in group),
                       extra_y=sum(r['extra_y'] for r in group),
                       reasons=dict(reasons), miss_samples=dict(evidence))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('boots', nargs='+', type=Path)
    p.add_argument('--detail', action='store_true')
    args = p.parse_args()
    w = None
    for boot in args.boots:
        for result in report(boot, args.detail):
            if w is None:
                w = csv.DictWriter(sys.stdout, fieldnames=list(result))
                w.writeheader()
            w.writerow(result)
