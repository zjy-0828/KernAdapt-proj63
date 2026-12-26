#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Recalculate the selected observations from serial output and archived summaries, offline."""
import hashlib
import json
import lzma
import runpy
from collections import Counter
from pathlib import Path
from statistics import median


def check(condition, label):
    if not condition:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def records(data, path):
    rows = data['logs'][path]['rows']
    check(rows[-1] == 'GUEST_DONE' and rows.count('GUEST_DONE') == 1, path)
    return rows[:-1]


def values(lines, tag):
    return [list(map(int, line[len(tag):].split()))
            for line in lines if line.startswith(tag + ' ')]


def pressure(data, group):
    zeros = affected = total = windows = peak = 0
    empty = pending = 0
    eight = []
    writers = []
    eight_windows = 0
    widths = [2, 2, 2, 2, 2, 1, 2, 2, 3, 3, 8, 8]
    for batch in range(1, 4):
        for block in range(1, 13):
            name = f'{group}/{batch}-{block}-G.log'
            lines = records(data, name)
            check('R2ARM group=1' in lines and lines[-1] == 'KA_PRESSURE END', name)
            headers = values(lines, 'KA_PRESSURE WINDOW')
            rows = values(lines, 'KA_PRESSURE ROW')
            scenes = list(range(0 if block <= 8 else 4, 12))
            check([h[:2] for h in headers] == [[s, widths[s]] for s in scenes], name)
            check([r[:2] for r in rows] ==
                  [[s, j] for s in scenes for j in range(widths[s] + 3)], name)
            for scene in scenes:
                readers = [r for r in rows if r[0] == scene and r[1] < widths[scene]]
                writers.extend(r[6] + r[7] for r in rows if r[0] == scene and r[1] >= widths[scene])
                counts = [r[6] + r[7] for r in readers]
                check(all(len(r) == 23 and r[14] >= r[13] for r in readers), name)
                peak = max(peak, max(r[14] - r[13] for r in readers))
                total += len(counts)
                zeros += counts.count(0)
                windows += 1
                affected += 0 in counts
                empty += not any(counts)
                pending += sum(r[8] for r in readers)
                if widths[scene] == 8:
                    eight_windows += 1
                    eight.extend(counts)
    print(f'GROUP {group}: zero={zeros}/{total}, windows={affected}/{windows}, '
          f'8R median={median(eight)} (n={len(eight)}), max={peak} ns ({peak/1e6:.2f} ms)')
    check((total, windows, eight_windows, len(eight)) == (1236, 384, 72, 576), group)
    check((empty, pending) == ((33, 1190) if group == 'original' else (0, 972)), group)
    print(f'GROUP {group}: all readers unserved in {empty} windows, pending readers={pending}')
    w2 = writers[2::3]  # Row order checked above: readers, W0, W1, W2.
    check(len(writers) == 1152 and min(writers) > 0 and len(w2) == 384, group)
    print(f'GROUP {group}: 8R windows={eight_windows}, writers served={sum(x>0 for x in writers)}'
          f'/{len(writers)}, W2 served={sum(x>0 for x in w2)}/{len(w2)}, W2 min={min(w2)}')
    return zeros, affected, median(eight), peak


def paired_cost(data, summary):
    """Compare only matching batch, block and scene in the same campaign."""
    samples = {"all": [], "2": [], "3": []}
    for batch in range(1, 4):
        for block in range(1, 13):
            arms = []
            for arm in ('G', 'Q'):
                name = f'wB/{batch}-{block}-{arm}.log'
                lines = records(data, name)
                check(f'R2ARM group={int(arm == "G")}' in lines and
                      lines[-1] == 'KA_PRESSURE END', name)
                headers = values(lines, 'KA_PRESSURE WINDOW')
                rows = values(lines, 'KA_PRESSURE ROW')
                check([r[:2] for r in rows] ==
                      [[h[0], j] for h in headers for j in range(h[1] + 3)], name)
                metrics = {}
                for h in headers:
                    scene, n = h[:2]
                    block_rows = [r for r in rows if r[0] == scene]
                    counts = [r[6] + r[7] for r in block_rows]
                    check(len(counts) == n + 3 and scene not in metrics, name)
                    metrics[scene] = (h[:5], dict(pct_readers=sum(counts[:n]),
                                      pct_w2=counts[-1], pct_w0_p99=block_rows[n][16],
                                      pct_w0=counts[n]))
                arms.append(metrics)
            group, q = arms
            check(group.keys() == q.keys(), name)
            for scene, (header, g) in group.items():
                other, ref = q[scene]
                check(header == other and min(ref.values()) > 0, (name, scene))
                pair = {k: 100 * (g[k] / ref[k] - 1) for k in g}
                samples['all'].append(pair)
                if str(scene) in samples:
                    samples[str(scene)].append(pair)
    for key, pairs in samples.items():
        got = {k: round(median(p[k] for p in pairs), 2) for k in pairs[0]}
        got['n'] = len(pairs)
        expected = summary['B_vs_Q'] if key == 'all' else summary['by_scene'][key]
        check(got == expected and len(pairs) == (384 if key == 'all' else 24), (key, got))
        print(f'R1 matched G vs Q scene={key}: {got}')


