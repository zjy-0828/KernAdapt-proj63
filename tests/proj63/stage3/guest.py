#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One strictly pinned, fresh KVM guest. Reuse the project's QMP monitor."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "latency16"))
from boot import BIOS, QEMU, ROOT, Monitor, digest, save, snapshot

def boot(out, bz, initrd, n, params, required, timeout):
    out.mkdir(parents=True, exist_ok=False)
    cmd = [str(QEMU), "-machine", "pc,accel=kvm", "-cpu", "host", "-S",
           "-smp", str(n), "-m", "768M", "-nodefaults", "-no-reboot",
           "-display", "none", "-nic", "none", "-L", str(ROOT/"usr/share/qemu"),
           "-bios", str(BIOS), "-qmp", "stdio", "-serial", "file:serial.log",
           "-kernel", str(bz), "-initrd", str(initrd), "-append",
           "console=ttyS0,115200 loglevel=7 panic=-1 nokaslr " + params]
    env = dict(LD_LIBRARY_PATH=":".join(str(ROOT/p) for p in
               ("usr/lib/x86_64-linux-gnu", "lib/x86_64-linux-gnu")))
    meta = dict(cmd=cmd, start=time.time_ns(), boot=digest(Path("/proc/sys/kernel/random/boot_id")),
                kernel=digest(bz), initrd=digest(initrd), qemu=digest(QEMU), bios=digest(BIOS),
                cpus=n, required=required, timeout=timeout, ok=False)
    first_ns = time.monotonic_ns()
    save(out/"identity.json", meta)
    try:
        with (out/"stderr.log").open("wb") as err, (out/"qmp.jsonl").open("wb",buffering=0) as log:
            vm = subprocess.Popen(cmd, cwd=out, env={**os.environ, **env}, bufsize=0,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
            try:
                q = Monitor(vm, log, timeout)
                if q.call("query-status")["running"] or not q.call("query-kvm")["enabled"]:
                    raise RuntimeError("expected paused KVM")
                threads = {r["cpu-index"]:r["thread-id"] for r in q.call("query-cpus-fast")}
                if sorted(threads) != list(range(n)):
                    raise RuntimeError(threads)
                pins = {vm.pid:0, **{tid:2*i+2 for i,tid in threads.items()}}
                for tid,cpu in pins.items():
                    os.sched_setaffinity(tid, {cpu})
                snapshot(out,"before",pins)
                q.call("cont")
                while vm.poll() is None:
                    if b"KA_GUEST_DONE" in (out/"serial.log").read_bytes()[-512:]:
                        snapshot(out,"after",pins)
                        q.call("quit")
                        break
                    time.sleep(min(.04,q.left()))
                meta["exit"] = vm.wait(timeout=q.left())
                if meta["exit"] or not (out/"schedstat.after.json").is_file():
                    raise RuntimeError("guest incomplete")
            finally:
                if vm.poll() is None:
                    vm.terminate()
                    try:
                        vm.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        vm.kill()
                        vm.wait()
        raw = (out/"serial.log").read_text(errors="replace")
        bad = re.search(r"WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|FAIL|possible circular locking|bad unlock balance|inconsistent lock state|INFO: task .* blocked|scheduling while atomic", raw)
        if bad or any(tag not in raw for tag in required):
            raise RuntimeError(bad.group() if bad else "missing " + repr([x for x in required if x not in raw]))
        meta["ok"] = True
    except BaseException:
        meta["error"] = traceback.format_exc()
        raise
    finally:
        meta["end"] = time.time_ns()
        save(out/"result.json",meta)
        save(out/"monotonic.json", dict(start=first_ns, end=time.monotonic_ns(),
                                        clock="CLOCK_MONOTONIC", boot=meta["boot"]))
    print(out.name, n, meta["kernel"][:12], "ok",flush=True)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("image",type=Path)
    p.add_argument("initrd",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("cpus",type=int,choices=[2,4,6])
    p.add_argument("params")
    p.add_argument("expect",nargs="+")
    p.add_argument("--timeout",type=int,default=120)
    a = p.parse_args()
    boot(a.out.resolve(),a.image.resolve(),a.initrd.resolve(),a.cpus,a.params,a.expect,a.timeout)
