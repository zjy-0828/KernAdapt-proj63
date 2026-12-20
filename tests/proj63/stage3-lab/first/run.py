#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the supplemental pressure groups without changing the original matrix."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("base",type=Path)
p.add_argument("--run",action="store_true")
p.add_argument("--group",choices=("trace","policy"),required=True)
p.add_argument("--through",type=int)
args = p.parse_args()
d = args.base.resolve()
s = d.parent
t = s/"repo/tests/proj63/stage3"
sys.path.insert(0,str(t))
import pressure_check as pc
from guest import boot, digest

def check(ok, why):
    if not ok:
        raise ValueError(why)

def verify(path, file):
    subprocess.run(["sha256sum","--quiet","-c",file],cwd=path,check=True)

verify(d,"frozen.sha256")
if args.run:
    check(os.path.samefile("/proc/self/fd/9",Path.home()/".cache/kernadapt-proj63/host-heavy.lock"),"lease")
    fcntl.flock(9,fcntl.LOCK_EX|fcntl.LOCK_NB)
trace = args.group == "trace"
order = [("Rd",3),("Pd",3),("Pd",3),("Rd",3),("Rd",3),("Pd",3)] if trace else [("P",3)]*6+[("P",2)]*6
if args.through:
    check(1 <= args.through <= len(order),"plan")
    order = order[:args.through]
runs, flow, bounds, images = [], [], [], {}
for arm in sorted(set(a for a,m in order)):
    verify(d/arm,"files.sha256")
    images[arm] = digest(d/arm/"bzImage")
    for f in (".config","Makefile","rtmutex.c"):
        check(digest(d/arm/f) == digest(s/"press03-R"/f),f)
    for f in ("rwsem.c","rwbase_rt.c","ka3_pressure.c"):
        check(digest(d/arm/f) == digest(d/"spec"/arm/f),f)
check(len(set(images.values())) == len(images),"variant collision")
for i,(arm,mode) in enumerate(order,1):
    g = d/args.group/f"{i:02}-{arm}"
    if args.run and not g.exists():
        with contextlib.redirect_stdout(sys.stderr):
            boot(g,d/arm/"bzImage",s/"busy.cpio",6,f"ka_pressure={mode}",["KA_PRESSURE END"],120)
    r = pc.boot(g,{"R":images[arm]})
    bound = json.loads((g/"monotonic.json").read_text())
    check(bound["boot"] == r["boot"] and bound["clock"]=="CLOCK_MONOTONIC" and
          bound["end"] > bound["start"] and
          (not bounds or bounds[-1]["end"] < bound["start"]),"overlap")
    bounds.append(bound)
    check(r["arm"] == "R" and r["mode"] == mode and
          r["initrd"] == digest(s/"busy.cpio"),g)
    for k in ("boot","bios","qemu","rt_runtime_us","rt_period_us","clock"):
        check(not runs or runs[0][k] == r[k],k)
    check(r["serial_sha256"] not in {x["serial_sha256"] for x in runs},g)
    r["variant"] = arm
    runs.append(r)
    raw = (g/"serial.log").read_text()
    if trace:
        totals = re.findall(r"KA23FLOW ([0-9 ]+)\n",raw)
        details = re.findall(r"KA23PATH (\d+) (first|max) ([0-9 ]+)\n",raw)
        check(len(totals) == 12 and len(details) == 24,"trace size")
        for j,line in enumerate(totals):
            w = r["windows"][j]["roles"]["W2"]
            case,n,res,batches,give,take,expire,defer = map(int,line.split())
            check(case == j and n == w["service"]+w["pending"] and res <= n and
                  batches <= give <= 4*batches and give == take+expire and
                  take <= sum(x["service"]+x["pending"] for key,x in r["windows"][j]["roles"].items()
                              if key.startswith("R")),"accounting")
            events = {}
            for idx in range(2):
                k,name,words = details[2*j+idx]
                held,cold,start,a,b,end = map(int,words.split())
                check(int(k)==j and name == ("first","max")[idx] and held in (0,1)
                      and cold in (0,1) and 0 < start <= a <= b <= end and
                      end-start <= w["max_full_ns"],"path")
                events[name] = dict(reserved=held,cold=cold,begin_ns=start,end_ns=end,enter_ns=a-start,
                                    gate_ns=b-a,drain_ns=end-b,total_ns=end-start)
            actor = r["windows"][j]["readers"] + 2
            public = re.findall(rf"KA_PRESSURE ROW {j} {actor} ([0-9 ]+)\n",raw)
            check(len(public) == 1, "W2 public trace")
            fields = list(map(int,public[0].split()))
            first_request, last_request, last_grant = fields[7:10]
            if n == 1:
                check(details[2*j][2] == details[2*j+1][2] and
                      first_request == last_request and res == events["first"]["reserved"],"sole request")
            for _,name,words in details[2*j:2*j+2]:
                held,cold,start,a,b,end = map(int,words.split())
                check(first_request <= start <= end <= last_grant and
                      (arm != "Pd" or not cold or held),"request bounds and cold reservation")
                if name == "first" and n > 1:
                    check(end <= last_request, "first before last request")
            check(events["max"]["total_ns"] >= events["first"]["total_ns"], "max vs first")
            flow.append(dict(guest=g.name,arm=arm,window=j,requests=n,reservations=res,
                        service=w["service"],peak_ns=w["max_full_ns"],batches=batches,
                        grants=give,claimed=take,expired=expire,deferred=defer,**events))
    else:
        check("KA23FLOW" not in raw and "KA23PATH" not in raw,g)
    print("checked", g.name, file=sys.stderr,flush=True)
print(json.dumps(dict(group=args.group,images=images,runs=runs,trace=flow,
            summaries={arm:pc.arm_summary([x for x in runs if x["variant"] == arm])
                       for arm in images}),sort_keys=True,indent=2))

