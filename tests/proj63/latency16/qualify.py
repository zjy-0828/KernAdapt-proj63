"""Offline qualification. Print JSON, never select a subset to estimate effects.

Usage: python3 -B qualify.py ROOT STATS SCREEN_STATS/gaps.csv [--screen-root DIR]
A complete pilot can pass local gates. formal_ready also needs exactly 12 blocks
and the protocol sample budget. Incomplete or mismatched evidence exits 2.
"""
import argparse
import csv
import hashlib
import json
import re
import math
from pathlib import Path
from statistics import median
import sys

sys.dont_write_bytecode = True
from general_check import replay
from series import order
from stats import NAMES

METRICS = ('p50', 'p95', 'p99', 'max')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def index(path, fields):
    out = {}
    with path.open(newline='') as f:
        rows = csv.DictReader(f)
        require(rows.fieldnames and len(set(rows.fieldnames)) == len(rows.fieldnames), str(path))
        for row in rows:
            key = tuple(int(row[k]) if k in ('block', 'id', 'loops') else row[k] for k in fields)
            require(key not in out and None not in row and None not in row.values(),
                    f'{path} duplicate/malformed {key}')
            out[key] = row
    require(out, f'empty {path}')
    return out


def matches(row, **expected):
    for k, v in expected.items():
        ok = (math.isclose(float(row[k]), v, abs_tol=1e-10, rel_tol=1e-12)
              if isinstance(v, float) else row[k] == ('' if v is None else str(v)))
        require(ok, f'{k} mismatch for {row}')


def screen_dir(gaps):
    first = Path(read(gaps.parent/'audit.json')['boots'][0]['path']).parent
    if (first/'plan.json').is_file():
        return first
    alt = gaps.parent.parent/first.name
    require((alt/'plan.json').is_file(), 'locate precheck with --screen-root')
    return alt


def load_batch(root, stats, screen):
    plan = read(root/'plan.json')
    audit = read(stats/'audit.json')
    require(audit['plan'] == plan and not audit['failures'], f'{root}: plan or failures')
    arms = ''.join(plan['images'])
    blocks = len(plan['order'])
    require(blocks > 0 and (not screen or blocks == 2) and
            plan['order'] == order(arms, blocks) and set(plan['sha256']) == set(arms),
            f'{root}: plan order')
    names = [f'{j:02}-{a}' for j, seq in enumerate(plan['order'], 1) for a in seq]
    outcomes = [json.loads(x) for x in (root/'outcomes.jsonl').read_text().splitlines()]
    require([r['name'] for r in outcomes] == names and all(r['rc'] == 0 for r in outcomes)
            and len(audit['boots']) == len(names)
            and {p.name for p in root.iterdir() if p.is_dir() and '-' in p.name
                 and p.name.split('-')[0].isdigit()} == set(names), f'{root}: incomplete boots')
    checked = index(stats/'checked.csv', ('block', 'arm', 'id', 'loops'))
    results, signatures, dumps = {}, {}, set()
    suffix = '_mono_ns' if 'prepared_mono_ns' in plan else '_ns'
    if suffix == '_mono_ns':
        require(re.fullmatch('[a-f0-9]{64}', plan.get('host_boot','')), 'host boot hash')
    prev = plan['prepared'+suffix]
    env = cases = None
    for name, outcome, stored in zip(names, outcomes, audit['boots']):
        p = root/name
        meta = read(p/'identity.json')
        block, arm = name.split('-')
        cmd = meta['command']
        image = plan['images'][arm]
        require(cmd[-4:] == ['-kernel', image, '-append',
                'console=ttyS0,115200 loglevel=7 panic=-1 '+plan['params']]
                and meta['sha256'][image] == plan['sha256'][arm]
                and meta['timeout'] == plan['timeout']
                and [h for f, h in meta['sha256'].items() if Path(f).name == 'boot.py'] == [plan['launcher']]
                and meta.get('host_boot') == plan.get('host_boot')
                and prev < meta['start'+suffix] < read(p/'result.json')['end'+suffix] <= outcome['end'+suffix],
                f'{p}: command, identity or chronology')
        prev = outcome['end'+suffix]
        report = replay(p)
        require(Path(stored['path']).name == name and report['sha256'] == stored['sha256'],
                f'{p}: archived boot mismatch')
        raw_hash = report['sha256']['rows.bin']
        require(raw_hash not in dumps, f'{p}: duplicated rows')
        dumps.add(raw_hash)
        cfg = report['config']
        workload = {k: cfg[k] for k in ('short', 'long', 'med', 'warm', 'hcpu')}
        extra = [w for w in plan['params'].split() if not w.startswith('p63.')]
        signature = (workload, extra, report['stride'], meta['host'], cmd[:-4], meta['env'],
                     {k: h for k, h in meta['sha256'].items() if k != image})
        if env is None:
            env = signature
        require(env == signature, f'{p}: different topology, roles, work or runtime')
        require(signatures.setdefault(arm, cfg) == cfg, f'{p}: configuration drift')
        available = {(s['id'], s['loops']) for s in report['stages']}
        if cases is None:
            cases = available
        require(cases == available and len(cases) == len(report['stages']), f'{p}: cases')
        for s in report['stages']:
            i, l = s['id'], s['loops']
            key = (int(block), arm, i, l)
            w = s['wait_ns']
            errors = sorted(s['flags']) + report['flags']
            floor = report['F_ns']
            clock = floor is not None and w['min']//100 > floor
            matches(checked[key], boot=name, name=NAMES[i], n=w['n'], F=floor, clock=clock,
                    valid=not errors, errors=' '.join(errors), **{k:w[k] for k in METRICS})
            results[key] = dict(w=w, F=floor, valid=not errors, errors=errors, clock=clock)
    require(checked.keys() == results.keys(), f'{root}: extra or missing checked rows')
    return dict(plan=plan, arms=arms, blocks=blocks, results=results, cases=cases, env=env,
                signatures=signatures, end=prev, dumps=dumps, plan_sha256=sha(root/'plan.json'),
                checked_sha256=sha(stats/'checked.csv'))


