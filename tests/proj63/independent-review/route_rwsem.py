#!/usr/bin/env python3
"""Independently align rwsem PI, EXT slice and cold-boot timing events in Stage 3 serials."""
from __future__ import annotations
import argparse, csv, hashlib, itertools, json, re, statistics
from collections import Counter, defaultdict
from pathlib import Path
import reader_perf_serial as perf

def check(cond, *why):
    if not cond:
        raise ValueError(why or 'unexpected serial evidence')

def kv(line):
    return dict(re.findall('([\\w]+)=([^\\s]+)', line))

def num(row, *keys):
    return tuple((int(row[k]) for k in keys))

def status(text, ident):
    lines = text.splitlines()
    matching = lambda test: [i for (i, line) in enumerate(lines) if test(line)]
    first = matching(lambda x: 'sched_ext: BPF scheduler "lockcoop" enabled' in x)
    attach = matching(lambda x: x.startswith('STAGE3_ATTACH id=' + ident + ' ') and 'state=enabled ops=lockcoop' in x)
    after = matching(lambda x: x.startswith('STAGE3_AFTER id=' + ident + ' '))
    disable = matching(lambda x: 'sched_ext: BPF scheduler "lockcoop" disabled (' in x)
    exit_lines = matching(lambda x: x.startswith('EXIT:'))
    check(all((len(x) == 1 for x in (first, attach, after, disable, exit_lines))), ident, 'unaccounted SCX start or exit')
    (start, attached, end, stop, exit_line) = (x[0] for x in (first, attach, after, disable, exit_lines))
    online = 'state=enabled ops=lockcoop' in lines[end]
    check(start < attached < end and attached < stop and (stop < exit_line), ident, 'unordered attach')
    if online:
        check(end < stop and 'unregistered from user space' in lines[stop] and ('unregistered from user space' in lines[exit_line]), ident, 'non-user departure')
    else:
        check(stop < end and 'state=disabled' in lines[end] and ('runnable task stall' in lines[stop]) and ('runnable task stall' in lines[exit_line]), ident, 'unexplained departure')
    return (online, float(re.match('\\[\\s*([\\d.]+)\\]', lines[stop])[1]))

def inventory(root, suite):
    raw = (root / 'freeze.json').read_bytes()
    reported = (root / 'freeze.sha256').read_text().strip()
    check(hashlib.sha256(raw).hexdigest() == reported, 'changed freeze')
    fr = json.loads(raw)
    check(fr['suite'] == suite and fr['mask'] == '12,14,16,18,20,22', 'suite or CPU mask')
    expected = [q['stem'] for q in fr['plan']]
    observed = [q.parent.name for q in root.glob('*/boot.json')]
    check(len(observed) == len(expected) == len(set(expected)) and set(observed) == set(expected), 'incomplete or duplicate manifest')
    inputs = root / 'inputs'
    if inputs.is_dir():
        files = {inputs/'scx_lockcoop': fr['scheduler_sha256'], inputs/'initrd': fr['initrd_sha256']}
        for arm, spec in fr['images'].items():
            files[inputs/arm/'bzImage'] = spec['kernel']
            files[inputs/arm/'config'] = spec['config']
        for path, digest in files.items():
            check(hashlib.sha256(path.read_bytes()).hexdigest() == digest, path, 'frozen input')
    return fr