def short_cost(data, summary):
    """Keep the failed protocol separate. Use the frozen nearest-rank convention."""
    order = [0, 1] + [0, 1, 1, 0] * 3
    result = [[], []]
    for boot in range(1, 7):
        for protocol in ('short1', 'Bshort'):
            name = f'tests/{protocol}-r{boot}/serial.log'
            rows = data['logs'][name]['rows']
            check(len(rows) == 2 and rows[0].startswith('KAX BEGIN 1 ') and
                  'KAX FAIL 52 wait_for_completion_timeout(c, 10 * HZ)' in rows[1], name)
        name = f'tests/cbenchshort-r{boot}/serial.log'
        lines = records(data, name)
        rows = values(lines, 'KAX X')
        check(lines[0].startswith('KAX BEGIN 2 ') and lines[-1] == 'KAX PASS', name)
        check([r[:5] for r in rows] ==
              [[2, 512, i, arm, j] for i, arm in enumerate(order) for j in range(32)], name)
        check(all(len(r) == 19 and r[6] > r[5] and r[7] > 0 and r[10] == 19
                  for r in rows), name)
        for arm in (0, 1):
            keep = [r for r in rows if r[2] >= 2 and r[3] == arm]
            waits = sorted(r[6] - r[5] for r in keep)
            cpu = [sum(r[7] for r in keep if r[2] == i) / 32
                   for i in range(2, 14) if order[i] == arm]
            check(len(waits) == 192 and len(cpu) == 6, name)
            result[arm].append((waits[95], waits[190], median(cpu), sum(r[8] == 0 for r in keep)))
    print('R1 protocol 1: 12 historical timeouts, excluded from protocol 2')
    for arm, label in enumerate(('Q', 'GROUP')):
        p50, p99, cpu, zero = zip(*result[arm])
        got = dict(n=6*192, p50_ns=median(p50), p99_ns=median(p99),
                   cpu_ns=median(cpu), zero_switch=sum(zero))
        check(got == summary['2x512'][label], (label, got))
        print(f'R1 protocol 2 {label}: {got}')


def census(data, name, group):
    lines = records(data, name)
    matches = [r[5] for r in values(lines[:-1], 'CENSUS')
               if r[:2] == [group, 8] and r[3:5] == [2, 49]]
    check(lines[-1] == 'CENSUS PASS' and matches == ([8, 8] if group else [1]*6), name)
    print(f'CENSUS {name}: {matches[0]}/8 in each of {len(matches)} snapshots')


def spin(data, name):
    samples = []
    for boot in range(1, 7):
        lines = records(data, f'tests/{name}-r{boot}/serial.log')
        headers = values(lines, 'SPROG WINDOW')
        rows = values(lines, 'SPROG ROW')
        check(lines[-1] == 'SPROG END' and [r[:2] for r in rows] ==
              [[i, j] for i in range(8) for j in range(4)], name)
        check([h[0] for h in headers] == list(range(8)) and
              sorted((h[1], h[2]) for h in headers) ==
              [(i, a) for i in range(4) for a in (0, 1)], name)
        samples.extend(r[5] for r in rows if headers[r[0]][2] == 1)
    print(f'SPIN {name}: zero={samples.count(0)}/{len(samples)}')
    return len(samples), samples.count(0)


