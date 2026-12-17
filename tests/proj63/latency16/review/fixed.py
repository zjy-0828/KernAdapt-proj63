"""Recheck the fixed-load tables and adverse comparisons with Git files alone."""
import argparse
import csv
import gzip
from hashlib import sha256
from itertools import combinations, groupby
import json
from pathlib import Path
import re

from from_git import LAB, METRICS, check_pair, manifest, need, request_cell, rows, serials

# Include the original clock failures, both loads of their preregistered
# replication, and the two unassisted 3.2M regressions cited by the README.
PROFILES = {
    'stress': ('NFL', (1, 2, 6, 9, 12, 14, 17, 20), (4800000,)),
    'accept': ('NFL', (6, 9, 14, 17, 20), (1600000, 4800000)),
    'readerorder': ('NF', (9, 20), (3200000,)),
}
ROOT = LAB / 'acceptance'
FIXED = ROOT / 'fixed'
COUNTS = (112, 812, 1039360)


def plan(name, stage):
    return json.loads((LAB / name / (stage+'-plan.json')).read_bytes())


def boots():
    for name, (arms, ids, loads) in PROFILES.items():
        for stage, n in (('screen', 2), ('run', 12)):
            p = plan(name, stage)
            need(len(p['order']) == n and set(arms) <= set(p['images']), (name, stage))
            for b, order in enumerate(p['order'], 1):
                need(sorted(order) == sorted(p['images']), order)
                for a in order:
                    if a in arms:
                        yield name, stage, f'{b:02}-{a}'


def export(dest):
    # Only the exporter uses the 57-word local binary files.
    from export_portable import HEADER, REC, compressed, checked_input, write_request
    dest.mkdir(parents=True, exist_ok=False)
    inputs = {s: manifest(LAB/s/'raw.sha256') for s in PROFILES}
    data, logs = dest/'requests.csv.gz', dest/'serial.jsonl.gz'
    starts = cells = 0
    with compressed(data) as req, compressed(logs) as serial:
        req.write(HEADER+'\n')
        writer = csv.writer(req, lineterminator='\n')
        for name, stage, boot in boots():
            starts += 1
            path = Path(name+('12' if stage == 'run' else '-check')) / boot
            log = checked_input(path/'serial.log', inputs[name]).decode('utf-8')
            raw = checked_input(path/'rows.bin', inputs[name])
            serial.write(json.dumps(dict(study=name, stage=stage, boot=boot, serial=log),
                                    ensure_ascii=False, separators=(',', ':'))+'\n')
            _, ids, loads = PROFILES[name]
            end = 0
            seen = set()
            for match in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)', log):
                i, work, offset = map(int, match)
                need(end+1280 == offset, (path, match))
                end = offset
                if i in ids and work in loads:
                    need((i, work) not in seen, (path, match))
                    seen.add((i, work))
                    for seq in range(1280):
                        write_request(writer, raw, end, name, stage, boot, i, work, seq, path)
                    cells += 1
            need(len(raw) == end*REC.size and len(seen) == len(ids)*len(loads), path)
    need((starts, cells, cells*1280) == COUNTS, 'export counts')
    with (dest/'SHA256SUMS').open('x', encoding='ascii', newline='') as f:
        for p in (data, logs):
            f.write(f'{sha256(p.read_bytes()).hexdigest()}  {p.name}\n')
    print('Exported boots, groups, requests:', starts, cells, cells*1280)


def replay(data):
    hashes = manifest(data/'SHA256SUMS')
    need(set(hashes) == {'requests.csv.gz', 'serial.jsonl.gz'}, 'manifest')
    for file, digest in hashes.items():
        need(sha256((data/file).read_bytes()).hexdigest() == digest, file)
    logs = serials(data, PROFILES, COUNTS[0])
    need(list(logs) == list(boots()), 'guest log order')
    jobs = {}
    for study, case in [('stress', 12), ('accept', 20)]:
        jobs[study] = {r['boot']: int(r['jobs_both_stages']) for r in rows(LAB/study/'readers-boots.csv')
                       if r['arm'] == 'L' and int(r['id']) == case}
        need(len(jobs[study]) == 12, 'service accounting')
    with gzip.open(data/'serial.jsonl.gz', 'rt', encoding='utf-8') as f:
        for rec in map(json.loads, f):
            name, stage, boot = rec['study'], rec['stage'], rec['boot']
            log = rec['serial'].replace('\r', '')
            p = plan(name, stage)
            params = dict(re.findall(r'p63\.(\w+)=(\S+)', p['params']))
            pi = '00000' if boot.endswith('-N') else '11111'
            expected = 'P63BEGIN n=1024 u=10000 warm=256 mask={mask} short={short} long={long} med={med}'.format(
                **dict(params, mask=params['mask'].removeprefix('0x')))
            need(expected+' pi='+pi in log, (name, stage, boot, 'parameters'))
            if boot.endswith('-L') and stage == 'run':
                i = 12 if name == 'stress' else 20
                obs = re.findall(rf'P63JOBS id={i} cpu=2 fifo=50 stopped=1 jobs=(\d+)$', log, re.M)
                need(obs == [str(jobs[name][boot])], (name, boot, 'service'))
    book = {}
    ref = {(s, r['boot'], int(r['id']), int(r['loops'])): r
           for s in PROFILES for r in rows(LAB/s/'boots.csv')}
    def key(r):
        return r['study'], r['stage'], r['boot'], int(r['id']), int(r['loops'])
    with gzip.open(data/'requests.csv.gz', 'rt', newline='', encoding='utf-8') as f:
        for k, group in groupby(csv.DictReader(f), key):
            s, stage, boot, i, loops = k
            arms, ids, loads = PROFILES[s]
            need(k not in book and k[:3] in logs and i in ids and loops in loads, k)
            cell, _, first = request_cell(k, logs, group)
            if stage == 'run':
                known = ref[s, boot, i, loops]
                need(all(str(v) == known[t] for t, v in cell.items()) and
                     first == int(known['x_first']), k)
            book[k] = cell
    need(len(book) == COUNTS[1], 'case count')
    return book, jobs


