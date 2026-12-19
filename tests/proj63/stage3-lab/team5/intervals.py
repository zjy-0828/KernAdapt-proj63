#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Supplement team6's identity, full serial and QMP audit with interval details."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from statistics import median


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def summarize(folder, live=None):
    def read(name):
        return json.loads((folder/name).read_text())
    result = read("result.json")
    check(result["ok"] and result["exit"] == 0, "guest incomplete")
    serial = (folder/"serial.log").read_text()
    seconds, = map(int, re.findall(r"KA_JOINT BEGIN seconds=(\d+) cpus=6 lockdep=1", serial))
    (total,ns), = [[int(v) for v in m] for m in re.findall(
        r"KA_JOINT END rounds=(\d+) elapsed_ns=(\d+) restored=1",serial)]
    ticks = [tuple(map(int,m)) for m in re.findall(r"KA_JOINT tick round=(\d+) elapsed_ns=(\d+)",serial)]
    check(len(ticks) == max(1,(seconds+29)//30) and ticks[0][0] == 1, "tick count")
    check(ns >= seconds*10**9 and total >= 100, "duration")
    check(ticks[-1][0] <= total and ticks[-1][1] <= ns, "terminal tick")
    for j,(epoch,t) in enumerate(ticks):
        check(epoch > 0 and t >= j*30*10**9, "early tick")
    intervals = []
    for (r0,t0), (r1,t1) in zip(ticks,ticks[1:]):
        check(r0 < r1 and t0 < t1, "non-monotonic tick")
        intervals.append(dict(begin_round=r0,end_round=r1,rounds=r1-r0,elapsed_s=(t1-t0)/1e9))
    host = (result["end"] - result["start"]) / 1e9
    check(host >= seconds, "host duration")
    before,after = read("schedstat.before.json"), read("schedstat.after.json")
    check(len(before) == 7 and before.keys()==after.keys(), "thread set")
    sample = None
    if live:
        sample = json.loads(live.read_text())
        q = sample["qemu"]
        check(q["kernel"] == result["kernel"] and q["start"] == result["start"] and
              result["start"] < sample["realtime_ns"] < result["end"], "live sample identity")
        check(q["tasks"].keys() == before.keys(), "live thread identity")
    stats = []
    for tid,b in before.items():
        a = after[tid]
        cpu = b["cpu"]
        check(a["cpu"]==cpu and a["affinity"]==b["affinity"]==[cpu], "thread moved")
        low,high = [list(map(int,r["schedstat"].split())) for r in (b,a)]
        check(len(low)==len(high)==3 and low[0]<high[0] and all(x<=y for x,y in zip(low,high)), "schedstat")
        delta = [y-x for x,y in zip(low,high)]
        item = dict(tid=int(tid),cpu=cpu,run_ns=delta[0],runnable_ns=delta[1],schedules=delta[2])
        if sample:
            observed = q["tasks"][tid]
            check(observed["mask"] == [cpu] and observed["cpu"]==cpu, "live affinity")
            item.update(policy=observed["policy"],rt_priority=observed["rt_priority"],nice=observed["nice"])
        stats.append(item)
    check(sorted(s["cpu"] for s in stats) == list(range(0,13,2)), "unexpected pins")
    return dict(guest=str(folder), seconds=seconds, elapsed_s=ns/1e9, host_s=host, rounds=total,
                trace_sha256=hashlib.sha256((folder/"serial.log").read_bytes()).hexdigest(),
                intervals=intervals, live_sample=bool(sample),
                min_rounds_per_interval=min((t["rounds"] for t in intervals),default=None),
                max_interval_s=max((t["elapsed_s"] for t in intervals),default=None),
                median_interval_s=median(t["elapsed_s"] for t in intervals) if intervals else None,
                first_tick_s=ticks[0][1]/1e9,tail_s=(ns-ticks[-1][1])/1e9,threads=sorted(stats,key=lambda s:s["cpu"]),
                duration_30min=seconds>=1800, interval_only=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--live",type=Path)
    a=p.parse_args()
    print(json.dumps(summarize(a.folder.resolve(),a.live),indent=2))