def grants(data):
    total = 0
    for build in ('debug', 'release'):
        lines = records(data, f'tests/bound-{build}-plain/serial.log')
        check(len(lines) == 129 and lines[-1] == 'BYPASS PASS 128 16', build)
        for trial, line in enumerate(lines[:-1]):
            pair = [2, 1] if trial & 2 else [1, 2]
            seq = bytes(pair * 8 + [0] + pair)
            check(line == f'BYPASS {trial} {trial % 2} {seq.hex()}', line)
            total += len(seq)
    print(f'BYPASS grants={total}, head at #17 in {total//19} trials')
    first = [[], []]
    stats = {k: {} for k in ("native", "spin")}
    for boot in range(1, 7):
        lines = records(data, f'tests/Bhand-r{boot}/serial.log')
        rows = values(lines[:-1], 'HAND')
        check(lines[-1] == 'HAND PASS' and [r[:2] for r in rows] ==
              [[a, i] for a in (0, 1) for i in range(272)], 'HAND')
        for arm, trial, low, high, peer, *_ in rows:
            check(sorted([low, high, peer]) == [0, 1, 2] and
                  (not arm or [low, high, peer] == [2, 0, 1]), 'grant order')
            if trial >= 16:
                first[arm].append(high == 0)
        for arm, label in enumerate(('native', 'spin')):
            for col, field in [(5, 'release_to_high'), (13, 'release_to_all')]:
                v = sorted(r[col] for r in rows if r[0] == arm and r[1] >= 16)
                # 256 retained trials, nearest-rank P99 is the 254th observation.
                stats[label].setdefault(field + '_median_ns', []).append(median(v))
                stats[label].setdefault(field + '_p99_ns', []).append(v[253])
    for label, sample in zip(('native', 'SPIN'), first):
        print(f'HAND {label}: high first={sum(sample)}/{len(sample)}')
    check([sum(s) for s in first] == [0, 1536], 'high first')
    for arm, label in enumerate(('native', 'spin')):
        stats[label] = {k: median(v) for k, v in stats[label].items()}
        stats[label].update(n=len(first[arm]), high_first=sum(first[arm]))
    return stats


def cancellation(data):
    lines = records(data, 'tests/Bstorm-plain/serial.log')
    storm = values(lines[:-1], 'STORM')
    check(lines[-1] == 'STORM END rounds=12000 dips=0' and
          [r[0] for r in storm] == list(range(1, 12001)) and
          all(sorted(r[1:4]) == [0, 1, 2] and r[5] == 0 for r in storm), 'STORM')
    lines = records(data, 'tests/Bbridge-plain/serial.log')
    bridge = values(lines[:-1], 'BRIDGE')
    check(lines[-1] == 'BRIDGE PASS' and [r[:3] for r in bridge] ==
          [[i, m, j] for i in range(64) for m in range(5) for j in range(8)]
          and all(r[6] <= r[4] and r[7] == 0 for r in bridge), 'BRIDGE')
    print(f'STORM rounds={len(storm)}, BRIDGE rows={len(bridge)}, dips=0')


def udf(data):
    for name in ('Budf', 'Budf-clean', 'Budf-release'):
        ro, rw = [data['logs'][f'{name}/{mode}.log']['rows'] for mode in ('ro', 'rw')]
        check(all('reboot: machine restart' in rows[-1] for rows in (ro, rw)), name)
        check('KA_GUEST_DONE' in ro and
              any('KA_UDF_PASS id=r2 unmounts=2' in line for line in ro), name)
        check('RW_PASS writers=2 chunks=512 verified=512 remount=16 unmount=2' in rw, name)
        probes = [l for l in ro if 'UDF_PI lock=' in l]
        check(len(probes) == (2 if name == 'Budf' else 0) and
              all('effective=49 restored=120' in l for l in probes), name)
        print(f'UDF {name}: RO + RW, verified=512/512, remount=16, PI records={len(probes)}')


def kcsan(data, stage):
    markers = {1: 'CENSUS PASS', 2: 'SPIN PASS', 7: 'STRESS spin=1 operations=100000 PASS',
               8: 'GRAPH PASS', 9: 'RACE PASS', 12: 'REKEY PASS', 13: 'PROMOTE PASS',
               14: 'READER_EXIT PASS', 15: 'SCALE PASS', 16: 'RESERVATION PASS'}
    cases = {f'tests/Bks-{m}': v for m, v in markers.items()}
    if stage != 1:
        root = 'tests' if stage == 2 else 'matrix'
        cases = {f'{root}/fixed-b{b}m{m}': v for b in range(1, 4) for m, v in markers.items()}
        cases.update({f'{root}/fixedexit-r{i}': 'EXIT_CONTROL 12800' for i in range(1, 7)})
    fails = []
    for name, marker in cases.items():
        entry = data['logs'][name + '/serial.log']
        raw = entry['serial']
        check(digest(raw.encode()) == entry['sha256'], name)
        check(marker in raw and raw.count('GUEST_DONE') == 1 and
              'kcsan: non-strict mode configured' in raw and
              'kcsan: selftest: 3/3 tests passed' in raw and
              'AT Translated Set 2 keyboard' in raw, name)
        clean = not any(x in raw for x in ('BUG:', 'WARNING:', 'Oops:', 'Kernel panic', 'Call Trace:'))
        check(clean == entry['accepted'], name)
        if not clean:
            check('BUG: KCSAN:' in raw, name)
            fails.append(name)
    check(fails == {1: ['tests/Bks-15'], 2: ['tests/fixed-b1m2'], 3: []}[stage], fails)
    n = len(cases)
    print(f'KCSAN R{stage}: {n-len(fails)}/{n}, historical failures={fails}')


