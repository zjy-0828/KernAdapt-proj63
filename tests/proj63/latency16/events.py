#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Offline diagnostic replay, AI-assisted. Run: python3 -B events.py BOOT DEST.

PI samples precede p->prio assignment. target is the FIFO/RR projection.
Equal-priority donor replacement may be invisible. Wake marks TASK_RUNNING,
not necessarily a sleep or a context switch. Switch marks selection before
context_switch. Only the 57Q record supplies the post-acquisition timestamp.
Tracepoints carry no lock address. Row attribution denotes a trial window,
not proof of a particular queue operation. CPU2 or CPU5 FIFO50 is a service candidate.
Fast monotonic samples can regress. Retain all observations and flag ambiguity.
Never pool these instrumented traces with the formal timing population.
"""
import argparse
from collections import Counter, defaultdict, namedtuple
import csv
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from general_check import replay, stats
from verify_version import EXTENDED, digest, check

Event = namedtuple('Event', 'cpu slot row ns kind pid peer caller dest state preempt old normal other target')
TYPES = {1:'pi_before_write', 2:'switch_selection', 3:'wake_runnable', 4:'empty_top_recheck', 5:'reader_count_check', 6:'single_key_update'}
ROLES = ('L0', 'L1', 'X', 'M0', 'M1', 'H')


def parse(serial, count, actors, hcpu):
    lines = [line[line.index('P63'):] for line in serial.splitlines()
             if 'P63CAL' in line or 'P63EV' in line]
    check(len(lines) >= 20, 'no complete diagnostic frame')
    flags = Counter()
    cal = []
    for j, line in enumerate(lines[:12]):
        tag, phase, cpu, a, b, c = line.split()
        check(tag == 'P63CAL' and (int(phase),int(cpu)) == divmod(j,6), 'calibration order')
        a,b,c = map(int,(a,b,c))
        cal.append(dict(cpu=int(cpu), phase=int(phase), before=a, fast=b, after=c))
        if not 0 < a <= b <= c:
            flags['calibration_outside_bracket'] += 1
    check(lines[12] == f'P63EVBEGIN 1 {count} 6 2048' and lines[-1] == 'P63EVEND 0',
          'header, unexpected CPU or missing trailer')
    assigned = dict(zip(actors, (1,2,4,1,2,hcpu)))
    events = defaultdict(list)
    totals = []
    lost = []
    prev = slot = 0
    for line in lines[13:-1]:
        pieces = line.split()
        cpu = len(totals)
        check(cpu < 6, 'unexpected seventh stream')
        if pieces[0] == 'P63EVCPU':
            which, kept, dropped = map(int, pieces[1:])
            check(which == cpu and slot == kept <= 2048 and dropped >= 0 and
                  (not dropped or kept == 2048), 'per-CPU slot count')
            totals.append(kept)
            lost.append(dropped)
            prev = slot = 0
            continue
        check(pieces[0] == 'P63EV' and len(pieces) == 16, 'malformed event')
        e = Event(*map(int,pieces[1:]))
        check((e.cpu, e.slot) == (cpu,slot) and 1 <= e.row <= count and
              e.kind in TYPES and 0 <= e.dest < 6 and e.preempt in (0,1), 'event identity')
        check(min(e.pid,e.peer,e.caller,e.state) >= 0 and e.ns > 0, 'negative field')
        if e.ns < prev:
            flags['slot_timestamp_inversion'] += 1
        if not cal[cpu]['after'] <= e.ns <= cal[6+cpu]['before']:
            flags['sample_outside_calibration'] += 1
        if e.pid in assigned:
            check(e.dest == assigned[e.pid], 'worker target CPU')
        if e.kind == 2:
            check(e.caller == e.pid and e.cpu == e.dest and e.target == -1, 'switch')
            if e.peer in assigned:
                check(e.cpu == assigned[e.peer], 'switch peer CPU')
        elif e.kind == 6:
            check(e.caller == e.pid and e.cpu == e.dest and not e.state and e.peer
                  and not e.preempt and e.target == -1, 'single key update')
        elif e.kind == 5:
            check(e.caller == e.pid and e.cpu == e.dest and e.state in (0, 1, 2) and e.peer == 0
                  and not e.preempt and e.target == -1, 'count recheck')
        elif e.kind == 4:
            check(e.caller == e.pid and e.cpu == e.dest and e.state in (0, 1)
                  and not e.preempt and e.target == -1, 'top recheck')
        else:
            check(not e.preempt and not e.state, 'unexpected switch fields')
            if e.kind == 3:
                check(e.peer == 0 and e.other == e.target == -1, 'wake')
            else:
                check(e.target == (min(e.normal,e.other) if e.peer else e.normal), 'PI projection')
        events[e.row].append(e)
        prev = e.ns
        slot += 1
    check(len(totals) == 6, 'missing stream')
    if sum(lost):
        flags['buffer_overflow'] = sum(lost)
    return events, dict(kept=totals, lost=lost, calibration=cal), flags


def links(events, pid, lo, hi):
    """Only match a wake to the next selection with no intervening switch-out."""
    pending = None
    deltas = []
    for e in events:
        if not lo <= e.ns <= hi:
            continue
        if e.kind == 3 and e.pid == pid:
            pending = e.ns
        if e.kind == 2 and e.pid == pid:
            pending = None
        if e.kind == 2 and e.peer == pid and pending is not None:
            deltas.append(e.ns-pending)
            pending = None
    return deltas


def request(x, row, stream, actors, warm, flags):
    a,g = x[3:5]
    h = actors[5]
    result = dict(row=row, id=x[0], loops=x[1], seq=x[2], warm=int(x[2]<warm),
                  H_object=hex(x[7]), H_attempt=a, H_got=g, H_wait_ns=g-a, events=len(stream),
                  H_nvcsw=x[54], H_nivcsw=x[55], H_run_delay_ns=x[56])
    during = [e for e in stream if a <= e.ns <= g]
    selected = [e.ns for e in during if e.kind==2 and e.peer==h]
    wakes = [e.ns for e in during if e.kind==3 and e.pid==h]
    outs = [e.ns for e in during if e.kind==2 and e.pid==h]
    delays = links(stream,h,a,g)
    result.update(H_wakes=len(wakes), H_selected=len(selected), H_out=len(outs),
                  H_wake_select_pairs=len(delays), H_last_wake_to_selection_ns=delays[-1] if delays else None,
                  H_last_selection_to_got_ns=g-selected[-1] if selected else None)
    observations = [e.state for e in during if e.kind == 5 and e.pid == h]
    result.update(count_polled=sum(point != 2 for point in observations),
                  count_zero=observations.count(1), count_published=observations.count(2))
    if not stream:
        flags['empty_trial'] += 1
    if len(outs) != len(selected):
        flags['H_window_switch_imbalance'] += 1
    if len(outs) > x[54]+x[55]:
        flags['H_more_switches_than_57Q'] += 1
    for j,role in enumerate(ROLES[:3]):
        pid = actors[j]
        active = bool(x[40+j] if j < 2 else x[50])
        lo = x[8+8*j] if j<2 else x[24]
        finish = x[11+8*j] if j<2 else x[26]
        baseline = 89 if j<2 else 79
        pi = [e for e in stream if e.kind==1 and e.pid==pid]
        boosts = [e for e in pi if e.target < e.old]
        returns = [e for e in pi if e.target==baseline and e.old<baseline]
        if pi and not active:
            flags['PI_on_unused_role'] += 1
        if active and bool(boosts) != bool(returns):
            flags['unmatched_PI_direction'] += 1
        snapshot = x[13+8*j] if j<2 else x[28]
        if active and snapshot < baseline and not boosts:
            flags['boost_snapshot_without_PI_event'] += 1
        if active and pi and (pi[0].old != baseline or pi[-1].target != baseline or
                              any(u.target != v.old for u,v in zip(pi,pi[1:]))):
            flags['PI_sequence_discontinuous'] += 1
        wake_pairs = links(stream,pid,lo,finish) if active else []
        first = next((e for e in boosts if e.ns>=a),None)
        sel = next((e for e in stream if first and e.kind==2 and e.peer==pid
                    and first.ns <= e.ns <= finish and e.other==first.target),None)
        rechecks = [e for e in stream if e.kind==4 and e.pid==pid]
        result.update({role+'_'+k:v for k,v in dict(
            empty_rechecks=len(rechecks), top_restored=sum(e.state for e in rechecks),
            active=int(active), pi_events=len(pi), boost_events=len(boosts), restores=len(returns),
            wake_select_pairs=len(wake_pairs),
            last_wake_to_selection_ns=wake_pairs[-1] if wake_pairs else None,
            snapshot=snapshot, restored_snapshot=x[14+8*j] if j<2 else x[52],
            first_boost_ns=boosts[0].ns if boosts else None,
            first_donor_pid=boosts[0].peer if boosts else None,
            first_target=boosts[0].target if boosts else None,
            last_restore_ns=returns[-1].ns if returns else None,
            H_attempt_to_next_boost_ns=first.ns-a if first else None,
            boost_to_matching_selection_ns=sel.ns-first.ns if sel else None,
            selections_during_role=sum(e.kind==2 and e.peer==pid and lo<=e.ns<=finish for e in stream)
        ).items()})
    return result


def analyze(boot):
    record = replay(boot)
    check(record['stride']==456, 'expected 57Q')
    actors = record['actors']
    labels = dict(zip(actors,ROLES))
    cfg = record['config']
    serial = (boot/'serial.log').read_bytes()
    data = (boot/'rows.bin').read_bytes()
    check(digest(serial)==record['sha256']['serial.log'] and
          digest(data)==record['sha256']['rows.bin'], 'capture changed')
    streams, framing, flags = parse(serial.decode('ascii'),len(data)//456,actors,cfg['hcpu'])
    requests = []
    output = []
    groups = defaultdict(list)
    for row,x in enumerate(EXTENDED.iter_unpack(data),1):
        stream = sorted(streams[row], key=lambda e:(e.ns,e.cpu,e.slot))
        r = request(x,row,stream,actors,cfg['warm'],flags)
        requests.append(r)
        if not r['warm']:
            groups[x[:2]].append(r)
        for e in stream:
            role = labels.get(e.pid,'other')
            if role == 'other' and e.dest==cfg.get('service_cpu') and e.normal==49:
                role = f'cpu{e.dest}_prio49_candidate'
            output.append(dict(id=x[0],loops=x[1],seq=x[2],warm=r['warm'],**e._asdict(),
                               event=TYPES[e.kind], actor=role, peer_role=labels.get(e.peer,'other'),
                               caller_role=labels.get(e.caller,'other'), from_H_attempt_ns=e.ns-x[3]))
    check(len(output)==sum(framing['kept']), 'export count')
    stages = []
    for (i,l), rows in groups.items():
        def dist(k):
            return stats([r[k] for r in rows if r[k] is not None])
        measures = ('H_wait_ns','H_last_wake_to_selection_ns','H_last_selection_to_got_ns',
                    'H_run_delay_ns') + tuple(role+'_'+k for role in ROLES[:3]
                    for k in ('H_attempt_to_next_boost_ns','boost_to_matching_selection_ns','last_wake_to_selection_ns'))
        stages.append(dict(id=i, loops=l, measured=len(rows),
            requests_with={k:sum(bool(r[k]) for r in rows) for k in (
                'H_wakes','H_selected','H_wake_select_pairs','L0_boost_events','L1_boost_events',
                'X_boost_events','L0_restores','L1_restores','X_restores')},
            distributions={k:dist(k) for k in measures}))
    summary = dict(scope=__doc__, formal_timing_eligible=False, path=str(boot),
                   config=cfg, actors=labels, inputs=record['inputs'], sha256=record['sha256'],
                   rows_ok=record['rows_ok'], clock_floor_ns=record['F_ns'],
                   all_clock_ok=record['all_clock_ok'], boot_flags=record['flags'],
                   row_flags=[dict(id=s['id'],loops=s['loops'],bad_seq=s['bad_seq'])
                              for s in record['stages'] if s['flags']],
                   diagnostics=framing, event_flags=flags,
                   no_detected_loss_or_inversion=not flags and record['rows_ok'],
                   events_by_type=Counter(e['event'] for e in output), stages=stages)
    return summary, output, requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('boot', type=Path)
    parser.add_argument('dest', type=Path)
    args = parser.parse_args()
    summary, events, requests = analyze(args.boot)
    args.dest.mkdir(exist_ok=True, parents=True)
    for name, rows in [('events',events),('requests',requests)]:
        with (args.dest/(name+'.csv')).open('w', newline='') as f:
            if rows:
                writer = csv.DictWriter(f,fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    (args.dest/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({k:summary[k] for k in ('rows_ok','all_clock_ok','event_flags',
                     'events_by_type','formal_timing_eligible')}))
    if not summary['no_detected_loss_or_inversion']:
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
