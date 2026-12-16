"""Offline analysis of p63bench records. All timestamps are guest monotonic ns."""
from collections import defaultdict
from csv import DictWriter, writer
from hashlib import sha256
import gzip
from itertools import groupby
from pathlib import Path
from statistics import median
from struct import Struct
import argparse
import json
import re

COLUMNS = ('id loops seq attempt got hpid hcpu obj ' +
           ' '.join(f'l{i}_{f}' for i in range(2)
                    for f in 'held start end released cpu prio restored sum'.split()) +
           ' xtry xgot xdrop xcpu xprio mstart0 mstart1 mend0 mend1 msum0 msum1 '
           'mcpu0 mcpu1 hdone aftercpu xsum').split()
ROW = Struct('<' + 'Q' * len(COLUMNS))
assert ROW.size == 320
EXTRA = ('lpid0 lpid1 lobj0 lobj1 lnv0 lnv1 lniv0 lniv1 ldelay0 ldelay1 '
         'xpid xobj xrestore hrestore hnv hniv hdelay').split()
EXTENDED = Struct('<57Q')
NAMES = ('mutex/solo mutex/inversion mutex/multi mutex/chain mutex/owner '
         'rwsem/solo rwsem/ww rwsem/rw rwsem/wr rwsem/w2 rwsem/mixed rwsem/inversion rwsem/inv2 '
         'rwlock/solo rwlock/ww rwlock/rw rwlock/wr rwlock/w2 rwlock/mixed rwlock/inversion rwlock/inv2 '
         'rt_mutex/solo rt_mutex/inversion rt_mutex/owner '
         'rwsem/w2_m0 rwsem/w2_m1 rwlock/w2_m0 rwlock/w2_m1 '
         'rwsem/multi rwlock/multi rwsem/multi_m rwlock/multi_m').split()
METRICS = ('p50', 'p95', 'p99', 'max')