def historical(groups):
    # Recount archived flags. Clock/affinity evidence is outside this summary.
    check(len(groups) == 2, 'formal cohorts')
    for g, (rev, direct, throughput) in zip(groups, [('9e57df6', 12, 8), ('ad97948', 8, 5)]):
        check(g['freeze'].startswith(rev) and g['status'] == 'HOLD', rev)
        for key, expected in [('direct', direct), ('throughput', throughput)]:
            rows = g[key]
            if key == 'direct':
                units = [(r['arm'], r['id']) for r in rows]
                cells = (1, 2, 3, 11, 12, 18, 20)
                fields = ('p50_gap_percent', 'p99_gap_percent')
            else:
                units = [(r['arm'], (r['family'], r['read'])) for r in rows]
                cells = ((0, 0), (1, 0), (1, 1), (2, 0), (2, 1))
                fields = ('gap_percent',)
            check(sorted(units) == sorted((a, c) for a in 'NQG' for c in cells), key)
            for r in rows:
                within = all(0 <= r[f] <= 5 for f in fields)
                check(r['passed'] is within, (rev, key, r))
            count = sum(r['passed'] for r in rows)
            check(count == g[key + '_pass_count'] == expected, (rev, key))
            print(f'Historical {rev} HOLD: {key}={count}/{len(rows)}')


def boundaries(s):
    r4 = s['r4']
    for label, expected in [('stay', (1, 7)), ('back', (10, 10))]:
        outcomes = r4[label]
        check((outcomes['F'], sum(outcomes.values())) == expected, label)
        print(f'R4 {label}: fast={outcomes["F"]}/{sum(outcomes.values())}')
    batches = s['r5']['dispatch_boundary']
    check(len(batches) == 2, 'dispatch batches')
    for modes, expected in [(('return', 'occupied'), (36, 38)),
                            (('remote', 'local'), (6, 21)), (('local',), (3, 14))]:
        slow = Counter()
        for batch in batches:
            for mode in modes:
                slow.update({k: n for k, n in batch[mode].items() if k.startswith('S')})
        total = sum(slow.values())  # S? remains in the denominator.
        check((slow['SF'], total) == expected, modes)
        print(f'R5 {"+".join(modes)}: slow to fast={slow["SF"]}/{total}')
    for arm, target in [('P', 354), ('E', 0)]:
        arm_data = s['r6'][arm]
        groups = arm_data['enrollment'].values()
        n = sum(x['n'] for x in groups)
        switches = sum(x['switches'] for x in groups)
        check(n == arm_data['n'] == 1152 and switches == arm_data['last_switches'] == target, arm)
        print(f'R6 {arm}: last switches={switches}/{n}')


def frames(r7):
    batches = r7['first_vp']
    n = sum(b['n'] for b in batches.values())
    check(len(batches) == 3 and n == 38, 'R7 first transitions')
    for group, target in [('case', 21), ('control', 5), ('preceding', 7)]:
        check(all(sum(b[group].values()) == b['n'] for b in batches.values()), group)
        inside = sum(b[group].get('inside', 0) for b in batches.values())
        check(inside == target, group)
        print(f'R7 VP {group}: inside={inside}/{n}')
    fast = sum(b['fast_under_migration'] for b in batches.values())
    check(fast == 15, 'reverse lookup')
    print(f'R7 separate reverse lookup: fast under migration={fast}')
    for key in ('first', 'stable'):
        rows = r7[key]
        check(len(rows) == 12, key)
        for label, metric in [('cpi', lambda a: a[1]/a[0]),
                              ('cycles_per_ns', lambda a: a[1]/a[2]),
                              ('instructions', lambda a: a[0])]:
            change = median(100 * (metric(r['post']) / metric(r['pre']) - 1) for r in rows)
            check(round(change, 5) == r7['changes'][key + '_' + label], (key, label))
            print(f'R7 {key} {label}: {change:+.5f}%')


