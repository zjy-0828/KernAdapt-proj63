#!/usr/bin/env python3
"""Counterbalance five old/new rwsem configurations on the same six host cores."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import uuid

from reader_perf_serial import FAIR, inspect, require, write_rows

SUITE = Path(__file__).resolve().parents[1] / "auto-reader-perf-vm"
sys.path.insert(0, str(SUITE))
import measure

NAMES = ("native", "old-off", "old-on", "new-off", "new-on")
CHANGES = (("old-on", "new-on"), ("old-off", "new-off"), ("old-off", "old-on"),
           ("new-off", "new-on"), ("native", "new-off"), ("native", "new-on"))
FIELDS = ("solo_read_ops_s", "solo_write_ops_s", "writer_p99_ns")


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def stamp():
    return datetime.now(timezone.utc).isoformat()


def design():
    # Williams design for odd k. Every predecessor occurs twice within blocks.
    row = (0, 1, 4, 2, 3)
    forward = [[NAMES[(x+i) % 5] for x in row] for i in range(5)]
    orders = forward + [list(reversed(order)) for order in forward]
    transitions = Counter((a,b) for order in orders for a,b in zip(order, order[1:]))
    require(len(transitions) == 20 and set(transitions.values()) == {2}, "carryover imbalance")
    require(all(set(Counter(col).values()) == {2} for col in zip(*orders)), "position imbalance")
    return orders


def freeze(old, new, out):
    old_manifest = measure.read_freeze(old)
    new_manifest = measure.read_freeze(new)
    for directory, manifest in ((old,old_manifest), (new,new_manifest)):
        measure.validate_protocol(directory, manifest)
    for key in ("protocol","cpus","smp","append","host_topology","qemu_sha","bios_sha","qemu_args"):
        require(old_manifest[key] == new_manifest[key], "protocol drift: "+key)
    for name in ("fixture.c","guest-init"):
        require(old_manifest["measurement_sources"][name] == new_manifest["measurement_sources"][name],
                "workload drift: "+name)
    for arm in measure.ARMS:
        hashes = ("fixture_sha","initrd_sha","config_sha")
        if arm == "native":
            hashes += ("kernel_sha","sources")
        for key in hashes:
            require(old_manifest["images"][arm][key] == new_manifest["images"][arm][key], arm+" "+key)
    require(all(old_manifest["images"][arm]["kernel_sha"] != new_manifest["images"][arm]["kernel_sha"]
                for arm in ("off","on")), "missing optimized image")
    out.mkdir(parents=True, exist_ok=False)
    images = {name:(old_manifest if name.startswith("old") else new_manifest)["images"][name.split("-")[-1]]
              for name in NAMES}
    plan = dict(run_id=uuid.uuid4().hex, orders=design(), images=images, timestamp=stamp(),
                old_protocol=digest(old/"protocol.json"),new_protocol=digest(new/"protocol.json"),
                env={k:new_manifest[k] for k in ("qemu_args","qemu_lab","qemu_sha","bios_sha",
                         "host_topology","cpus","append","timeout_s","qemu_version","protocol")},
                scripts={str(p):digest(p) for p in (Path(__file__).resolve(), SUITE/"measure.py",
                         SUITE/"stats.py",Path(__file__).with_name("reader_perf_serial.py").resolve())})
    write_json(out/"plan.json",plan)
    (out/"plan.sha256").write_text(digest(out/"plan.json")+"\n")


def read_plan(out):
    require(digest(out/"plan.json")== (out/"plan.sha256").read_text().strip(), "plan changed")
    plan=json.loads((out/"plan.json").read_text())
    require(plan["orders"] == design(), "invalid schedule")
    return plan


def entries(plan):
    for block,order in enumerate(plan["orders"],1):
        for position,name in enumerate(order,1):
            arm=name.split("-")[-1]
            stem=f"{block:02}-{name}"
            rec=dict(arm=arm,stem=stem,block=block)
            m=dict(**plan["env"],images={arm:plan["images"][name]},run_id=plan["run_id"])
            yield name, position, m, rec


def run(out):
    plan=read_plan(out)
    cfg=plan["env"]
    for path,expected in plan["scripts"].items():
        require(digest(path)==expected,"code changed "+path)
    require(measure.topology(cfg["cpus"])==cfg["host_topology"]
            and set(cfg["cpus"])<=os.sched_getaffinity(0), "host topology")
    q,env,version = measure.qemu_command(Path(cfg["qemu_lab"]),"tcg")
    require(version==cfg["qemu_version"] and digest(q[0])==cfg["qemu_sha"],"QEMU")
    if "-bios" in q:
        require(digest(q[q.index("-bios")+1])==cfg["bios_sha"],"firmware")
    for im in plan["images"].values():
        require(digest(im["kernel"])==im["kernel_sha"] and digest(im["initrd"])==im["initrd_sha"],"stale artifacts")
    lock=(Path(cfg["qemu_lab"])/"rwsem-performance.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    write_json(out/"start.json",dict(utc=stamp(),plan=digest(out/"plan.json")))
    for name,position,m,rec in entries(plan):
        stem=rec["stem"]
        command=measure.command(m,rec)
        serial=out/(stem+".serial.txt")
        begin=stamp()
        print(begin,stem,flush=True)
        with serial.open("xb") as log:
            try:
                result=subprocess.run(command,env=env,stdin=subprocess.DEVNULL,stdout=log,
                                      stderr=subprocess.STDOUT,timeout=cfg["timeout_s"])
                status=result.returncode
            except subprocess.TimeoutExpired:
                status="timeout"
        write_json(out/(stem+".json"),dict(command=command, start=begin,end=stamp(),status=status,
                   sha256=digest(serial),position=position,variant=name))
        require(status==0,"failed boot: "+stem)


def summarize(out, analysis):
    plan=read_plan(out)
    analysis.mkdir(parents=True,exist_ok=False)
    metrics, writers, hashes = [], [], set()
    last=json.loads((out/"start.json").read_text())
    require(last["plan"]==digest(out/"plan.json"),"start plan")
    end=last["utc"]
    for name,position,m,rec in entries(plan):
        stem=rec["stem"]
        raw=out/(stem+".serial.txt")
        meta=json.loads((out/(stem+".json")).read_text())
        sha=digest(raw)
        require(sha==meta["sha256"] and sha not in hashes and end<=meta["start"]<=meta["end"]
                and meta["status"]==0 and meta["position"]==position and meta["variant"]==name
                and meta["command"]==measure.command(m,rec),"invalid boot: "+stem)
        end=meta["end"]
        hashes.add(sha)
        s=raw.read_text(errors="replace")
        require(not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at |soft lockup|rcu: .*detected stalls|possible circular locking",s,re.I),"kernel diagnostic")
        measure.decode(s,m,rec)
        metric, rows=inspect(raw,stem,rec["arm"],m["run_id"]+"-"+stem,rec["block"])
        metrics.append(dict(**metric,variant=name))
        writers.extend(dict(**r,variant=name) for r in rows)
    write_rows(analysis/"metrics.csv",metrics)
    write_rows(analysis/"writers.csv",writers)
    contrasts=[]
    by={(r["variant"],r["block"]):r for r in metrics}
    for left,right in CHANGES:
        for key in FIELDS:
            x=[by[left,b][key] for b in range(1,11)]
            y=[by[right,b][key] for b in range(1,11)]
            deltas=[100*(v/u-1) for u,v in zip(x,y)]
            contrasts.append(dict(left=left,right=right,metric=key,blocks=len(x),median_left=median(x),
                     median_right=median(y),paired_pct=median(deltas),min_pct=min(deltas),
                     max_pct=max(deltas),positive=sum(d>0 for d in deltas)))
    write_rows(analysis/"paired.csv",contrasts)
    summaries=[]
    for name in NAMES:
        for case in FAIR:
            rows=[r for r in writers if r["variant"]==name and r["case"]==case]
            first=[r for r in rows if r["writer"]==0]
            grants=[r[f"r{i}_read_grants"] for r in first for i in (0,1)]
            attempts=[r[f"r{i}_attempts"] for r in first for i in (0,1)]
            summaries.append(dict(variant=name,scenario=case,reader_windows=len(grants),
                no_request=sum(n==0 for n in attempts),pending_without_grant=sum(a>0 and n==0 for a,n in zip(attempts,grants)),
                min_reader_grants=min(grants),median_reader_grants=median(grants),writer_windows=len(rows),
                pending_writer_without_grant=sum(r["attempts"]>0 and r["grants"]==0 for r in rows),
                zero_writer_requests=sum(r["attempts"]==0 for r in rows),min_writer_grants=min(r["grants"] for r in rows),
                max_writer_gap_ns=max(r["max_no_grant_ns"] for r in rows)))
    write_rows(analysis/"progress.csv",summaries)
    print("Validated",len(hashes),"cold boots and",sum(r["samples"] for r in metrics),"write waits")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_subparsers(dest="action",required=True)
    for action,fields in (("freeze",("old","new","out")),("run",("out",)),("replay",("out","analysis"))):
        sub=s.add_parser(action)
        for field in fields:
            sub.add_argument("--"+field,required=True,type=Path)
    a=p.parse_args()
    if a.action=="freeze": freeze(a.old,a.new,a.out)
    if a.action=="run": run(a.out)
    if a.action=="replay": summarize(a.out,a.analysis)