def functional(d):
    fr = inventory(d, 'functional')
    ids = set()
    hashes = set()
    check(len(fr['plan']) == 9 and {(x['arm'], x['mode']) for x in fr['plan']} == set(itertools.product(('native', 'off', 'on'), ('off', 'on', 'trace'))))
    for p in fr['plan']:
        path = d / p['stem']
        m = json.loads((path / 'boot.json').read_text())
        raw = (path / 'serial.txt').read_bytes()
        t = raw.decode().replace('\r', '')
        check(m['exit'] == 0 and m['mode'] == p['mode'] and (m['suite'] == fr['suite']) and (m['mask'] == fr['mask']))
        check(m['kernel_sha'] == fr['images'][p['arm']]['kernel'] and m['initrd_sha'] == fr['initrd_sha256'])
        check(m['serial_sha'] == hashlib.sha256(raw).hexdigest() and m['id'] == fr['run_id'] + '-' + p['stem'] and (m['id'] not in ids) and (m['serial_sha'] not in hashes))
        ids.add(m['id'])
        hashes.add(m['serial_sha'])
        check(f"STAGE3_EXIT id={m['id']} ok=1 rc=0 state=disabled" in t and t.count('reboot: Power down') == 1 and ('Kernel panic' not in t))
        check(status(t, m['id'])[0], p['stem'], 'functional SCX left early')

        def records(tag):
            return [kv(line) for line in t.splitlines() if re.search('\\b' + tag + ' ', line)]
        e = [kv(l) for l in t.splitlines() if l.startswith('RWSEM_PI ns=')]
        pi = p['arm'] != 'native'
        tracked = p['arm'] == 'on'
        tm = p['mode'] == 'trace'
        check(bool(e) == tm)
        fifo = records('P63RW_FIFO')
        check(len(fifo) == 8 and list(map(lambda x: int(x['trial']), fifo)) == list(range(8)))
        for q in fifo:
            check(num(q, 'base', 'before', 'class_before', 'waiting', 'class_wait', 'after', 'class_after') == (120, 120, 2, 19 if pi else 120, 3 if pi else 2, 120, 2))
            if tm:
                relevant = [z for z in e if z['sem'] == q['sem'] and z['owner'] == q['low'] and (z['waiter'] == q['high'])]
                for kind in [2, 3]:
                    rr = [z for z in relevant if int(z['kind']) == kind]
                    check(len(rr) == int(pi), (q, rr))
                    if rr:
                        check(rr[0]['role'] == '1' and num(rr[0], 'before', 'after') == ((120, 19) if kind == 2 else (19, 120)))
        snapshots = records('P63AR')
        roles = records('P63AR_ID')
        hist = Counter()
        check(len(snapshots) == 40 and len(roles) == 21)
        for v in snapshots:
            if int(v['wait_slot']) in [0, 1]:
                who = int(v['slot' + v['wait_slot']])
                check(tracked and int(v['e' + str(who)]) == 19 and (int(v['e' + str(1 - who)]) == int(v['b' + str(1 - who)])))
            else:
                check(num(v, 'b0', 'b1') == num(v, 'e0', 'e1'))
        for z in [z for z in e if z['kind'] in ['2', '3'] and z['role'] in ['2', '3']]:
            matching = [u for u in roles if u['role'] == '2' and u['tid'] == z['waiter']]
            check(len(matching) == 1 and tracked)
            case = matching[0]['case']
            check(case != 'plain')
            sample = next((q for q in snapshots if q['case'] == case))
            ordinal = int(z['role']) - 2
            elig = {q['tid'] for q in roles if q['case'] == case and q['role'] in ['0', '1']}
            check(z['sem'] == sample['addr'] and z['backend'] == sample['g' + str(ordinal)] and (z['owner'] in elig))
            check(z['donor'] == z['waiter'] and z['after'] == '19' if z['kind'] == '2' else z['donor'] == '0' and z['before'] == '19')
            hist[z['role'], z['kind']] += 1
        check(not tm or not tracked or hist == {('2', '2'): 7, ('2', '3'): 7, ('3', '2'): 6, ('3', '3'): 6})
        act = records('P63RW_ACTION')
        wk = records('P63RW_WAITER')
        check(len(act) == 4 and len(wk) == 24)
        grants = []
        hard = []
        for a in act:
            workers = {x['tid']: x for x in wk if x['trial'] == a['trial']}
            check(len(workers) == 6)
            target = [q for q in e if q['sem'] == a['lock'] and q['owner'] == a['owner']]
            ret = {}
            for q in target:
                if q['kind'] == '4' and q['waiter'] in workers:
                    ret.setdefault(q['waiter'], []).append(int(q['ns']))
            starts = defaultdict(list)
            for q in target:
                if q['kind'] == '1' and q['waiter'] in workers:
                    starts[q['waiter']].append(int(q['ns']))
            ne = 0
            ge = 0
            for q in target:
                if q['kind'] != '8':
                    continue
                if not int(a['held']) <= int(q['ns']) <= int(a['work_end']):
                    continue
                check(q['role'] == '1' and int(q['after']) - int(q['before']) == 500000)
                at = int(q['ns'])
                n = sum((any((b <= at <= en for b in bb for en in ret.get(w, []) if b <= en)) and int(workers[w]['req']) <= at <= int(workers[w]['acq']) for (w, bb) in starts.items()))
                ne += 1
                ge += int(n >= 4)
            grants.append(ne)
            hard.append(ge)
            check(not tm or ne > 0, (p, a['trial'], ne))
        can = records('P63RW_CANCEL')[0]
        ce = records('P63RW_CW')
        check(len(ce) == 6 and all((int(x['req']) <= int(x['blocked']) <= int(x['sig']) <= int(x['returned']) and int(x['rc']) == -4 for x in ce)))
        check(int(can['last']) == max((int(x['returned']) for x in ce)) and int(can['end']) - int(can['last']) >= 32000000)
        cx = [int(q['ns']) for q in e if q['sem'] == can['sem'] and q['owner'] == can['owner'] and (q['kind'] == '8')]
        pre = sum((int(can['held']) <= at < min((int(x['sig']) for x in ce)) for at in cx))
        post = sum((int(can['last']) <= at < int(can['end']) for at in cx))
        check(not tm or (pre > 0 and post == 0))
        print(p['stem'], p['mode'], 'fifo', len(fifo), 'snapshot', len(snapshots), 'donationbyrole', dict(hist), 'action', grants, 'four_waiters', hard, 'cancel pre/post', pre, post, 'post_ms', (int(can['end']) - int(can['last'])) / 1000000.0)

