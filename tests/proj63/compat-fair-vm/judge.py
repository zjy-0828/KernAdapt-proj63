"""Parse guest serials into per-writer wait distributions and queue observations."""
import csv
import math
import re
from collections import Counter

MODES = {
    "native": (0, 0, 0, 0, 0, 1),
    "rt": (1, 0, 0, 0, 0, 1),
    "lean": (0, 1, 1, 1, 1, 0),
    "control": (0, 1, 1, 1, 0, 1),
    "debug": (0, 1, 1, 1, 1, 1),
}
CASES = ("queue_equal", "queue_mixed", "load_equal", "load_mixed")
CFG = ("PREEMPT_RT", "PROJ63_MUTEX_PI", "PROJ63_RWSEM_PI", "PROJ63_RWLOCK_PI", "PROJ63_READER_GROUP_PI", "PROVE_LOCKING")

def ensure(condition, message):
    if not condition:
        raise ValueError(message)

def rows(serial, tag):
    return [dict(field.split("=", 1) for field in line.split())
            for line in re.findall(r"\bP63FAIR_" + tag + r" ([^\r\n]+)", serial)]

def only(values):
    ensure(len(values) == 1, "missing or duplicate record")
    return values[0]

def percentile(values, q):
    return sorted(values)[math.ceil(q * len(values)) - 1]

