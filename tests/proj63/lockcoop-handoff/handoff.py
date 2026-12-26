#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent K4/K6 crossover. Never add these runs to the frozen K0-K5 study."""
import argparse
import csv
import fcntl
from pathlib import Path
from statistics import median

import actions
import guest
import raw
import stream
from independent import clocks
import receipt
from receipt import read, require


def plan(tcg=True):
    # Fixed before the paired run. Scale both loops by the same fraction.
    chain = dict(kind=3, n=96, warm=24, work=4080000, bg=975000, hot=8192,
                 trylock=1, grant=3500, trace=0)
    if not tcg:
        chain.update(work=27200000, bg=6500000)  # original KVM work
    quiet = dict(kind=1, n=64, warm=16, work=4200000, bg=0, hot=16384, trace=0)
    for block in range(1, 13):
        arms = ['K4', 'K6']
        if block in (3, 10):
            arms = ['K0', 'K4Q', 'K4', 'K6', 'K4A', 'K2', 'K4P']
        for arm in (arms if block % 2 else reversed(arms)):
            yield f'chain-{block:02d}-{arm}', arm, chain
    for arm in ('K4', 'K6', 'K4P', 'K4Q', 'K4A', 'K2'):
        yield 'quiet-01-' + arm, arm, quiet
    for case, args in [('busy', {}), ('mask', dict(mask=12)), ('stale', dict(pause=12, expiry=1)),
                       ('rt', dict(kind=2)), ('empty', dict(kind=6)), ('epoch', dict(fault=4))]:
        yield case + '-01-K6', 'K6', dict(dict(kind=3, n=5, work=1000000, bg=1100000,
                                              trylock=1, grant=3500, trace=1), **args)


def jobs(tcg=True):
    return {name: dict(mode=arm, test='mutex', flavor='measure',
                       params=[f'ka.{k}={v}' for k, v in sorted(cfg.items())])
            for name, arm, cfg in plan(tcg)}


