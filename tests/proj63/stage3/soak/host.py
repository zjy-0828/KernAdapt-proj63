#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only WSL snapshot. Supply one active guest.py directory for QEMU task checks."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import time


def read(p):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return None


def procinfo(guest):
    before = json.loads((guest/"schedstat.before.json").read_text())
    meta = json.loads((guest/"identity.json").read_text())
    if (guest/"result.json").exists():
        raise RuntimeError("guest has already ended; no live thread sample")
    tids = {int(k):row["cpu"] for k,row in before.items()}
    lead, = [tid for tid,cpu in tids.items() if cpu == 0]
    if Path(f"/proc/{lead}/cmdline").read_bytes().decode().split("\0")[:-1] != meta["cmd"]:
        raise RuntimeError("observed guest command mismatch")
    result = {}
    for tid, cpu in sorted(tids.items()):
        t = Path(f"/proc/{lead}/task/{tid}")
        mask = sorted(os.sched_getaffinity(tid))
        if mask != [cpu] or not t.is_dir():
            raise RuntimeError("missing or changed thread")
        policy = os.sched_getscheduler(tid)
        result[tid] = dict(cpu=cpu, mask=mask,
                           policy={0:"OTHER", 1:"FIFO", 2:"RR", 3:"BATCH", 5:"IDLE",
                                   6:"DEADLINE"}.get(policy, policy),
                           rt_priority=os.sched_getparam(tid).sched_priority, nice=os.getpriority(os.PRIO_PROCESS,tid),
                           comm=read(t/"comm"), schedstat=read(t/"schedstat"))
    return {"guest": str(guest), "start": meta["start"], "kernel": meta["kernel"], "tasks":result}


def capture(guest=None):
    result = dict(local=datetime.now().astimezone().isoformat(), realtime_ns=time.time_ns(),
                  monotonic_ns=time.monotonic_ns(), kernel=platform.release(), machine=platform.machine(),
                  boot=read("/proc/sys/kernel/random/boot_id"), observer_affinity=sorted(os.sched_getaffinity(0)),
                  online=read("/sys/devices/system/cpu/online"), smt=read("/sys/devices/system/cpu/smt/active"),
                  rt_period_us=read("/proc/sys/kernel/sched_rt_period_us"),
                  rt_runtime_us=read("/proc/sys/kernel/sched_rt_runtime_us"),
                  clocksource=read("/sys/devices/system/clocksource/clocksource0/current_clocksource"),
                  cgroup=read("/proc/self/cgroup"), root_cpu_max=read("/sys/fs/cgroup/cpu.max"),
                  root_cpu_set=read("/sys/fs/cgroup/cpuset.cpus.effective"))
    if guest is not None:
        result["qemu"] = procinfo(guest)
    cpuinfo = {}
    for entry in Path("/proc/cpuinfo").read_text().strip().split("\n\n"):
        row = {k.strip():v.strip() for k,v in (x.split(":",1) for x in entry.splitlines() if ":" in x)}
        if "processor" not in row:
            continue
        idx = int(row["processor"])
        p = Path(f"/sys/devices/system/cpu/cpu{idx}")
        cpuinfo[idx] = dict(model=row.get("model name"), guest_reported_MHz=row.get("cpu MHz"),
                  socket=read(p/"topology/physical_package_id"), core=read(p/"topology/core_id"),
                  thread_siblings=read(p/"topology/thread_siblings_list"),
                  scaling_cur_kHz=read(p/"cpufreq/scaling_cur_freq"),
                  scaling_governor=read(p/"cpufreq/scaling_governor"))
    result["cpus"] = cpuinfo
    result["note"] = "WSL2 virtual CPU view. Host power policy, instantaneous silicon frequency and physical pinning unknown."
    return result


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("guest", nargs="?", type=Path)
    print(json.dumps(capture(a.parse_args().guest), indent=2, ensure_ascii=False))