def rank(ordered, pct):
    return ordered[(len(ordered)*pct+99)//100-1]


def summary(values):
    values = sorted(values)
    return dict(p50=rank(values, 50), p95=rank(values, 95),
                p99=rank(values, 99), max=values[-1])


def pairs(samples, left, right, metric):
    parts = []
    for block in samples:
        a = block[left][metric]
        b = block[right][metric]
        if a == 0:
            raise ValueError('undefined change for zero denominator')
        parts.append(100.0*(a-b)/a)
    z = sorted(parts)
    n = len(parts)
    av = median(x[left][metric] for x in samples)
    bv = median(x[right][metric] for x in samples)
    return dict(base_median_ns=av, test_median_ns=bv,
                median_pct=median(parts), improved=sum(x > 0 for x in parts),
                ties=parts.count(0), blocks=n,
                iqr_pct=median(z[(n+1)//2:])-median(z[:n//2]) if n>1 else None,
                worst_pct=min(parts), best_pct=max(parts),
                ratio_of_medians_pct=100.0*(av-bv)/av,
                each_pct=' '.join(str(x) for x in parts))


def export(path, rows):
    with path.open('w', newline='') as stream:
        out = DictWriter(stream, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def capture(path, output=None):
    meta = json.loads((path/'result.json').read_text())
    raw = (path/'rows.bin').read_bytes()
    fmt = EXTENDED if meta['stride'] == EXTENDED.size else ROW
    if not (meta['ok'] and len(raw) == meta['rows'] * fmt.size and
            meta['stride'] == fmt.size and sha256(raw).hexdigest() == meta['sha256']):
        raise ValueError(f'{path} incomplete or corrupt')
    serial = (path/'serial.log').read_text()
    n, u, warm, mask, short, long, med, pi = re.findall(
        r'P63BEGIN n=(\d+) u=(\d+) warm=(\d+) mask=(\w+) short=(\d+) long=(\d+) med=(\d+) pi=([01]{5})', serial)[0]
    warm = int(warm)
    floor = max(map(int, re.findall(r'P63CLOCK .*?max=(\d+)', serial)))
    groups = {}
    for key, group in groupby(fmt.iter_unpack(raw), lambda x:x[:2]):
        case, loops = key
        records = list(group)
        length = int(n if loops else u)
        if key in groups or [r[2] for r in records] != list(range(warm+length)):
            raise ValueError(f'bad sequence {key} in {path}')
        data = records[warm:]
        if output is not None:
            output.writerows((path.name, int(r[2]<warm), *r, *(['']*(57-len(r))), r[4]-r[3]) for r in records)
        waits = [r[4]-r[3] for r in data]
        if min(waits) < 0:
            raise ValueError(f'clock reversal in {path}')
        # Work-end is sampled BEFORE unlock. This interval includes release
        # work, any competing owner, and scheduling. It is not subtracted.
        def p50(fn):
            return rank(sorted(map(fn, data)),50) if loops else None
        groups[key] = dict(name=NAMES[case], count=length, warm=warm, pi=pi,
                           floor_ns=floor, min_ns=min(waits),
                           resolved=min(waits)//100>floor, **summary(waits),
                           h_sleeps=sum(r[54]>0 for r in data) if fmt is EXTENDED else None,
                           h_run_delay_p50=p50(lambda r:r[56]) if fmt is EXTENDED else None,
                           l0_run_delay_p50=p50(lambda r:r[48]) if fmt is EXTENDED else None,
                           work0_p50=p50(lambda r:r[10]-r[9]),
                           ready0_p50=p50(lambda r:r[9]-r[3]),
                           tail_p50=p50(lambda r:r[4]-max(r[10],r[18])),
                           work1_p50=p50(lambda r:r[18]-r[17]) if data[0][16] else None,
                           boost0=sum(r[13]==19 for r in data), boost1=sum(r[21]==19 for r in data),
                           x_first=sum(0 < r[25] < r[4] for r in data),
                           overlapping_readers=sum(r[16]>0 and max(r[9],r[17])<min(r[10],r[18]) for r in data))
    return groups


def analyze(root, dest, contrasts, dump=True):
    plan = json.loads((root/'plan.json').read_text())
    order = plan['order']
    dest.mkdir(parents=True, exist_ok=True)
    boots, changes, levels = [], [], []
    table = defaultdict(lambda: defaultdict(dict))
    with gzip.open(dest/'timestamps.csv.gz', 'wt', newline='', compresslevel=2) if dump else open('/dev/null','w') as s:
        out = writer(s)
        out.writerow(['boot','warmup',*COLUMNS,*EXTRA,'wait_ns'])
        for number, sequence in enumerate(order, 1):
            for arm in sequence:
                name = f'{number:02}-{arm}'
                for (case, loops), values in capture(root/name, out if dump else None).items():
                    row = dict(boot=name,block=number,arm=arm,id=case,loops=loops,**values)
                    boots.append(row)
                    table[case,loops][number][arm] = row
    for (case, loops), blocks in table.items():
        samples = list(blocks.values())
        if len(samples) != len(order):
            raise ValueError(f'missing blocks: {case}/{loops}')
        arms = set(samples[0])
        if not all(set(x)==arms for x in samples):
            raise ValueError(f'missing arms: {case}/{loops}')
        for arm in sorted(arms):
            cells = [x[arm] for x in samples]
            levels.append(dict(id=case,name=NAMES[case],loops=loops,arm=arm,
                boots=len(cells),samples=sum(x['count'] for x in cells),
                resolution_pass=sum(x['resolved'] for x in cells),
                **{k:median(x[k] for x in cells) for k in METRICS[:-1]},
                max=max(x['max'] for x in cells),median_of_max=median(x['max'] for x in cells)))
        for left,right in contrasts:
            if {left,right} <= arms:
                for metric in METRICS:
                    changes.append(dict(id=case,name=NAMES[case],loops=loops,
                        base=left,test=right,metric=metric,**pairs(samples,left,right,metric)))
    export(dest/'boots.csv',boots)
    export(dest/'levels.csv',levels)
    if changes:
        export(dest/'paired.csv',changes)
    return boots,levels,changes


if __name__ == '__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path)
    ap.add_argument('dest',type=Path)
    ap.add_argument('--pairs',nargs='+',default=['GI','GA','AI','NC','PC','NP','NO','BP','BC','OC'])
    ap.add_argument('--no-dump',action='store_true')
    args=ap.parse_args()
    rows,levels,changes=analyze(args.root,args.dest,args.pairs,not args.no_dump)
    print(f'{len(rows)} boot strata, {len(levels)} levels, {len(changes)} paired metrics')