def run(root, tcg):
    with (guest.LAB/'guest.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        root.mkdir(parents=True, exist_ok=False)
        guest.save(root/'jobs.json', dict(tcg=tcg, jobs=jobs(tcg)))
        for name, job in jobs(tcg).items():
            print('Boot', name, flush=True)
            try:
                guest.execute(root/name, **job, tcg=tcg)
            except (ValueError, RuntimeError, TimeoutError) as exc:
                # Never replace a failed boot. Each next job uses a fresh VM.
                print('REJECTED', name, exc, flush=True)


def quantile(values, pct):
    return sorted(values)[(len(values)*pct + 99)//100 - 1]


def verify_job(folder, job):
    ident = read(folder/'identity.json')
    require(all(ident[k] == v for k, v in job.items()), f'wrong job {folder}')
    args = [a for a in ident['command'][-1].split() if a.startswith('ka.')]
    require(args == ['ka.mode='+job['mode'], 'ka.test=mutex', *job['params']], 'guest args')
    return ident


def clock_cost(text, tcg):
    if not tcg:
        return clocks(text)
    # Audit the probe on TCG. A passing ratio never qualifies a KVM result.
    headers = raw.records(text, 'P63CLOCK')
    require('Switched to clocksource tsc\n' in text and len(headers) == 12 and
            len({(h['seq'], h['set']) for h in headers}) == 1, 'unstable clock')
    pairs = {(phase, cpu): [] for phase in (0, 1) for cpu in range(6)}
    for line in text.splitlines():
        if 'P63D ' not in line:
            continue
        phase, cpu, offset, times = line.split('P63D ')[1].split()
        group = pairs[int(phase), int(cpu)]
        ns = list(map(int, times.split(',')))
        require(len(ns) == 32 and int(offset) == len(group), 'clock data')
        group.extend(ns)
    for h in headers:
        samples = pairs.pop((h['phase'], h['cpu']))
        require(h['cs'] == 4 and h['hres'] == 1 and not (h['bad'] or h['change'])
                and len(samples) == 512 and min(samples) == h['min'] > 0
                and max(samples) == h['max'], 'clock probe')
    return max(h['max'] for h in headers)


def inspect(folder, tcg):
    meta = (receipt.check_emulated if tcg else receipt.check)(folder)
    text = (folder/'serial.log').read_text()
    cfg = raw.single(text, 'KA_CONFIG')
    mode = meta['mode']
    require(not cfg['diag'] and cfg['class'] == (1 if mode == 'K0' else 2)
            and text.count('KA_FINISHED clean=1') == 1 and 'KA_METER ' in text, 'fixture')
    roles, locks, rows = raw.sample_check(folder, text, cfg, mode)
    p, a = actions.config(folder, text, cfg)
    expected = stream.work(cfg['work']), stream.work(cfg['bg']) if cfg['bg'] else 0
    require(all((r['l_work'], r['m_work']) == expected for r in rows), 'different work')
    if p['trace']:
        actions.witness(cfg, roles, locks, rows, p, a, *actions.trace(text, a))
    elif mode != 'K0':
        require(a['bridge' if cfg['trylock'] else 'original'] == len(rows) == a['slow']
                and a['release'] == len(rows)*(3 if cfg['kind']==3 else 2)
                and not (a['bad_edge'] or a['rebind'] or a['duplicate']), 'PI source')
        check_routes(mode, a, len(rows))
    return rows[cfg['warm']:], a, text


def check_routes(mode, counts, total):
    if mode == 'K2':
        require(counts['nest_off'] == total, 'K2 must not dispatch')
    else:
        fallback = counts['nest_default'] if mode in ('K4P','K4Q','K4A') else 0
        escaped = counts['nest_escape'] if mode == 'K6' else 0
        require(counts['nest_dsq'] + fallback + escaped == total, 'unaccounted handoff')


def summarize(folder, tcg):
    rows, a, text = inspect(folder, tcg)
    row = dict(n=len(rows), writes=a['write'], queued=a['queue_busy'], miss=a['queue_miss'],
               escape=a['nest_escape'], anchor=a['nest_dsq'])
    scene = folder.name.split('-')[0]
    if scene not in ('quiet','chain'):
        if scene in ('rt','empty','epoch'):
            require(not (a['write'] or a['nest_dsq'] or a['nest_escape']), 'unauthorized action')
        elif scene in ('mask','stale'):
            require(a['nest_'+scene] == len(rows) and not a['queue_busy'], 'bypassed gate')
        elif scene == 'busy':
            require(a['nest_escape'] > 0, 'no queue escape exercised')
        return row

    g = clock_cost(text, tcg)
    wait = [r['x_got']-r['x_try'] for r in rows]
    hand = [r['x_got']-r['l_end'] for r in rows]
    bg = [r['m_end']-r['m_go'] for r in rows if r['m_go']]
    worst = rows[wait.index(max(wait))]
    row.update(wait50=quantile(wait, 50), wait95=quantile(wait, 95), wait99=quantile(wait, 99),
               maximum=max(wait), worst_pre=worst['l_end']-worst['x_try'],
               worst_hand=worst['x_got']-worst['l_end'], hand50=quantile(hand, 50),
               hand99=quantile(hand, 99), bg50=quantile(bg, 50) if bg else '',
               bg95=quantile(bg, 95) if bg else '', g=g, wait_100g=int(min(wait)//100 > g),
               same=sum(r['x_switch_cpu']==r['x_got_cpu']==1 for r in rows),
               bg_first=sum(r['l_drop']<=r['m_start']<r['m_end']<=r['x_switch'] for r in rows))
    return row


def replay(root, tcg):
    saved = read(root/'jobs.json')
    schedule = jobs(tcg)
    require(saved == dict(tcg=tcg, jobs=schedule) and list(saved['jobs']) == list(schedule),
            'different accelerator, inputs or plan order')
    require({p.name for p in root.iterdir() if p.is_dir()} == set(schedule), 'boot set')
    rows, rejected, seen = {}, [], set()
    build = None
    pins = None
    previous_end = 0
    for name, job in schedule.items():
        folder = root/name
        ident = verify_job(folder, job)
        result = read(folder/'result.json')
        require(previous_end < ident['start_mono_ns'] == result['start_mono_ns']
                < result['end_mono_ns'], 'overlap or reordered boot')
        previous_end = result['end_mono_ns']
        key = ident['host_boot'], ident['sha256'], ident['command'][:-1]
        if build is None:
            build = key
        require(build == key, 'host, binary or tool drift')
        serial = receipt.sha(folder/'serial.log')
        require(serial not in seen, 'duplicate boot')
        seen.add(serial)
        if result['ok'] is False:
            require(result['files'] == {f.name: receipt.sha(f) for f in folder.iterdir()
                    if f.is_file() and f.name!='result.json'}, 'damaged rejected boot')
            rejected.append(name)
            rows[name] = dict(status='REJECTED', serial=serial)
            continue
        before = read(folder/'schedstat.before.json')
        cpus = [record['cpu'] for record in before.values()]
        if pins is None:
            pins = cpus
        require(cpus == pins, 'CPU placement drift')
        rows[name] = dict(status='ok', serial=serial, **summarize(folder, tcg))
    return rows, rejected


def report(rows, rejected, tcg, csv_path):
    # An unsuccessful boot has no value. Never silently substitute a retry.
    print('TCG — descriptive only' if tcg else 'KVM — exploratory crossover')
    print('Rejected boots:', ', '.join(rejected) or 'none')
    pairs = []
    for b in range(1, 13):
        pair = [rows[f'chain-{b:02d}-{arm}'] for arm in ('K4','K6')]
        if all(r['status']=='ok' for r in pair):
            pairs.append(pair)
    print('Complete K4/K6 pairs:', len(pairs), '/ 12')
    require(pairs, 'no complete pairs')
    print('Both wait minima exceed 100x clock cost:',
          sum(a['wait_100g'] and b['wait_100g'] for a, b in pairs), '/', len(pairs))
    precise = [100*(a['wait50']-b['wait50'])/a['wait50'] for a,b in pairs
               if a['wait_100g'] and b['wait_100g']]
    if precise:
        print(f'Clock-ratio subset only, paired P50 reduction {median(precise):+.2f}%')
    for key in ('wait50', 'wait95', 'wait99', 'hand50', 'hand99', 'bg50', 'bg95'):
        deltas = [100*(a[key]-b[key])/a[key] for a, b in pairs]
        old, new = [median(p[i][key] for p in pairs)/1e6 for i in (0,1)]
        print(f'{key:8} {old:7.3f} -> {new:7.3f} ms, paired reduction {median(deltas):+.2f}%, '
              f'lower in {sum(d>0 for d in deltas)}/{len(pairs)}')
    for name, i in [('K4',0), ('K6',1)]:
        print(name, 'background finished before X ran:',
              sum(p[i]['bg_first'] for p in pairs), '/', sum(p[i]['n'] for p in pairs))
    for name, row in rows.items():
        if name.startswith('quiet-') and row['status']=='ok':
            print(name, 'same CPU at first run and acquire:', row['same'], '/', row['n'])
    if csv_path:
        fields = list(dict.fromkeys(key for row in rows.values() for key in row))
        with csv_path.open('x', newline='') as out:
            writer = csv.DictWriter(out, fieldnames=['boot', *fields], lineterminator='\n')
            writer.writeheader()
            writer.writerows(dict(boot=k, **v) for k,v in rows.items())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--tcg', action='store_true', help='opt in to emulation')
    parser.add_argument('--replay', action='store_true', help='do not launch a VM')
    parser.add_argument('--csv', type=Path, help='new CSV path, times in ns')
    opts = parser.parse_args()
    if not opts.replay:
        run(opts.root, opts.tcg)
    results, errors = replay(opts.root, opts.tcg)
    report(results, errors, opts.tcg, opts.csv)
    if errors:
        raise SystemExit(2)
