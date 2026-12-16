"""Independent 57Q timing audit. Run with SCREEN RUN OUTPUT [--stats STATS].
Timing only. Actor semantics and structural validity belong to the separate replay.
No recorded absolute host paths are opened.
"""
import argparse
import csv
from hashlib import sha256
from itertools import combinations, product
import json
from math import ceil, isclose
from pathlib import Path
import re
from statistics import median
from struct import Struct

ROW = Struct('<57Q')
METRICS = ('p50', 'p95', 'p99', 'max')
PRIORITY = (1,2,3,6,9,10,12,14,17,18,20,25,27)


def need(ok, context):
    if not ok:
        raise ValueError(str(context))


def read(path):
    return json.loads(path.read_bytes())


def clocks(text):
    need('Switched to clocksource kvm-clock' in text, 'clocksource')
    groups = list(product(range(2), range(6)))
    deltas = {k: [] for k in groups}
    for phase, cpu, offset, values in re.findall(r'P63D (\d+) (\d+) (\d+) (\S+)$', text, re.M):
        target = deltas[int(phase), int(cpu)]
        chunk = list(map(int, values.split(',')))
        need(len(chunk) == 32 and len(target) == int(offset), 'clock chunk')
        target.extend(chunk)
    headers = re.findall(r'P63CLOCK phase=(\d+) cpu=(\d+) cs=5 seq=(\d+) set=(\d+) '
                         r'hres=1 min=(\d+) max=(\d+) bad=0 change=0$', text, re.M)
    need(len(headers) == text.count('P63CLOCK') == 12 and text.count('P63D ') == 192
         and len({h[2:4] for h in headers}) == 1, 'clock settings')
    for phase, cpu, _, _, lo, hi in headers:
        key = int(phase), int(cpu)
        groups.remove(key)
        vals = deltas[key]
        need(len(vals) == 512 and 0 < min(vals) == int(lo) and max(vals) == int(hi), key)
    return max(map(max, deltas.values()))