def precheck(batch, gaps):
    rows = index(gaps, ('arm', 'id', 'loops'))
    out = {}
    for arm in batch['arms']:
        for i, loops in sorted(batch['cases']):
            key = arm, i, loops
            cells = [batch['results'][j, arm, i, loops] for j in (1, 2)]
            a, b = (x['w']['p50'] for x in cells)
            lo, hi = sorted([a, b])
            gap = 100*(hi-lo)/lo if lo else None
            stable = lo > 0 and 20*(hi-lo) <= lo
            valid = all(x['valid'] for x in cells)
            resolved = all(x['clock'] for x in cells)
            matches(rows[key], name=NAMES[i], p50_1=a, p50_2=b, gap_pct=gap,
                    stable=stable, valid=valid, resolved=resolved)
            out[key] = dict(gap_pct=gap, stable=stable, valid=valid, resolved=resolved,
                            ok=stable and valid and resolved, boots=cells)
    require(rows.keys() == out.keys(), 'unexpected precheck gaps')
    return out


def aggregate(row, cells, metric):
    a, b = [[pair[j]['w'][metric] for pair in cells] for j in (0, 1)]
    pct = [100*(x-y)/x for x,y in zip(a, b)]
    given = list(map(float, row['each_pct'].split()))
    require(len(given) == len(pct) and all(math.isclose(x,y,abs_tol=1e-10,rel_tol=1e-12)
            for x,y in zip(given, pct)), f'pair mismatch {row}')
    h = len(pct)//2
    v = sorted(pct)
    full = dict(base_median_ns=median(a), test_median_ns=median(b), blocks=len(a),
                median_pct=median(v), improved=sum(t>0 for t in v), ties=v.count(0),
                iqr_pct=median(v[-h:])-median(v[:h]) if h else None,
                worst_pct=min(v), best_pct=max(v),
                ratio_of_medians_pct=100*(median(a)-median(b))/median(a))
    # CSV may represent integral medians as either floats or ints.
    matches(row, **{k:float(v) if v is not None else None for k,v in full.items()})
    return dict(**full, each_pct=pct)


