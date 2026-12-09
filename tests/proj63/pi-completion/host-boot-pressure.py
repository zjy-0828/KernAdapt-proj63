"""Summarize WSL counters spanning each entire guest boot."""
import csv
import json
from pathlib import Path
import re
import sys

root = Path(sys.argv[1])
plan = json.loads((root / "plan.json").read_text())
out = csv.writer(sys.stdout)
out.writerow(["boot", "host_cpu", "active_ticks", "idle_ticks", "iowait_ticks", "system_some_pressure_us"])
for block, group in enumerate(plan["groups"], 1):
    for pos, arm in enumerate(group, 1):
        tag = f"{block:02}-{pos}-{arm}"
        stamps = [root / f"{tag}.host-{phase}" for phase in ("before", "after")]
        totals = [int(re.search(r"^some .*total=(\d+)", (s / "cpu").read_text(), re.M)[1]) for s in stamps]
        readings = [dict((r[0], list(map(int, r[1:9]))) for line in (s / "stat").read_text().splitlines()
                         if (r := line.split()) and re.fullmatch(r"cpu\d+", r[0])) for s in stamps]
        for cpu in plan["cpus"].split(","):
            key = "cpu" + cpu
            delta = [b-a for a,b in zip(readings[0][key], readings[1][key])]
            out.writerow([tag, cpu, sum(delta[:3]+delta[5:]), delta[3], delta[4], totals[1]-totals[0]])
