# SPDX-License-Identifier: MIT
"""Validate complete normal-execution diagnostics; never treat partial logs as passes."""
from pathlib import Path
import csv
import math
import re
import sys

ERRORS = re.compile(r'BUG:|WARNING:|Kernel panic|Oops:|Call Trace:|scheduling while atomic|soft lockup')
BRIDGE_KEYS = [(j,m,r,29 if m==4 else 49,98 if m in (1,3) else 49)
               for j in range(64) for m in range(5) for r in range(8)]
STORM_ROUNDS = 12000


def need(ok, x):
    if not ok:
        raise ValueError(x)


def serial_lines(s, label):
    lines = s.splitlines()
    need(lines.count('GUEST_DONE') == 1 and not ERRORS.search(s), label)
    return lines


def read(p):
    # Retain the public reader used by the r4 timing audit.
    s = p.read_text(errors='replace')
    serial_lines(s, p)
    return s


def records(s, prefix, label):
    lines = serial_lines(s, label)
    terminal = lines.index('GUEST_DONE')
    marked = [(i,line) for i,line in enumerate(lines) if line.startswith(prefix+' ')]
    need(marked and marked[-1][0] < terminal, (label, prefix, 'completion order'))
    return [line for _,line in marked]


def q(a, x=99):
    return sorted(a)[math.ceil(x*len(a)/100)-1]


def out(p, header, rows):
    with p.open('w') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(header.split())
        w.writerows(rows)


def validate_bridge(s, arm, boot, label='<bridge log>'):
    marked = records(s, 'BRIDGE', label)
    need(len(marked) == len(BRIDGE_KEYS)+1 and marked[-1] == 'BRIDGE PASS', label)
    a = [list(map(int,z.split()[1:])) for z in marked[:-1]]
    need(all(len(z)==9 for z in a) and [tuple(z[:5]) for z in a]==BRIDGE_KEYS, label)
    need(all(0<=z[5]<=16 and z[6]>=z[4] and z[7]>=0 and
             (z[6]>z[4])==(z[7]>0) and z[8]>0 and
             (z[3]==z[4] or z[5]>0) and (z[7]==0 or z[5]>0) for z in a), label)
    # Each reader in one trial reports the same observed transition window.
    need(all(len({z[8] for z in a[k:k+8]})==1 for k in range(0,len(a),8)), label)
    rows=[]
    for m in range(5):
        sub=[z for z in a if z[1]==m]
        over=[z[7] for z in sub if z[6]>z[4]]
        wall=[z[8] for z in sub if z[2]==0]
        # Retain the historical G2 comparison; every other arm is a candidate.
        if arm!='G2':
            need(not over, (label,arm,m,len(over)))
        elif m!=3:
            need(len(over)>0, (label,arm,m,'historical comparison not witnessed'))
        rows.append([arm,boot,m,len(sub),len(over),q(over,50) if over else 0,
                     max(over or [0]),q(wall,50),q(wall)])
    return rows


def storm_plan():
    # Replicate only the protocol's declared u32 seed and participant order.
    state=630324
    for epoch in range(1,STORM_ROUNDS+1):
        state=(state^(state<<13)) & 0xffffffff
        state^=state>>17
        state=(state^(state<<5)) & 0xffffffff
        first=state%3
        second=(first+1+((state>>8)&1))%3
        yield epoch,first,second,3-first-second


def validate_storm(s, arm, label='<storm log>'):
    marked = records(s, 'STORM', label)
    end = re.fullmatch(r'STORM END rounds=(\d+) dips=(\d+)', marked[-1])
    need(len(marked)==STORM_ROUNDS+1 and end is not None, label)
    rounds, reported_dips = map(int,end.groups())
    need(rounds==STORM_ROUNDS, label)
    dips=0
    for expected,line in zip(storm_plan(),marked[:-1]):
        seq=expected[0]
        row=list(map(int,line.split()[1:]))
        need(len(row)==6, (label,seq))
        epoch,first,second,keep,count,bad=row
        need(tuple(row[:4])==expected and 0<=bad<=count,
             (label,seq,'participant plan or counters'))
        # The fixture starts at the strongest of three donors. If a weaker
        # donor remains, reaching its asserted priority requires a writeback
        # inside the armed window. Do not impose a count when it is unchanged.
        need(keep==2 or count>0, (label,seq,'missing transition witness'))
        dips+=bool(bad)
    need(dips==reported_dips, (label,'inconsistent summary'))
    if arm!='G2':
        need(not dips, (label,arm,dips))
    return rounds,dips


def bridge_log(p, arm, boot):
    return validate_bridge(p.read_text(errors='replace'), arm, boot, p)


def storm_log(p, arm):
    return validate_storm(p.read_text(errors='replace'), arm, p)


def bridge(path, arms):
    rows=[]
    for arm in arms:
        for i in range(3):
            rows.extend(bridge_log(path/f'{arm}-{i}.log',arm,i))
    out(path.parents[1]/'derived/transfer.csv',
        'arm boot mode reader_windows below_remaining dip_p50_ns dip_max_ns transition_p50_ns transition_p99_ns',rows)


if __name__=='__main__':
    bridge(Path(sys.argv[1]),sys.argv[2:])
