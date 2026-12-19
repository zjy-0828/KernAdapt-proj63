#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify supplemental task-only operations on the mounted credential lock."""
import contextlib
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

p = argparse.ArgumentParser()
p.add_argument("output",type=Path)
p.add_argument("--run", action="store_true")
a = p.parse_args()
d = a.output.resolve()
s = d.parent
sys.path.insert(0, str(s / "team1"))
from udfguest import boot, digest


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


if a.run:
    check(os.path.samefile("/proc/self/fd/9", Path.home()/".cache/kernadapt-proj63/host-heavy.lock"), "lock")
    fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
media = s/"results/stage3.udf"
rd = d/"ops.cpio"
check(digest(media) == "537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c", "media")
subprocess.run(["sha256sum","--quiet","-c","inputs.sha256"], cwd=d, check=True)
for arm in ("reader","spin"):
    subprocess.run(["sha256sum","--quiet","-c","files.sha256"], cwd=d/arm, check=True)
    check((s/f"u01-{arm}/.config").read_bytes() == (d/arm/".config").read_bytes(), arm)
rows = []
for i in range(20):
    for arm in (("reader","spin") if i%2==0 else ("spin","reader")):
        key = f"{d.name}-{arm}-{i+1:02}"
        out = d/"boots"/key
        bz = d/arm/"bzImage"
        params = "udf.ka_diag=1 ka_udf_id=" + key
        if a.run and not out.exists():
            with contextlib.redirect_stdout(sys.stderr):
                boot(out, bz, rd, 4, params, ["KA_MORE_PASS id=" + key, "KA_GUEST_DONE"], 60, media)
        record = json.loads((out/"result.json").read_text())
        check(record["ok"] and record["exit"] == 0 and record["cpus"] == 4 and
              record["cmd"][-1].endswith(params) and record["kernel"] == digest(bz) and
              record["media"] == digest(media) and record["initrd"] == digest(rd), key)
        raw = (out/"serial.log").read_text()
        check(not re.search("BUG:|Oops:|WARNING:|Call Trace:|FAIL|Kernel panic|scheduling while atomic",raw), key)
        check(raw.count("KA_MORE_PASS id=" + key) == raw.count("KA_GUEST_DONE") == 1, key)
        addresses = re.findall(r"KA12_STAT arm=(\w+) k=(\w+) .* clean=1",raw)
        check(len(addresses)==2 and addresses[0]==addresses[1] and addresses[0][0]==arm, key)
        addr = addresses[0][1]
        pri = 19 if arm=="reader" else 89
        events = re.findall(rf"KA_OPS lock={addr} write=([01]) holder=(\d+) waiter=(\d+) prio=89,{pri},89 rc=-4 ns=(\d+) retry=1 clean=1",raw)
        check([x[0] for x in events] == ["0","1"] and
              all(lo != hi and 0 < int(ns) < 5*10**9 for _,lo,hi,ns in events), key)
        rows.append(dict(boot=key, serial=digest(out/"serial.log"), kernel=record["kernel"],
                         events=events, wall_ns=record["end"]-record["start"]))
print(json.dumps(rows,indent=2))
