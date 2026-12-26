# SPDX-License-Identifier: MIT
"""Strict, offline verification of the fixed scoped direct/throughput cohort."""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path

IDS = (1, 2, 3, 11, 12, 18, 20)
LOADS = (1600000, 4800000)
MED = 12000000
SCENES = tuple((i,LOADS[0] if i in (3,18) else LOADS[1]) for i in IDS)
MED_WORK = {1:MED,3:4000000,11:MED,12:MED,20:MED}
N, WARM = 1024, 256
MASK = sum(1 << i for i in IDS)
ARGS = f'idle=poll p63.mask={MASK:#x} p63.n={N} p63.warm={WARM} p63.short={LOADS[0]} p63.long={LOADS[1]} p63.med={MED} kunit.enable=0'
ARMS = ('N', 'Q', 'G', 'G', 'Q', 'N')
BAD = re.compile(r'(?im)\b(?:BUG:|WARNING:|kernel panic|Oops:|KASAN:|KCSAN:|UBSAN:|general protection fault|sleeping function called from invalid context|soft lockup|hard LOCKUP|possible circular locking dependency|INFO: task .* blocked for more than|rcu[^\n]*stall|P63 timeout|P63 .* failed)')
RATES = [(k, rd, rep) for k in range(3) for rd in range(1 + (k != 0)) for rep in range(3)]


def need(ok, why):
    if not ok:
        raise ValueError(why)


def rows(lines, tag, cols):
    result = []
    for line in lines:
        if line.startswith(tag + ' '):
            f = line.split()[1:]
            need(len(f) == cols and all(re.fullmatch(r'[0-9]+', x) for x in f), ('malformed record', line))
            result.append(tuple(map(int, f)))
    return result


def quant(values, percentile):
    values = sorted(values)
    return values[math.ceil(len(values) * percentile / 100) - 1]


def burn(count):
    # Affine composition mod 2^32; independently reproduces fixed work sum.
    a, b, x, y = 1664525, 1013904223, 1, 0
    mask = (1 << 32) - 1
    while count:
        if count & 1:
            x, y = (a * x) & mask, (a * y + b) & mask
        a, b = (a * a) & mask, (b * (a + 1)) & mask
        count >>= 1
    return (x + y) & mask