def latency(run, out, require_online):
    freeze = inventory(run, 'latency')
    plan = freeze['plan']
    ids = set()
    hashes = set()
    allm = []
    allw = []
    arms = ['native', 'off', 'on']
    state = []
    check(len(plan) == 18 and {tuple((x['arm'] for x in plan if x['block'] == b)) for b in range(1, 7)} == set(itertools.permutations(arms)), 'six permutations')
    for q in plan:
        p = run / q['stem']
        j = json.loads((p / 'boot.json').read_text())
        raw = (p / 'serial.txt').read_bytes()
        check(j['kernel_sha'] == freeze['images'][q['arm']]['kernel'] and j['initrd_sha'] == freeze['initrd_sha256'] and (j['mask'] == freeze['mask']) and (j['mode'] == q['mode'] == 'on'), q['stem'], 'frozen images or mode')
        check(j['exit'] == 0 and j['serial_sha'] == hashlib.sha256(raw).hexdigest() and (j['id'] == freeze['run_id'] + '-' + q['stem']) and (j['id'] not in ids) and (j['serial_sha'] not in hashes), q['stem'], 'metadata')
        ids.add(j['id'])
        hashes.add(j['serial_sha'])
        (online, stop) = status(raw.decode(), j['id'])
        (mm, ww) = perf.inspect(p / 'serial.txt', q['stem'], q['arm'], j['id'], q['block'])
        allm.append(mm)
        allw += ww
        windows = {}
        for line in raw.decode().splitlines():
            if ' P63AP ' not in line:
                continue
            (label, *fields) = line.split(' P63AP ', 1)[1].split()
            if label == 'F':
                windows[fields[0]] = [int(fields[1]), int(fields[2]), int(fields[3])]
            elif label == 'L':
                limits = windows.setdefault('H', [int(fields[1]), 0])
                limits[1] = max(limits[1], *(int(fields[k]) for k in (2, 3, 4, 7, 8)))
            elif label == 'LR':
                limits = windows.setdefault('H', [int(fields[2]), 0])
                limits[0] = min(limits[0], int(fields[2]))
                limits[1] = max(limits[1], int(fields[5]))
            elif label == 'S':
                limits = windows.setdefault('solo', [int(fields[2]), 0])
                limits[1] = max(limits[1], int(fields[3]))
        state.append(dict(stem=q['stem'], arm=q['arm'], whole_run_online=online, scx_exit_s=stop, **{k + '_start_ns': v[0] for (k, v) in windows.items()}, **{k + '_end_ns': v[-1] for (k, v) in windows.items()}))
    print('whole-run LockCoop online', len([x for x in state if x['whole_run_online']]), 'of', len(state))
    for v in state:
        print(v['stem'], 'on until requested stop' if v['whole_run_online'] else 'runnable task stall', 'exit_s', v['scx_exit_s'], 'H_end_ns', v['H_end_ns'], 'start,equal/mixed/equal_paced/mixed_paced', *(v[k + '_start_ns'] for k in perf.FAIR))
    if require_online:
        check(all((x['whole_run_online'] for x in state)), 'SCX did not remain active through every workload')
    out.mkdir(exist_ok=False)
    perf.summarize(allm, allw, out)
    perf.write_rows(out / 'scx-state.csv', state)
    for arm in arms:
        rr = [x for x in allm if x['arm'] == arm]
        print('median', arm, {k: statistics.median((x[k] for x in rr)) for k in ('solo_read_ops_s', 'solo_write_ops_s', 'writer_p99_ns', 'writer_max_ns')})
    by = {(x['arm'], x['block']): x for x in allm}
    for (l, r) in [('native', 'off'), ('off', 'on'), ('native', 'on')]:
        for key in ['solo_read_ops_s', 'solo_write_ops_s', 'writer_p99_ns', 'writer_max_ns']:
            delta = [100 * (by[r, b][key] / by[l, b][key] - 1) for b in range(1, 7)]
            print('pair', l, r, key, round(statistics.median(delta), 3), 'up/down', sum((x > 0 for x in delta)), sum((x < 0 for x in delta)))
if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest='suite', required=True)
    sub = subs.add_parser('functional')
    sub.add_argument('inputs', type=Path)
    sub = subs.add_parser('latency')
    sub.add_argument('inputs', type=Path)
    sub.add_argument('new_output', type=Path)
    sub.add_argument('--require-online', action='store_true', help='reject measurements interrupted by a LockCoop watchdog')
    args = cli.parse_args()
    if args.suite == 'functional':
        functional(args.inputs)
    else:
        latency(args.inputs, args.new_output, args.require_online)
