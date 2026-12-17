"""Replay embedded bench.c captures offline. No VM or filesystem writes.

Wait = H.got - H.attempt. A hit means temporal overlap with an exclusive
conflict, not proof of queue insertion. In 40Q only H's object and L's restoration
are recorded. In 57Q switch counts and run_delay span worker bodies, not H wait.
L priority is sampled once just before drop, not continuously.
"""
from collections import Counter
import json
from pathlib import Path
import re
import sys

from verify_version import layout, extension, actor_ids, distributions, FILES, checksum, clocks, digest, monitor, check

MODES = ('SOLO INV MULTI CHAIN WW ' +
         'SOLO WW READ_W W_READ TWO MIX INV INV2 ' * 2 + 'SOLO INV WW INV2 INV2 INV2 INV2').split()
FAMILIES = ['mutex']*5 + ['rwsem']*8 + ['rwlock']*8 + ['rt_mutex']*3 + ['rwsem']*2 + ['rwlock']*2
MODES.extend(['MULTI']*4)
FAMILIES.extend(['rwsem', 'rwlock']*2)
DEFAULT = dict(n=0, u=10000, mask=0xffffff, short=32000, long=320000, med=1500000, warm=32)


def stats(values):
    if not values:
        return None
    v = sorted(values)
    return dict(n=len(v), min=v[0], max=v[-1], **{
        'p'+str(p): v[(len(v)*p+99)//100-1] for p in (50, 95, 99)})


def metadata(s, cmd):
    cfg = DEFAULT.copy()
    seen = set()
    for word in cmd.split():
        if word.startswith('p63.'):
            name, val = word[4:].split('=')
            check(name in cfg and name not in seen, 'unexpected/duplicate parameter')
            cfg[name] = int(val, 0)
            seen.add(name)
    check(all(0 <= v <= 0xffffffff for v in cfg.values()) and
          0 < cfg['n'] <= 4096 and cfg['u'] <= 20000 and cfg['warm'] <= 256, 'limits')
    begin = re.findall(r'P63BEGIN .*', s)
    prefix = ('P63BEGIN n={n} u={u} warm={warm} mask={mask:x} short={short} '
              'long={long} med={med} pi=').format(**cfg)
    check(len(begin) == 1 and re.fullmatch(re.escape(prefix)+'[01]{5}', begin[0]), 'begin')
    cfg['pi'] = begin[0][-5:]
    service = re.findall('P63SERVICE .*', s)
    if 'P63AGED' in s:
        check(re.findall(r'P63AGED .*',s)==['P63AGED enabled=1 before_workers=1']
              and cfg['pi']=='11111', 'aged deferral opt-in')
        cfg['aged_once']=True
    if 'P63XM' in s:
        check(re.findall(r'P63XM .*', s)==['P63XM extra=2,3,10,18,30,31 writers=28,29,30,31 cpu=1 fifo=40'],
              'extra medium placement')
        cfg['extra_medium'] = True
    check(cfg.get('extra_medium') or cfg['mask'] < (1 << 28), 'missing extended cases')
    cfg['service'] = bool(service)
    if service:
        check(cfg['pi'] == '11111' and service == [
              'P63SERVICE online=1 cpu=5 fifo=50', 'P63SERVICE online=0 stopped=1'],
              'explicit service lifetime')
    jobs = re.findall('P63JOBS .*', s)
    cfg['selected_service'] = bool(jobs)
    cfg['service_cpu'] = 2 if jobs and ' cpu=2 ' in jobs[0] else 5 if jobs or service else None
    if jobs:
        service_cpu = cfg['service_cpu']
        expected = [i for i,k in enumerate(FAMILIES)
                    if k in ('rwsem','rwlock') and cfg['mask'] & (1 << i)]
        check(not service and cfg['pi']=='11111' and len(jobs)==len(expected),
              'per-case service configuration')
        for i,line in zip(expected, jobs):
            hit = re.fullmatch(f'P63JOBS id={i} cpu={service_cpu} fifo=50 stopped=1 jobs=([0-9]+)',line)
            limit = (cfg['n']+cfg['warm'])*2 if MODES[i] in ('TWO','INV2') else 0
            check(hit and int(hit[1]) <= limit, 'per-case service lifetime')
    local = 'P63LOCAL hcpu=1 mutex_only=1' in s
    check(not local or not (cfg['mask'] & ~0xe0001f), 'unsupported local case')
    cfg['hcpu']=1 if local else 3
    return cfg, actor_ids(s, cfg['hcpu'])


def schedule(cfg):
    total = 0
    for i, mode in enumerate(MODES):
        if cfg['mask'] & (1 << i):
            solo = mode == 'SOLO'
            count = cfg['warm'] + cfg['u' if solo else 'n']
            for stage, loops in enumerate([0] if solo else [cfg['short'], cfg['long']]):
                total += count
                yield i, stage, loops, count, total


def stage_stats(records, spec, cfg, actors, state, floor):
    i, stage, loops, count, _ = spec
    family, mode = FAMILIES[i], MODES[i]
    key = 'bridge' if mode == 'CHAIN' else family
    holders = 0 if mode == 'SOLO' else 2 if mode in ('TWO', 'INV2') else 1
    extra = mode in ('CHAIN', 'MIX', 'MULTI')
    medium = mode in ('INV', 'INV2') or (extra and i not in (28,29) and cfg.get('extra_medium', False))
    bit = dict(mutex=0, rwsem=1, rwlock=3).get(family)
    readers = mode in ('W_READ', 'TWO', 'INV2')
    pi = bit is None or cfg['pi'][bit + int(readers)] == '1'
    waits, totals, work, burden = [], [], [], []
    series = {}
    flags, samples, counts = Counter(), {}, Counter()
    for seq in range(count):
        x = next(records)
        measured = seq >= cfg['warm']

        def expect(test, what):
            if not test:
                label = what if measured else 'warm.' + what
                flags[label] += 1
                samples.setdefault(label, []).append(seq)

        a, g, end = x[3], x[4], x[37]
        prev = state['last']
        expect(x[:3] == (i, loops, seq), 'sequence')
        expect(prev < a < g < end, 'H.order')
        expect(x[5] == actors[5] and x[6] == x[38] == cfg['hcpu'], 'H.actor')
        objects = state['objects']
        expect(objects.setdefault(key, x[7]) == x[7] > 0 and
               len(set(objects.values())) == len(objects), 'H.object')
        if len(x) == 57:
            primary = objects.setdefault(family, x[42]) if mode == 'CHAIN' else x[7]
            expect(len(set(objects.values())) == len(objects), 'bridge.alias')
            extension(x, actors, holders, extra, primary, expect, series if measured else None)
        last, until = end, 0
        boosted = 0
        for j in range(2):
            off = 8 + 8*j
            held, start, stop, rel, cpu, prio, restored, value = x[off:off+8]
            if j >= holders:
                expect(not any(x[off:off+8]), 'unused.L')
                continue
            # Gate release precedes H.attempt. L may start first. L.released
            # is sampled after unlock, so it need not precede H.got.
            expect(prev < held < start < stop < rel and held < a and stop < g, f'L{j}.order')
            if j:
                expect(x[8] < held < x[9], 'L.ready_order')
            expect(cpu == j+1 and value == checksum(loops), f'L{j}.cpu_sum')
            expect(restored == 89, f'L{j}.restore')
            allowed = (19, 89, 79) if pi and extra else (19, 89) if pi else (89,)
            if (j == 1 and holders == 2 and ((cfg['service'] and family == 'rwlock') or
                    (cfg['selected_service'] and family in ('rwsem','rwlock')))):
                allowed += (49,)
            expect(prio in allowed, f'L{j}.priority')
            if measured:
                counts[f'L{j}.prio{prio}'] += 1
                counts[f'L{j}.overlap'] += int(a < stop)
                boosted += int(prio == 19)
                work.append(stop-start)
            until = max(until, stop)
            last = max(last, rel)
        if holders:
            expect(a < until, 'no_owner_overlap')
            if measured:
                counts['contended'] += int(a < until)
                counts['overlap_all'] += int(all(a < x[10+8*j] for j in range(holders)))
                counts['boost_any'] += int(boosted > 0)
                counts['boost_all'] += int(boosted == holders)
                if pi and a < until and not boosted:
                    counts['no_19_snapshot'] += 1
        if extra:
            xt, xg, xd, xc, xp = x[24:29]
            expect(x[8] < xt < xg < xd and x[10] < xg, 'X.order')
            expect(xt < min(a, x[10]), 'X.not_earlier')
            expect(xc == 4 and x[39] == checksum(loops), 'X.cpu_sum')
            expect(xp in ((19, 79) if pi else (79,)), 'X.priority')
            expect(xg != g, 'X.indeterminate_grant')
            if mode == 'CHAIN':
                expect(xg < g, 'chain.order')
            if measured:
                counts['X.first'] += int(xg < g)
                counts['H.first'] += int(g < xg)
                counts['X.earlier_request'] += int(xt < a)
                counts[f'X.prio{xp}'] += 1
                if mode == 'CHAIN':
                    counts['chain.both_19'] += int(xp == x[13] == 19)
                    counts['chain.ordered_both_19'] += int(xt < a < x[10] < xg < g and xp == x[13] == 19)
            last = max(last, xd)
        else:
            expect(not any(x[24:29]) and not x[39], 'unused.X')
        for j in range(2):
            ms, me, sm, cpu = x[29+j:37:2]
            if not medium or j >= holders or (24 <= i <= 27 and j != i % 2):
                expect(not (ms or me or sm or cpu), 'unused.M')
                continue
            expect(x[8+8*(holders-1)] < ms < me, f'M{j}.order')
            expect(cpu == j+1 and sm == checksum(cfg['med']), f'M{j}.cpu_sum')
            if measured:
                counts[f'M{j}.overlap'] += int(ms < g and me > a)
                burden.append(me-ms)
            last = max(last, me)
        state['last'] = last
        if measured:
            waits.append(g-a)
            totals.append(end-a)
    return dict(id=i, family=family, mode=mode, stage=stage, loops=loops,
                expected_pi=pi, wait_ns=stats(waits), H_cycle_ns=stats(totals),
                L_work_ns=stats(work), M_work_ns=stats(burden), counts=counts,
                clock_ok=bool(waits and floor is not None and min(waits)//100 > floor),
                scheduler=distributions(series), flags=flags, bad_seq=samples)


def replay(path, diagnostic=False):
    raw = {name: (path/name).read_bytes() for name in FILES}
    meta, result = [json.loads(raw[name]) for name in FILES[:2]]
    cmd, cwd = meta['command'], meta['cwd']
    suffix = '_mono_ns' if 'start_mono_ns' in meta else '_ns'
    check(result['ok'] and not meta['self_test'] and not result['self_test'] and
          result['end'+suffix] > meta['start'+suffix] and Path(cwd).name == path.name, 'boot identity')
    check(cmd[-4] == '-kernel' and cmd[-2] == '-append' and
          all(re.fullmatch('[0-9a-f]{64}', meta['sha256'][f]) for f in
              (cmd[0], cmd[cmd.index('-bios')+1], cmd[-3])), 'image identity')
    s = raw['serial.log'].decode('ascii').replace('\r', '')
    check(s.count('Kernel command line: ' + cmd[-1] + '\n') == 1, 'cmdline')
    words = cmd[-1].split()
    if diagnostic:
        # Timing replays reject these switches. Only diagnostic runs can
        # pair a guard/retirement test with the independent bench dump.
        probes = {'check':'CHECK PASS', 'guard':'GUARD PASS', 'assistcheck':'ASSIST PASS',
                  'admit':'ADMIT PASS', 'mixedcheck':'MIXED PASS', 'release':'REL PASS',
                  'fair':'FAIR DONE', 'tiers':'TIERS DONE', 'chaincheck':'CHAIN PASS',
                  'peercheck':'PEER PASS', 'wakecheck':'WAKE PASS',
                  'wakecancel':'WAKECANCEL PASS', 'wakeidle':'WAKEIDLE PASS jobs=0 cases=5',
                  'gatecheck':'GATE PASS', 'spincheck':'SPIN PASS', 'latecheck':'LATE PASS', 'ordercheck':'ORDER PASS'}
        count_modes = [opt for opt in words if opt.startswith('p63.countcheck=')]
        if count_modes:
            check(len(count_modes) == 1 and count_modes[0][-2:] in ('=1', '=2', '=3') and
                  count_modes[0] == 'p63.countcheck=' + count_modes[0][-1] and
                  re.findall('P63COUNT PASS .*',s)==['P63COUNT PASS mode='+count_modes[0][-1]],
                  'count mode or completion')
            words.remove(count_modes[0])
        for k, done in probes.items():
            opt = 'p63.' + k + '=1'
            if opt in words:
                check(s.count('P63' + done) == 1, 'missing diagnostic ' + k)
                words.remove(opt)
    cfg, actors = metadata(s, ' '.join(words))
    if diagnostic:
        cfg['diagnostic'] = True
    stages = list(schedule(cfg))
    row = layout(result['stride'])
    n = stages[-1][-1]
    check(0 < n <= 110000 and result['rows'] == n and result['stride'] == row.size and
          result['bytes'] == n * row.size == len(raw['rows.bin']) and
          result['sha256'] == digest(raw['rows.bin']) and
          0 < result['addr'] <= 512*1024**2 - result['bytes'], 'dump integrity')
    check(re.findall('P63DONE .*', s) == [f'P63DONE id={i} loops={loops} rows={total}'
          for i, _, loops, _, total in stages] and re.findall('P63DUMP .*', s) ==
          [f"P63DUMP addr={result['addr']:x} bytes={n*row.size} rows={n} stride={row.size}"],
          'stage boundaries')
    flags = []
    if raw['stderr.log'] or re.search(r'BUG:|WARNING:|Oops:|Kernel panic|Call Trace:', s):
        flags.append('diagnostics')
    monitor(raw, result, cwd)
    try:
        check('clocksource: Switched to clocksource kvm-clock' in s, 'clocksource')
        floor = clocks(s)
    except ValueError as e:
        floor = None
        flags.append(str(e))
    state = dict(last=0, objects={})
    records = row.iter_unpack(raw['rows.bin'])
    groups = [stage_stats(records, spec, cfg, actors, state, floor) for spec in stages]
    return dict(path=str(path), sha256={k: digest(v) for k, v in raw.items()},
                inputs=meta['sha256'], config=cfg, H_pid=actors[5], actors=actors, stride=row.size, objects=state['objects'],
                F_ns=floor, flags=flags, stages=groups,
                rows_ok=not flags and not any(g['flags'] for g in groups),
                all_clock_ok=all(g['clock_ok'] for g in groups))


def main():
    if not sys.argv[1:]:
        raise SystemExit('usage: python3 -B general_check.py BOOT_DIR [BOOT_DIR ...]')
    reports = []
    fail = False
    diagnostic = sys.argv[1] == '--diagnostic'
    paths = sys.argv[2:] if diagnostic else sys.argv[1:]
    if not paths:
        raise SystemExit('missing boot directory')
    for name in paths:
        try:
            reports.append(replay(Path(name), diagnostic))
        except (ValueError, IndexError, KeyError, TypeError, OSError, StopIteration) as e:
            reports.append(dict(path=name, error=f'{type(e).__name__}: {e}'))
            fail = True
    print(json.dumps(dict(scope=__doc__, boots=reports), indent=2))
    return int(fail)


if __name__ == '__main__':
    sys.exit(main())