def inspect(arm, path):
    rawb = Path(path).read_bytes()
    serial = hashlib.sha256(rawb).hexdigest()
    result = dict(arm=arm, serial_sha256=serial, file=str(path), structural=False, status='HOLD')
    try:
        raw = rawb.decode('utf-8', errors='strict')
        lines = raw.splitlines()
        need(not BAD.search(raw), ('kernel/test error', BAD.search(raw).group(0) if BAD.search(raw) else None))
        need(lines.count('P63LAT PASS') == 1 and lines.count('GUEST_DONE') == 1 and lines.index('P63LAT PASS') < lines.index('GUEST_DONE'), 'missing/duplicate/out-of-order completion marker')
        need('Switched to clocksource kvm-clock' in raw, 'no KVM clock witness')
        pi = '00000' if arm == 'N' else '11111'
        tag = 4 if arm == 'G' else 0
        heads = [l for l in lines if l.startswith('P63BEGIN ')]
        need(heads == [f'P63BEGIN n={N} u=10000 warm={WARM} mask={MASK:x} short={LOADS[0]} long={LOADS[1]} med={MED} pi={pi}'], ('fixed workload/config identity', heads))
        actors = []
        for l in lines:
            if l.startswith('P63ACT '):
                m = re.fullmatch(r'P63ACT role=(\d+) pid=(\d+) cpu=(\d+) fifo=(\d+)', l)
                need(m, ('actor', l)); actors.append(tuple(map(int, m.groups())))
        need([(i,c,f) for i,_,c,f in actors] == [(0,1,10),(1,2,10),(2,4,20),(3,1,40),(4,2,40),(5,3,80)] and len({a[1] for a in actors}) == 6, 'role/affinity/FIFO witnesses')
        done = []
        for l in lines:
            if l.startswith('P63DONE '):
                m = re.fullmatch(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)', l)
                need(m, ('population', l)); done.append(tuple(map(int, m.groups())))
        need(done == [(i,l,(j+1)*(N+WARM)) for j,(i,l) in enumerate(SCENES)], 'population markers')
        probes = []
        for l in lines:
            if l.startswith('P63CLOCK '):
                m = re.fullmatch(r'P63CLOCK phase=(\d+) cpu=(\d+) cs=(\d+) seq=(\d+) set=(\d+) hres=(\d+) min=(\d+) max=(\d+) bad=(\d+) change=(\d+)', l)
                need(m, ('clock', l)); probes.append(tuple(map(int, m.groups())))
        need([(r[0],r[1]) for r in probes] == [(p,c) for p in range(2) for c in range(6)], 'clock probe placement')
        clockrows = [l.split() for l in lines if l.startswith('P63D ')]
        need(len(clockrows) == 192, 'clock raw population')
        for j, r in enumerate(probes):
            part = clockrows[j*16:j*16+16]
            need(all(len(t) == 5 and t[1:4] == [str(r[0]),str(r[1]),str(k*32)] for k,t in enumerate(part)), 'clock raw labels')
            pairs = [list(map(int,t[4].split(','))) for t in part]
            need(all(len(p)==32 and all(x>0 for x in p) for p in pairs), 'invalid clock delta')
            x = [q for p in pairs for q in p]
            need(len(x)==512 and (min(x),max(x)) == (r[6],r[7]), 'clock checksum')
        stable = len({r[2:5] for r in probes}) == 1 and all(r[2]==5 and r[5]==1 and r[8]==r[9]==0 for r in probes)
        floor = max(r[7] for r in probes)
        throttle = 'RT throttling activated' in raw
        waits = rows(lines,'P63WAIT',26)
        work = rows(lines,'P63WORK',5)
        extras = rows(lines,'P63X',15)
        keys = [(i,l,j) for i,l in SCENES for j in range(N+WARM)]
        need([r[:4] for r in waits] == [(tag,*k) for k in keys], 'direct request key/population mismatch')
        need([r[:3] for r in work] == keys, 'fixed-work record key/population mismatch')
        need([r[:3] for r in extras] == keys, 'X record key/population mismatch')
        groups = {k:[] for k in SCENES}
        checksums = {n:burn(n) for n in (*LOADS,MED,4000000)}
        for r,w,z in zip(waits,work,extras):
            _,i,l,j,attempt,got,wait,hdone = r[:8]
            med0 = i in MED_WORK; med1 = i in (12,20)
            dual = i in (12,20); extra = i in (2,3,18)
            need(0 < attempt < got <= hdone and got-attempt == wait, ('raw attempt/GOT', i,l,j))
            for k in range(2):
                held,start,end,released,prio,restored,summ = r[8+7*k:15+7*k]
                if k == 0 or dual:
                    need(0 < held <= attempt <= start <= end <= got and end <= released and 0<=prio<140 and restored==89 and summ==checksums[l], ('holder work/release/priority', i,l,j,k))
                else:
                    need((held,start,end,released,prio,restored,summ)==(0,)*7, ('unexpected second holder',i,l,j))
                ms,me = r[22+2*k:24+2*k]
                if (med0,med1)[k]:
                    need(attempt <= ms < me and w[3+k]==checksums[MED_WORK[i]], ('medium fixed work',i,l,j,k))
                else:
                    need((ms,me,w[3+k])==(0,0,0), ('unexpected medium work',i,l,j,k))
            xt,xg,xd,xc,xp,xr,xsum,hobj,o0,o1,xobj,xpid=z[3:]
            need(hobj>0 and o0>0 and (o0!=hobj if i==3 else o0==hobj) and o1==(hobj if dual else 0), ('lock identity/chain witness',i,l,j))
            if extra:
                need(0<xt<=attempt<=xg<=xd and xc==4 and 0<=xp<140 and xr==79 and xsum==checksums[l] and xobj==o0 and xpid==actors[2][1], ('independent earlier X work/restore',i,l,j))
            else:
                need((xt,xg,xd,xc,xp,xr,xsum,xobj,xpid)==(0,)*9, ('unexpected X',i,l,j))
            if j>=WARM:
                groups[i,l].append(wait)
        cells = []
        for i,l in groups:
            v = groups[i,l]
            need(len(v)==N, 'measured count')
            cells.append(dict(id=i,loops=l,n=N,min_ns=min(v),p50_ns=quant(v,50),p95_ns=quant(v,95),p99_ns=quant(v,99),max_ns=max(v),clock_pass=stable and not throttle and min(v)//100>floor, historical=i!=20))
        rates = rows(lines,'P63RATE',7)
        need([r[:5] for r in rates] == [(tag,*x,100000) for x in RATES], 'throughput key/population mismatch')
        throughput=[]
        for _,k,rd,rep,ops,t0,t1 in rates:
            need(t1>t0>0, 'throughput raw interval')
            dt=t1-t0
            throughput.append(dict(family=k,read=rd,rep=rep,operations=ops,begin_ns=t0,end_ns=t1,elapsed_ns=dt,ops_per_sec=ops*1e9/dt,clock_pass=stable and not throttle and dt//100>floor))
        passed=all(x['clock_pass'] for x in cells+throughput)
        result.update(structural=True, status='PASS' if passed else 'HOLD', clock_stable=stable, clock_floor_max_ns=floor, rt_throttled=throttle, raw_direct=len(waits), measured_direct=sum(x['n'] for x in cells), cells=cells, throughput=throughput)
    except (ValueError, IndexError, UnicodeDecodeError) as e:
        result['error']=str(e)
    return result


def repeat(a,b):
    return (max(a,b)-min(a,b))/min(a,b)*100 if min(a,b)>0 else float('inf')


def cohort(paths):
    need(len(paths)==6,'need six serial logs in frozen order N Q G G Q N')
    runs=[inspect(a,p) for a,p in zip(ARMS,paths)]
    result=dict(status='HOLD',plan=dict(arms=ARMS,params=ARGS,ids=IDS,scenes=SCENES,loads=LOADS,medium_work=MED_WORK,measured=N,warm=WARM,repeat_percent=5,clock_rule='stable KVM; no RT throttle; min measured interval // 100 > max adjacent clock pair'),runs=runs)
    if not all(x['structural'] for x in runs) or len({x['serial_sha256'] for x in runs})!=6:
        result['error']='incomplete/invalid/reused serial evidence'; return result
    direct=[]; throughput=[]; paired=[]
    for arm in ('N','Q','G'):
        a,b=[r for r in runs if r['arm']==arm]
        for x,y in zip(a['cells'],b['cells']):
            p50=repeat(x['p50_ns'],y['p50_ns']);p99=repeat(x['p99_ns'],y['p99_ns'])
            direct.append(dict(arm=arm,id=x['id'],loops=x['loops'],historical=x['historical'],p50_gap_percent=p50,p99_gap_percent=p99,passed=x['clock_pass'] and y['clock_pass'] and p50<=5 and p99<=5))
        for k,rd,_ in RATES[::3]:
            av=[x['ops_per_sec'] for x in a['throughput'] if (x['family'],x['read'])==(k,rd)]
            bv=[x['ops_per_sec'] for x in b['throughput'] if (x['family'],x['read'])==(k,rd)]
            am=sorted(av)[1];bm=sorted(bv)[1];gap=repeat(am,bm)
            throughput.append(dict(arm=arm,family=k,read=rd,boot_median_ops_per_sec=[am,bm],gap_percent=gap,passed=gap<=5 and all(x['clock_pass'] for r in (a,b) for x in r['throughput'] if (x['family'],x['read'])==(k,rd))))
    # Per-cell ratios only; no pooling requests as independent boots.
    for block, rs in enumerate((runs[:3],runs[3:]),1):
        m={r['arm']:r for r in rs}
        for n,q,g in zip(m['N']['cells'],m['Q']['cells'],m['G']['cells']):
            paired.append(dict(block=block,id=q['id'],loops=q['loops'],group_over_q_p50=g['p50_ns']/q['p50_ns'],group_over_q_p99=g['p99_ns']/q['p99_ns'],group_over_n_p50=g['p50_ns']/n['p50_ns'],group_over_n_p99=g['p99_ns']/n['p99_ns'],status='descriptive_only'))
    passed=all(r['status']=='PASS' for r in runs) and all(r['passed'] for r in direct+throughput)
    result.update(status='PASS' if passed else 'HOLD',direct_repeat=direct,throughput_repeat=throughput,paired_descriptive=paired,interpretation='Reversed-order screening; Q stays in middle. Current common idle=poll, no FIFO50 service, not equivalent to old N/F/L cohorts. Original showcase selected long fixed work (IDs1/2/11/12 4.8m; IDs3/18 1.6m); ID3 chain includes M0 4m; ID20 additional dual-reader+medium. N ordinary mutex/rwsem/raw spin; Q/G explicit task-context RW APIs, no transparent rwlock_t claim.')
    return result


def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('inspect');a.add_argument('arm',choices=('N','Q','G'));a.add_argument('serial')
    c=sub.add_parser('cohort');c.add_argument('serial',nargs=6)
    sub.add_parser('params')
    x=p.parse_args()
    if x.command=='params':print(ARGS);return 0
    result=inspect(x.arm,x.serial) if x.command=='inspect' else cohort(x.serial)
    print(json.dumps(result,indent=2,allow_nan=False))
    return 0 if result['status']=='PASS' else 1


if __name__=='__main__':
    raise SystemExit(main())
