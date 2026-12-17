"""Check all six reported cases from the committed timestamps and guest serial logs.

Python standard library only. Does not open the local build or results tree.
The full 57-field replay (including work checks) is review/six.py.
"""
import argparse
import csv
import gzip
from hashlib import sha256
from itertools import combinations, groupby
import json
from math import isclose
from pathlib import Path
import re
from statistics import median

ROOT = Path(__file__).resolve().parents[4]
LAB = ROOT / 'evidence/proj63/2026-12-16-latency'
SIX = LAB / 'acceptance/six'
DATA = LAB / 'acceptance/portable'
CASES = {1: 'mutex/inversion', 2: 'mutex/multi', 3: 'mutex/chain + M0',
         11: 'rwsem/writer + M0', 12: 'rwsem/2R + 2M', 18: 'rwlock/mixed'}
METRICS = ('p50', 'p95', 'p99', 'max')


def need(value, reason):
    if not value:
        raise ValueError(reason)


def rows(path):
    with path.open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def manifest(path):
    return {name: h for h, name in (s.split() for s in path.read_text().splitlines())}


def serials():
    hashes = {name: manifest(LAB / name / 'raw.sha256')
              for name in ('stress', 'extra', 'backend')}
    result = {}
    with gzip.open(DATA / 'serial.jsonl.gz', 'rt', encoding='utf-8') as f:
        for line in f:
            rec = json.loads(line)
            key = name, stage, boot = rec['study'], rec['stage'], rec['boot']
            original = rec['serial']
            run = name + ('12' if stage == 'run' else '-check')
            need(key not in result and sha256(original.encode('utf-8')).hexdigest()
                 == hashes[name][f'{run}/{boot}/serial.log'], key)
            log = original.replace('\r', '')
            intervals = re.findall(r'P63D (\d+) (\d+) (\d+) ([\d,]+)$', log, re.M)
            need(len(intervals) == 192 and 'Switched to clocksource kvm-clock' in log, key)
            headers = re.findall(r'P63CLOCK phase=(\d+) cpu=(\d+) cs=5 seq=(\d+) set=(\d+) '
                                 r'hres=1 min=(\d+) max=(\d+) bad=0 change=0$', log, re.M)
            need(len(headers) == 12 and len({v[2:4] for v in headers}) == 1, key)
            peak = 0
            for j, (phase, cpu, start, values) in enumerate(intervals):
                nums = list(map(int, values.split(',')))
                need((int(phase), int(cpu), int(start)) == (j//96, j//16 % 6, j % 16*32)
                     and len(nums) == 32 and min(nums) > 0, key)
                if j % 16 == 0:
                    chunk = []
                chunk.extend(nums)
                if j % 16 == 15:
                    h = headers[j//16]
                    need(h[:2] == (phase, cpu) and tuple(map(int, h[-2:])) ==
                         (min(chunk), max(chunk)), (key, j))
                    peak = max(peak, max(chunk))
            loc = re.findall(r'P63ACT role=(\d+) pid=\d+ cpu=(\d+) fifo=(\d+)', log)
            need([tuple(map(int, v)) for v in loc] == [
                (0, 1, 10), (1, 2, 10), (2, 4, 20), (3, 1, 40), (4, 2, 40), (5, 3, 80)
            ], (key, 'CPU or FIFO'))
            need(('using polling idle threads' in log) == (name == 'stress') and
                 ('P63JOBS ' in log) == boot.endswith('-L') and 'Linux version 6.18.0 ' in log,
                 (key, 'profile'))
            pids = {int(k): int(v) for k, v in re.findall(r'P63ACT role=(\d+) pid=(\d+)', log)}
            need(len(pids) == 6 and len(set(pids.values())) == 6, key)
            if boot.endswith('-L'):
                need(re.findall(r'P63JOBS id=18 cpu=2 fifo=50 stopped=1 jobs=(\d+)$',
                                log, re.M) == ['0'], key)
            result[key] = (peak, pids)
    need(len(result) == 126, 'boot count')
    return result


def replay(logs):
    book = {}
    path = DATA / 'requests.csv.gz'
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as f:
        def key(r):
            return r['study'], r['stage'], r['boot'], int(r['id']), int(r['loops'])
        grouped = groupby(csv.DictReader(f), key)
        for ref, (k, records) in zip(rows(SIX / 'six-boots.csv'), grouped, strict=True):
            study, stage, boot, i, loops = k
            need(k == key(ref) and i in CASES and boot.endswith('-'+ref['arm']), k)
            expected = ('backend', 1600000) if i == 18 else (
                ('extra', 1600000) if i == 3 else ('stress', 4800000))
            need((study, loops) == expected, k)
            peak, pids = logs[k[:3]]
            values = []
            x_first = 0
            example = None
            j = -1
            for j, r in enumerate(records):
                a, g, obj = int(r['attempt']), int(r['got']), int(r['obj'])
                need(int(r['seq']) == j and int(r['warmup']) == (j < 256)
                     and int(r['hpid']) == pids[5] and r['hcpu'] == r['aftercpu'] == '3'
                     and int(r['lpid0']) == pids[0] and obj != 0 and int(r['lobj0']) != 0
                     and (obj != int(r['lobj0'])) == (i == 3)
                     and 0 < a < int(r['l0_end']) < g and g-a == int(r['wait_ns']), (k, j))
                if i == 12:
                    need(int(r['lpid1']) == pids[1] and int(r['lobj1']) == obj
                         and a < int(r['l1_end']) < g, (k, j, 'second reader'))
                if i in (2, 3, 18):
                    need(int(r['xpid']) == pids[2] and r['xobj'] == r['lobj0']
                         and 0 < int(r['xtry']) < a and int(r['xgot']) > int(r['l0_end']), (k, j, 'X'))
                    need(int(r['xgot']) != g and (i != 3 or int(r['xgot']) < g), (k, j, 'X order'))
                    x_first += j >= 256 and int(r['xgot']) < g
                if j >= 256:
                    values.append(g-a)
                    if j == 256:
                        example = (a, g, obj, pids[5])
            need(j == 1279 and len(values) == 1024 and x_first == int(ref['x_first']), k)
            values.sort()
            cell = dict(zip(METRICS, (values[511], values[972], values[1013], values[-1])))
            cell.update(min_ns=values[0], floor_ns=peak, resolved=values[0]//100 > peak)
            need(all(str(v) == ref[t] for t, v in cell.items()), k)
            bkey = (i, stage, boot)
            need(bkey not in book, bkey)
            book[bkey] = dict(**cell, example=example, study=study, loops=loops)
    need(len(book) == 252, 'number of case/boot cells')
    return book


def compare(book):
    refs = {(int(r['id']), r['base']+r['test'], r['metric']): r
            for r in rows(SIX / 'six-paired.csv')}
    need(len(refs) == 72 == len(rows(SIX / 'six-paired.csv')), 'pair count')
    result = {}
    for i in CASES:
        arms = 'NPL' if i == 18 else 'NPF'
        runs = {a: [book[i, 'run', f'{b:02}-{a}'] for b in range(1, 13)] for a in arms}
        good = {}
        for a in arms:
            p, q = (book[i, 'screen', f'{b:02}-{a}'] for b in (1, 2))
            stable = 100*abs(p['p50']-q['p50']) <= 5*min(p['p50'], q['p50'])
            good[a] = stable and all(t['resolved'] for t in [p, q, *runs[a]])
        for a, b in combinations(arms, 2):
            for m in METRICS:
                x = [c[m] for c in runs[a]]
                y = [c[m] for c in runs[b]]
                changes = [100*(v-w)/v for v, w in zip(x, y, strict=True)]
                z = sorted(changes)
                gate = good[a] and good[b]
                k = (i, a+b, m)
                ref = refs.pop(k)
                stats = dict(median_pct=median(z), improved=sum(v > 0 for v in z),
                             ties=z.count(0), blocks=len(z), best_pct=z[-1],
                             base_median_ns=median(x), test_median_ns=median(y),
                             iqr_pct=median(z[6:])-median(z[:6]), worst_pct=z[0],
                             ratio_of_medians_pct=100*(median(x)-median(y))/median(x))
                need(str(gate) == ref['timing_pass'] and
                     all(isclose(float(ref[t]), v, abs_tol=1e-12, rel_tol=1e-14) for t, v in stats.items()) and
                     list(map(float, ref['each_pct'].split())) == changes, k)
                result[k] = dict(**stats, passed=gate, base=median(x), target=median(y))
    need(not refs, 'unverified pair')
    return result


def display(book, stats, case):
    print('KernAdapt  /  Linux 6.18  /  six cases from committed timestamps and KVM logs')
    print('126 boot logs, 252 case/boot cells, 322560 rows including warm-ups, 72 paired metrics verified.')
    if case:
        t = 'L' if case == 18 else 'F'
        row = book[case, 'run', '01-N']
        print(f"\n{CASES[case]}   |   {row['study']}   |   id={case}   |   loops={row['loops']}")
        print('First measured request of block 01 (seq=256, CPU3). Each boot has its own clock.')
        for a in 'NP'+t:
            cell = book[case, 'run', '01-'+a]
            start, got, obj, pid = cell['example']
            print(f'\n01-{a}  H.pid={pid}  lock={obj:#x}  got - attempt = {got} - {start} = {got-start} ns')
            print('      '+ '   '.join(f'{m.upper()} {cell[m]/1000:.3f} us' for m in METRICS))
        print('\nP99 uses rank 1014 of 1024 measured waits per boot. Paired reductions across all 12 blocks:')
        for a in 'NP':
            q = stats[case, a+t, 'p99']
            suffix = '' if q['passed'] else '*'
            print(f"{a} -> {t}  {q['median_pct']:+.2f}%{suffix}    improved {q['improved']}/12    "+
                  f"IQR {q['iqr_pct']:.2f} pp    worst {q['worst_pct']:+.2f}%    pass={q['passed']}")
    else:
        print('\nP99 (us)              native N   integration P    tested T       N->T       P->T     N->T wins')
        print('-'*95)
        for i, desc in CASES.items():
            t = 'L' if i == 18 else 'F'
            n, p = [stats[i, a+t, 'p99'] for a in 'NP']
            val = lambda z: f"{z['median_pct']:+.2f}%" + ('' if z['passed'] else '*')
            print(f"{desc:<21} {n['base']/1000:>9.2f} {p['base']/1000:>15.2f}   {t} {p['target']/1000:>9.2f} "+
                  f"{val(n):>10} {val(p):>10} {n['improved']:>8}/12")
    print('\nF = default. L = CPU2 FIFO50 service enabled (mixed-case jobs=0).')
    print('Positive = shorter wait. * A comparison failed a timing gate and is descriptive only.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', type=int, choices=CASES)
    arg = parser.parse_args()
    hashes = manifest(DATA / 'SHA256SUMS')
    need(set(hashes) == {'requests.csv.gz', 'serial.jsonl.gz'}, 'input list')
    for f, value in hashes.items():
        need(sha256((DATA/f).read_bytes()).hexdigest() == value, f)
    samples = replay(serials())
    display(samples, compare(samples), arg.case)