def compare(book):
    fields = ('study', 'id', 'loops', 'base', 'test', 'metric')
    matrix = rows(ROOT/'effects.csv')
    refs = {tuple(r[f] for f in fields): r for r in matrix}
    need(len(refs) == len(matrix), 'duplicate statistics')
    out = {}
    for s, (arms, ids, loads) in PROFILES.items():
        gaps = {(r['arm'], int(r['id']), int(r['loops'])): r for r in rows(LAB/s/'gaps.csv')}
        for loops in loads:
            for i in ids:
                good, runs = {}, {}
                for a in arms:
                    x, y = (book[s, 'screen', f'{b:02}-{a}', i, loops] for b in (1, 2))
                    runs[a] = [book[s, 'run', f'{b:02}-{a}', i, loops] for b in range(1, 13)]
                    stable = 100*abs(x['p50']-y['p50']) <= 5*min(x['p50'], y['p50'])
                    resolved = x['resolved'] and y['resolved']
                    g = gaps[a, i, loops]
                    need((str(x['p50']), str(y['p50']), str(stable), str(resolved)) ==
                         (g['p50_1'], g['p50_2'], g['stable'], g['resolved']), (s, a, i, loops))
                    good[a] = stable and resolved and all(r['resolved'] for r in runs[a])
                for a, b in combinations(arms, 2):
                    for m in METRICS:
                        k = (s, str(i), str(loops), a, b, m)
                        out[s, i, loops, a+b, m] = check_pair(k, refs[k], runs, good, a, b, m)
    need(len(out) == 224, '56 comparisons across 4 metrics')
    return out


def display(stats, jobs):
    print('KernAdapt | Linux 6.18 | cold boots and timing checks from committed timestamps')
    print('Verified {:,} logs, {:,} case/boot groups and {:,} requests including warm-ups.'.format(*COUNTS))
    print('N Linux native    F default    L CPU 2 FIFO 50 service    * timing check failed')
    print('Pairs read left to right. Each reduction is the median of 12 within-block changes.')
    print('Case                    Batch          Loops   Pair   Base P99 us  Test P99 us  Reduction   Wins')
    names = {1:'mutex inversion', 2:'mutex multiple', 6:'rwsem writer', 9:'rwsem 2 readers',
             12:'rwsem 2 readers + 2M', 14:'rwlock writer', 17:'rwlock 2 readers', 20:'rwlock 2 readers + 2M'}
    for (s, i, loops, pair, m), v in stats.items():
        if m != 'p99' or (pair != 'NF' and i not in (12, 20)):
            continue
        mark = ' ' if v['passed'] else '*'
        rate = v['median_pct']
        precision = 4 if 0 < abs(rate) < 0.005 else 2
        print(f"{names[i]:23} {s:11} {loops:9,}   {pair:5} {v['base']/1000:11,.2f} {v['target']/1000:11,.2f}"
              f"   {rate:+8.{precision}f}%{mark} {v['improved']:3}/12")
    print('All 224 paired statistics match. Positive reductions mean shorter waits.')
    print('Service jobs across both loads including warm-ups in the 12 formal boots:')
    print('stress 12:', sum(jobs['stress'].values()), '   accept 20:', sum(jobs['accept'].values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', type=Path, help='extract from local raw results into a NEW directory')
    args = parser.parse_args()
    if args.export:
        export(args.export)
    else:
        cells, jobs = replay(FIXED)
        display(compare(cells), jobs)