def capture(path, plan, arm, seen):
    meta = read(path/'identity.json')
    image = plan['images'][arm]
    need(meta['sha256'][image] == plan['sha256'][arm] and meta['command'][-3] == image
         and meta['command'][-1].endswith(' '+plan['params']), path)
    log = (path/'serial.log').read_text()
    floor = clocks(log)
    settings = dict(re.findall(r'p63\.(\w+)=(\S+)', plan['params']))
    spec = {k:int(settings[k], 0) for k in ('n','u','mask','warm','short','long','med')}
    begin = ('P63BEGIN n={n} u={u} warm={warm} mask={mask:x} short={short} '
             'long={long} med={med} pi=').format(**spec)
    need(log.count('P63BEGIN') == 1 and begin in log, path)
    result = read(path/'result.json')
    buf = (path/'rows.bin').read_bytes()
    digest = sha256(buf).hexdigest()
    need(result['ok'] and result['stride'] == ROW.size and digest == result['sha256']
         and digest not in seen and len(buf) == result['bytes'] == result['rows']*ROW.size, path)
    seen.add(digest)
    rows = ROW.iter_unpack(buf)
    done, cells, total = [], {}, 0
    for case in range(32):
        if not spec['mask'] & (1 << case):
            continue
        solo = case in (0,5,13,21)
        n = spec['u' if solo else 'n']
        for work in ([0] if solo else [spec['short'], spec['long']]):
            waits = []
            for seq in range(n+spec['warm']):
                row = next(rows)
                if row[:3] != (case, work, seq) or row[4] <= row[3]:
                    raise ValueError((path, total+seq, row[:5]))
                if seq >= spec['warm']:
                    waits.append(row[4]-row[3])
            waits.sort()
            total += n+spec['warm']
            done.append((case, work, total))
            cells[case, work] = dict(n=n, F=floor, minimum=waits[0],
                clock=waits[0] >= 100*(floor+1),
                **{k:waits[ceil(n*p/100)-1] for k,p in zip(METRICS,(50,95,99,100))})
    need(total == result['rows'] and done == [tuple(map(int,x)) for x in
          re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)', log)], path)
    return cells


def batch(root, plan, seen):
    names = [f'{j:02}-{arm}' for j,order in enumerate(plan['order'],1) for arm in order]
    outcomes = [json.loads(line) for line in (root/'outcomes.jsonl').read_text().splitlines()]
    need([(x['name'],x['rc']) for x in outcomes] == [(k,0) for k in names], root)
    return {name:capture(root/name, plan, name[-1], seen) for name in names}


def effect(a,b):
    d = [100*(x-y)/x for x,y in zip(a,b)]
    low, high = (
        median(sorted(d)[:len(d)//2]), median(sorted(d)[len(d)//2:]))
    return dict(base_median_ns=median(a), test_median_ns=median(b), blocks=len(d),
                median_pct=median(d), iqr_pct=high-low, worst_pct=min(d), best_pct=max(d),
                improved=sum(x>0 for x in d), ties=d.count(0), each_pct=' '.join(map(str,d)),
                ratio_of_medians_pct=100*(median(a)-median(b))/median(a))


def export(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def audit(screen, run, dest):
    s, r = [read(path/'plan.json') for path in (screen,run)]
    arms = ''.join(r['images'])
    need(len(arms) == 4 and all(s[k] == r[k] for k in ('sha256','protocol','launcher','params'))
         and s['order'] == [arms, arms[::-1]], 'screen mismatch')
    template = [[arms[(j+i)%4] for i in (0,1,3,2)] for j in range(4)]
    need(r['order'] == [''.join(x) for x in template]*3, 'order')
    ns = '_mono_ns' if 'prepared_mono_ns' in r else '_ns'
    need(s.get('host_boot') == r.get('host_boot') and
         json.loads((screen/'outcomes.jsonl').read_text().splitlines()[-1])['end'+ns]
         < r['prepared'+ns], 'screen chronology')
    if ns == '_mono_ns':
        need(re.fullmatch('[a-f0-9]{64}', r.get('host_boot','')), 'host boot hash')
        for root,plan in [(screen,s),(run,r)]:
            previous=plan['prepared_mono_ns']
            for line in (root/'outcomes.jsonl').read_text().splitlines():
                v=json.loads(line)
                boot=root/v['name']
                meta=read(boot/'identity.json')
                need(meta['host_boot']==plan['host_boot'] and previous < meta['start_mono_ns']
                     < read(boot/'result.json')['end_mono_ns'] <= v['end_mono_ns'],boot)
                previous=v['end_mono_ns']
    seen = set()
    pre = batch(screen,s,seen)
    raw = batch(run,r,seen)
    all_rows, effects, gates = [], [], []
    for phase, data in [('screen',pre), ('run',raw)]:
        for boot, rows in data.items():
            for (case, loops), values in rows.items():
                all_rows.append(dict(phase=phase, boot=boot, id=case, loops=loops, **values))
    def priority(cell):
        i, l = cell
        return (PRIORITY.index(i) if i in PRIORITY else 100+i, l)
    for cell in sorted(next(iter(raw.values())),key=priority):
        i, l = cell
        expected = 1024 if l else 10000
        stable, resolved, failures, values = {}, {}, {}, {}
        for arm in arms:
            a,b = [pre[f'{j:02}-{arm}'][cell] for j in (1,2)]
            lo,hi = sorted((a['p50'],b['p50']))
            stable[arm] = hi*100 <= lo*105
            resolved[arm] = a['clock'] and b['clock']
            items = [raw[f'{j:02}-{arm}'][cell] for j in range(1,13)]
            need(all(x['n']==expected for x in items+[a,b]), 'budget')
            failures[arm] = [j for j,v in enumerate(items,1) if not v['clock']]
            values[arm] = items
        for left,right in combinations(arms,2):
            key = dict(id=i, loops=l, base=left, test=right)
            for k in METRICS:
                stats = effect([v[k] for v in values[left]], [v[k] for v in values[right]])
                effects.append(dict(**key, metric=k, **stats))
            pair = left+right
            bad_gap = ''.join(x for x in pair if not stable[x])
            bad_floor = ''.join(x for x in pair if not resolved[x])
            bad_blocks = sorted(set(failures[left]+failures[right]))
            gates.append(dict(**key, bad_gap=bad_gap, bad_pre_clock=bad_floor,
                bad_run_clock=' '.join(map(str,bad_blocks)),
                timing_pass=not (bad_gap or bad_floor or bad_blocks)))
    dest.mkdir(parents=True,exist_ok=True)
    export(dest/'cells.csv', all_rows)
    export(dest/'effects.csv', effects)
    export(dest/'timing.csv', gates)
    print(len(all_rows), 'strata,',len(effects),'paired metrics,',
          sum(x['timing_pass'] for x in gates),'/', len(gates),'pass timing only')


def get(path):
    with path.open(newline='') as f:
        return list(csv.DictReader(f))


def compare_levels(dest, stats):
    def key(x):
        return x['base'],x['test'],int(x['id']),int(x['loops'])
    def equal(a,b):
        if a == b:
            return True
        l,r = a.split(),b.split()
        return len(l)==len(r) and all(isclose(float(x),float(y),rel_tol=1e-13,abs_tol=1e-12)
                                    for x,y in zip(l,r))
    effects = get(dest/'effects.csv')
    given = get(stats/'paired.csv')
    refs = {(key(x),x['metric']): x for x in given}
    need(len(refs)==len(given)==len(effects),'pair count')
    for row in effects:
        other = refs.pop((key(row),row['metric']))
        for name,v in row.items():
            need(equal(v,other[name]), (row,name,other[name]))
    print(len(effects),'paired rows match, including every block')
    cells = [x for x in get(dest/'cells.csv') if x['phase']=='run']
    boots = get(stats/'boots.csv')
    records = {(x['boot'],x['id'],x['loops']):x for x in boots}
    need(len(records)==len(boots)==len(cells), 'boot strata count')
    for row in cells:
        original = records.pop((row['boot'],row['id'],row['loops']))
        for k,field in [('F','floor_ns'),('minimum','min_ns'),('clock','resolved'),('n','count')]:
            need(row[k]==original[field], (row,k,original[field]))
        need(all(row[k]==original[k] for k in METRICS), row)
    print(len(cells), 'boot strata match including minima and F')
    levels = get(stats/'levels.csv')
    groups = {}
    for row in cells:
        groups.setdefault((row['boot'][-1],row['id'],row['loops']),[]).append(row)
    need(len(levels)==len(groups), 'levels count')
    for row in levels:
        items = groups.pop((row['arm'],row['id'],row['loops']))
        expected = dict(boots=len(items), samples=sum(int(x['n']) for x in items),
                        resolution_pass=sum(x['clock']=='True' for x in items),
                        max=max(int(x['max']) for x in items))
        for k in METRICS:
            expected['median_of_max' if k=='max' else k] = median(int(x[k]) for x in items)
        need(all(float(row[k]) == v for k,v in expected.items()), row)
    print(len(levels), 'levels match including global maxima')
    return cells


def compare(dest, stats):
    def key(x):
        return x['base'],x['test'],int(x['id']),int(x['loops'])
    cells = compare_levels(dest, stats)
    checked = get(stats/'checked.csv')
    lookup = {(x['boot'],x['id'],x['loops']):x for x in checked}
    need(len(lookup)==len(checked)==len(cells),'checked count')
    for row in cells:
        other = lookup.pop((row['boot'],row['id'],row['loops']))
        for k in ('n','F','clock',*METRICS):
            need(row[k]==other[k], (row,k,other[k]))
    print(len(cells),'boot cells match')
    q = read(stats/'qualification.json')
    refs = {key(x):x for x in q['comparisons']}
    timing = get(dest/'timing.csv')
    need(q['complete'] and len(refs)==len(timing)==len(q['comparisons']), 'qualification count')
    for row in timing:
        other = refs.pop(key(row))
        for arm, info in other['screen'].items():
            need(info['stable']==(arm not in row['bad_gap']) and
                 info['resolved']==(arm not in row['bad_pre_clock']), row)
        failed = [p['block'] for p in other['pairs'] if
                  any(not x['clock'] for x in p['boots'].values())]
        need(failed==list(map(int,row['bad_run_clock'].split())),row)
        structural = all(x['valid'] for x in other['screen'].values()) and all(
            x['valid'] for p in other['pairs'] for x in p['boots'].values())
        need((structural and row['timing_pass']=='True')==other['formal_ready'], row)
    print(len(timing),'timing gates match. Structural validity taken from qualification.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('screen','run','dest'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--stats',type=Path)
    parser.add_argument('--compare-only', action='store_true')
    args = parser.parse_args()
    if args.compare_only and not args.stats:
        parser.error('--compare-only requires --stats')
    if not args.compare_only:
        audit(args.screen,args.run,args.dest)
    if args.stats:
        compare(args.dest,args.stats)