def writer(r7):
    p = r7['P_writer']
    pairs = p['tail_by_boot']
    check(len(pairs) == 12 and all(0 <= a <= b and b > 0 for a, b in pairs), 'tail')
    shares = []
    for i in range(0, 12, 2):
        (a, b), (c, d) = pairs[i:i+2]
        shares.append(100 * (a+c)/(b+d))
    share = sum(shares)/len(shares)
    wait = median(a for a, b in pairs)
    check(abs(share - p['tail_pct']) < 1e-8 and wait == p['submit_to_pending_ns'][1], 'P tail')
    print(f'R7 P tail: submit-to-pending={wait} ns, equal-boot share={share:.2f}%')
    totals = Counter()
    for cohort in ('full', 'again', 'cell', 'reverse'):
        for name in ('P-C', 'P-N', 'P-X'):
            trial = r7['P_comparisons'][cohort][name]
            times, cpu = (trial['rounds_pct'][k] for k in ('p99', 'cpu'))
            check(len(times) == len(cpu) == 6 and len(trial['medians_pct']) == 2, cohort)
            for values, m in zip((times, cpu), trial['medians_pct']):
                # Inputs and medians were rounded independently to 0.001 percentage point.
                check(abs(median(values) - m) <= 0.001000001, (cohort, name))
            count = sum(t < 0 and c < 0 for t, c in zip(times, cpu))
            check(count == trial['both_lower'], (cohort, name))
            totals[name] += count
            print(f'R7 {cohort} {name}: both lower={count}/6')
    check(totals == {'P-C': 10, 'P-N': 0, 'P-X': 0}, 'R7 counts across four cohorts')


def synthesis(data, handoff):
    s = json.loads(Path(__file__).with_name('synthesis.json').read_text(encoding='utf-8-sig'))
    check(s['schema'] == 'proj63 stage4 summary 1' and len(s['archives']) == 7, 'schema')
    for i in range(1, 4):
        check(s['archives'][str(i)]['evidence_zip_sha256'] == data[f'r{i}']['archive_sha256'], i)
    ack = s['r3_ack_probe']
    check(len(ack['obs']) == 8 and min(ack['obs']) > 0 and sum(ack['obs']) == 11 and
          ack['obslock'] == [0] * 8, 'diagnostic ACK observations')
    r1 = s['r1']
    for arm, observed in handoff.items():
        check(all(r1['handoff'][arm][k] == v for k, v in observed.items()), arm)
        print(f'R1 {arm} release-to-high P99={observed["release_to_high_p99_ns"]} ns')
    paired_cost(data['r1'], r1)
    short_cost(data['r1'], r1)
    q, group = (r1['2x512'][k] for k in ('Q', 'GROUP'))
    check(q['n'] == group['n'] == 1152, 'R1 2x512')
    for field in ('cpu_ns', 'p50_ns', 'p99_ns'):
        print(f'R1 2x512 GROUP/Q {field}: {100*(group[field]/q[field]-1):+.2f}%')
    historical(s['formal'])
    boundaries(s)
    frames(s['r7'])
    writer(s['r7'])


def main():
    blob = Path(__file__).with_name('records.json.xz').read_bytes()
    check(digest(blob) == '267a34b2c9c26c78a165b9d524aa86d522311b885f86558b926997832b2b9c6f',
          'records.json.xz SHA256')
    data = json.loads(lzma.decompress(blob))
    print("[1] Serial evidence")
    r1 = data['r1']
    check(pressure(r1, 'original') == (204, 84, 1, 2000962758), 'original')
    check(pressure(r1, 'wB') == (0, 0, 25944.5, 19696166), 'wB')
    census(data['early'], '1.log', 1)
    for name in ('plainq', 'debug', 'Bdebug'):
        census(r1, f'tests/{name}-1/serial.log', int(name != 'plainq'))
    check(spin(r1, 'spin0') == (96, 9) and spin(r1, 'Bspin') == (96, 0), 'SPIN')
    handoff = grants(r1)
    cancellation(r1)
    udf(r1)
    configs = [h for n in range(1, 4) for h in data[f'r{n}']['config_sha256'].values()]
    check(len(configs) == 5 and len(set(configs)) == 1, 'KCSAN configuration')
    for stage in range(1, 4):
        kcsan(data[f'r{stage}'], stage)
    print('Archived observations match, including historical failures.')
    print('[2] Cross-check R1 against serials and R2-R7 against summaries. No new acceptance run')
    synthesis(data, handoff)
    print('Summary checks match. Historical HOLD decisions unchanged.')
    print('[3] Supplement: verify SHA256 and rebuild archived tables')
    runpy.run_path(str(Path(__file__).with_name('supplement') / 'summary.py'))['verify']()


if __name__ == '__main__':
    main()