def compare(batch, screened, paired):
    table = index(paired, ('base','test','id','loops','metric'))
    contrasts = sorted({key[:2] for key in table})
    require(all(a != b and {a,b} <= set(batch['arms']) for a,b in contrasts), 'contrast labels')
    expected = {(a,b,i,l,m) for a,b in contrasts for i,l in batch['cases'] for m in METRICS}
    require(set(table) == expected, 'missing or extra paired metrics')
    report = []
    for a,b in contrasts:
        for i,l in sorted(batch['cases']):
            screens = {arm:screened[arm,i,l] for arm in (a,b)}
            pairs, cells = [], []
            for j in range(1, batch['blocks']+1):
                boot = {arm:batch['results'][j,arm,i,l] for arm in (a,b)}
                reasons = []
                for arm in (a,b):
                    for k in ('valid','resolved','stable'):
                        if not screens[arm][k]:
                            reasons.append(f'screen.{arm}.{k}')
                    for k in ('valid','clock'):
                        if not boot[arm][k]:
                            reasons.append(f'run.{arm}.{k}')
                pairs.append(dict(block=j, boots=boot, passed=not reasons, failed=reasons))
                cells.append((boot[a],boot[b]))
            count = sum(p['passed'] for p in pairs)
            metrics = {}
            for m in METRICS:
                row = table[a,b,i,l,m]
                matches(row, name=NAMES[i])
                metrics[m] = dict(qualified_pairs=count, all_pairs_pass=count == len(cells),
                                  all_planned=aggregate(row, cells, m))
            budget = all(x['w']['n'] == (1024 if l else 10000) for pair in cells for x in pair)
            report.append(dict(base=a, test=b, id=i, name=NAMES[i], loops=l,
                screen=screens, pairs=pairs, metrics=metrics, all_pairs_pass=count == len(cells),
                formal_ready=budget and count == len(cells) == 12, protocol_budget=budget))
    return report


def qualify(root, stats, gaps, pre_root, expected=None):
    screened = load_batch(pre_root, gaps.parent, True)
    pre = precheck(screened, gaps)
    run = load_batch(root, stats, False)
    prepared = 'prepared_mono_ns' if 'prepared_mono_ns' in run['plan'] else 'prepared_ns'
    require(screened['plan'].get('host_boot') == run['plan'].get('host_boot')
            and screened['end'] < run['plan'][prepared] and not screened['dumps'] & run['dumps'],
            'screen must precede plan and contain independent cold boots')
    require(run['env'] == screened['env'] and run['cases'] <= screened['cases']
            and run['plan']['protocol'] == screened['plan']['protocol'],
            'screen workload, runtime, roles or protocol mismatch')
    for a in run['arms']:
        require(a in screened['arms'] and run['plan']['sha256'][a] == screened['plan']['sha256'][a]
                and run['signatures'][a]['pi'] == screened['signatures'][a]['pi'],
                f'screen does not match arm {a}')
    rows = compare(run, pre, stats/'paired.csv')
    if expected:
        require({row['base']+row['test'] for row in rows} == set(expected), 'planned contrasts')
        require(run['plan']['params'] == screened['plan']['params'] and
                run['signatures'] == screened['signatures'], 'screen protocol drift')
    def provenance(batch):
        return {k:batch[k] for k in ('plan_sha256','checked_sha256','blocks','signatures','plan')}
    return dict(scope='All planned effects including failed gates. No subset estimates.',
                run=provenance(run), screen=provenance(screened), paired_sha256=sha(stats/'paired.csv'),
                gaps_sha256=sha(gaps), complete=True, all_pairs_pass=all(r['all_pairs_pass'] for r in rows),
                formal_ready=all(r['formal_ready'] for r in rows), comparisons=rows)


def retained(root):
    """Include attempted and unattempted boots even when a batch is inadmissible."""
    try:
        plan = read(root/'plan.json')
        wanted = [f'{j:02}-{arm}' for j, block in enumerate(plan['order'], 1) for arm in block]
        outcomes = [json.loads(line) for line in (root/'outcomes.jsonl').read_text().splitlines()]
        seen = {row['name'] for row in outcomes}
        return dict(root=str(root), outcomes=outcomes,
                    not_recorded=[name for name in wanted if name not in seen])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return dict(root=str(root), error=str(exc))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('root','stats','gaps'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--screen-root', type=Path)
    parser.add_argument('--pairs', nargs='+')
    args = parser.parse_args()
    pre = args.screen_root
    try:
        pre = pre or screen_dir(args.gaps)
        output = qualify(args.root, args.stats, args.gaps, pre, args.pairs)
    except (OSError, ValueError, KeyError, IndexError, TypeError, ArithmeticError, StopIteration) as e:
        print(json.dumps(dict(complete=False, formal_ready=False, run=retained(args.root),
                              screen=retained(pre) if pre else None,
                              error=f'{type(e).__name__}: {e}'), ensure_ascii=False))
        sys.exit(2)
    print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