def audit(serial, config, mode, fair):
    signatures = MODES[mode]
    lines = set(config.splitlines())
    ensure(tuple(int(f"CONFIG_{sym}=y" in lines) for sym in CFG) == signatures, "actual .config")
    ensure("CONFIG_NR_CPUS=4" in lines and "CONFIG_SMP=y" in lines, "guest CPU configuration")
    ensure(not re.search(r"Kernel panic|BUG:|WARNING: CPU:|DEBUG_LOCKS_WARN_ON|possible (?:circular locking dependency|recursive locking)|turning off the locking correctness validator|soft lockup|rcu: .*detected stalls|sleeping function called", serial, re.I), "kernel diagnostic")
    match = only(re.findall(r"P63COMPAT mutex=(\d+) rwsem=(\d+) thread_rwlock=(\d+) rt=(\d+) mpi=(\d+) spi=(\d+) tpi=(\d+) gpi=(\d+) prove=(\d+) cpus=(\d+) readers_per_test=2 PASS", serial))
    target = (768, 384, 0 if mode == "rt" else 384, *signatures, 4)
    ensure(tuple(map(int, match)) == target, "mutex/rwsem/thread-rwlock/probes")
    for marker in ("P63_GUEST release=6.18.0 online=0-3", "P63_POWEROFF", "reboot: Power down"):
        ensure(serial.count(marker) == 1, marker)
    if not fair:
        ensure("P63FAIR_BEGIN " not in serial, "unexpected fairness run")
        return [], [], []
    start = only(rows(serial, "BEGIN"))
    ensure(int(start["gpi"]) == signatures[4] and int(start["cpu"]) == 0 and serial.count("P63FAIR_END") == 1, "fairness protocol")
    counts, queues, readers = [], [], []
    groups = {tag: rows(serial, tag) for tag in ("ACT", "COUNT", "WINDOW", "SAMPLE", "MID", "READS", "QUEUE", "WIN", "CLEAN")}
    ensure([r["case"] for r in groups["CLEAN"]] == list(CASES), "case coverage")
    for name in CASES:
        g = {tag: [r for r in data if r["case"] == name] for tag, data in groups.items()}
        load = name.startswith("load")
        mixed = name.endswith("mixed")
        ids = range(6 if load else 3)
        actors = {int(r["id"]): r for r in g["ACT"]}
        ensure(len(g["ACT"]) == len(actors) == len(ids) and set(actors) == set(ids), "actor inventory")
        ensure(len({actors[i]["tid"] for i in ids}) == len(ids), "actor identities")
        for i in ids:
            pri = (45 if i >= 3 else ((20+25*i if mixed else 45) if load else (70 if mixed and i else 35)))
            ensure((int(actors[i]["fifo"]), int(actors[i]["cpu"])) == (pri, 1+i%3), "actor assignment")
        clean = only(g["CLEAN"])
        ensure(all(int(clean[k]) == 0 for k in ("admission","slots","rwsem","readers","writers")) and clean["lockdep"] == "1" and int(clean["peak"]) == (3 if load else 0), "drain/lockdep")
        totals = {int(r["id"]): r for r in g["COUNT"]}
        ensure(set(totals) == set(ids) and len(g["COUNT"]) == len(ids), "accounting")
        window = only(g["WINDOW"]) if load else None
        if load:
            begin, mid, cut, drain = [int(window[k]) for k in ("begin","mid","cut","drain")]
            ensure(begin < mid < cut <= drain and (cut-begin) >= 890_000_000, "pressure window")
            for i in range(3,6):
                m = int(only([r for r in g["MID"] if int(r["id"]) == i])["entered"])
                t = totals[i]
                halves = only([r for r in g["READS"] if int(r["id"])==i])
                ensure(int(halves["first"])>0 and int(halves["second"])>0 and sum(int(halves[k]) for k in ("first","second","drain"))==int(t["completed"]), "reader acquisition timestamps across both halves")
                ensure(0 <= m <= int(t["completed"]) and begin <= int(t["first_read"]) <= mid <= int(t["last_read"]) <= drain, "sustained reader progress")
                readers.append(dict(case=name, reader=i, fifo=actors[i]["fifo"], first_half=int(halves["first"]), second_half=int(halves["second"]), drain=int(halves["drain"]), completed=int(t["completed"]), full_retries=int(t["retries"])))
        else:
            events = g["WIN"]
            sequence = [int(r["id"]) for r in events]
            limits = [1, 4 if mixed else 1, 4 if mixed else 1]
            ensure(Counter(sequence) == Counter({i:n for i,n in enumerate(limits)}), "winner counts")
            ensure([int(r["step"]) for r in events] == list(range(sum(limits))), "winner sequence")
            timed = sorted((int(r["acquire"]),int(r["id"])) for r in g["SAMPLE"])
            ensure([i for _,i in timed]==sequence and len({t for t,_ in timed})==len(timed), "independent acquisition timeline")
            done = Counter()
            expected = [(-1,i,int(start["controller"])) for i in range(3)]
            for j, win in enumerate(sequence):
                tid = int(actors[win]["tid"])
                ensure(int(events[j]["tid"]) == tid, "holder identity")
                expected.extend((j,i,tid) for i in range(3) if i != win and done[i]<limits[i])
                done[win] += 1
            observed = []
            addresses = set()
            for r in g["QUEUE"]:
                i = int(r["waiter"])
                ensure(r["tid"] == actors[i]["tid"] and int(r["state"])==2 and r["address"]==r["blocker"] and int(r["address"],16)>0, "blocked on admission")
                ensure(int(r["cpu"])==1+i and int(r["base"])==99-int(actors[i]["fifo"]) and int(r["policy"])==1, "observed scheduler identity")
                addresses.add(r["address"])
                observed.append((int(r["step"]),i,int(r["holder"])))
            ensure(observed == expected and len(addresses)==1, "wait set/real owner")
            queues.append(dict(case=name, order="-".join(map(str,sequence)), early_bypasses=sequence.index(0), initial_waiters=3, blocked_snapshots=len(observed)))
        for i in range(3):
            s = [r for r in g["SAMPLE"] if int(r["id"]) == i]
            n = int(totals[i]["completed"])
            ensure(len(s) == n and n > 0 and [int(r["seq"]) for r in s] == list(range(n)), "writer request/completion pairing")
            req = [int(r["request"]) for r in s]
            acq = [int(r["acquire"]) for r in s]
            rel = [int(r["release"]) for r in s]
            ensure(all(0 < x <= y <= z for x,y,z in zip(req,acq,rel)) and all(x<=y for x,y in zip(rel,req[1:])), "writer times")
            if load:
                ensure(begin <= req[0] and rel[-1] <= drain, "samples within lifecycle")
            cutoff = cut if load else max(rel)
            waiting = [y-x for x,y in zip(req,acq)]
            counts.append(dict(case=name, writer=i, fifo=actors[i]["fifo"], requests=n, completed=n, acquired_first_half=(sum(begin<=y<mid for y in acq) if load else ""), acquired_second_half=(sum(mid<=y<cut for y in acq) if load else ""), acquired_after_cut=sum(y>cutoff for y in acq), requested_by_cut=sum(x<=cutoff for x in req), acquired_by_cut=sum(y<=cutoff for y in acq), completed_by_cut=sum(z<=cutoff for z in rel), wait_median_ns=percentile(waiting,.5), wait_p95_ns=percentile(waiting,.95), wait_p99_ns=percentile(waiting,.99), wait_max_ns=max(waiting), waits_over_50ms=sum(t>50_000_000 for t in waiting), watchdog_timeouts=0))
    return counts, queues, readers

def write_csv(path, items):
    if not items:
        return
    with path.open("w", newline="") as f:
        w=csv.DictWriter(f,fieldnames=items[0])
        w.writeheader()
        w.writerows(items)
