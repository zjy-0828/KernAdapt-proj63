#!/usr/bin/env python3
"""Capture one embedded proj63 run. Use --self-test OUTDIR for paused KVM only."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import subprocess
import time
import traceback

ROOT = Path.home() / "proj63-runtime/qemu"
QEMU = ROOT / "usr/bin/qemu-system-x86_64"
BIOS = ROOT / "usr/share/seabios/bios-256k.bin"
CPUS = (2, 4, 6, 8, 10, 12)
MARKER = re.compile(rb"P63DUMP addr=([0-9a-fA-F]+) bytes=(\d+) rows=(\d+) stride=(\d+)\r?\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


class Monitor:
    def __init__(self, vm, log, timeout):
        self.vm = vm
        self.log = log
        self.deadline = time.monotonic() + timeout
        self.buf = b""
        self.seq = 0
        if "QMP" not in self.receive():
            raise RuntimeError("missing QMP greeting")
        self.call("qmp_capabilities")

    def left(self):
        delay = self.deadline - time.monotonic()
        if delay <= 0:
            raise TimeoutError("VM deadline")
        return delay

    def receive(self):
        pipe = self.vm.stdout
        while b"\n" not in self.buf:
            if not select.select([pipe], [], [], self.left())[0]:
                raise TimeoutError("QMP timeout")
            chunk = os.read(pipe.fileno(), 65536)
            if not chunk:
                raise RuntimeError("QMP closed")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        self.log.write(line + b"\n")
        return json.loads(line)

    def call(self, name, **kwargs):
        self.seq += 1
        msg = {"execute": name, "arguments": kwargs, "id": self.seq}
        payload = json.dumps(msg).encode() + b"\n"
        self.log.write(payload)
        self.vm.stdin.write(payload)
        while True:
            reply = self.receive()
            if "event" in reply:
                continue
            if reply.get("id") != self.seq or "return" not in reply:
                raise RuntimeError(reply)
            return reply["return"]


def snapshot(out, phase, targets):
    records = {}
    for tid, cpu in targets.items():
        proc = Path("/proc") / str(tid)
        records[tid] = dict(cpu=cpu, affinity=sorted(os.sched_getaffinity(tid)),
                            comm=(proc / "comm").read_text().strip(),
                            schedstat=(proc / "schedstat").read_text().strip())
    save(out / f"schedstat.{phase}.json", records)
    if any(r["affinity"] != [r["cpu"]] for r in records.values()):
        raise RuntimeError("thread affinity mismatch")


def collect(vm, q, out, test):
    if q.call("query-status")["running"] or not q.call("query-kvm")["enabled"]:
        raise RuntimeError("expected paused KVM")
    threads = {r["cpu-index"]: r["thread-id"] for r in q.call("query-cpus-fast")}
    if set(threads) != set(range(len(CPUS))):
        raise RuntimeError(threads)
    targets = {vm.pid: 0, **{threads[i]: cpu for i, cpu in enumerate(CPUS)}}
    if len(targets) != len(CPUS) + 1:
        raise RuntimeError("duplicate thread")
    for tid, cpu in targets.items():
        os.sched_setaffinity(tid, {cpu})
    snapshot(out, "before", targets)
    try:
        if test:
            addr, size, rows, stride = 0x100000, 4096, 1, 4096
        else:
            q.call("cont")
            with (out / "serial.log").open("rb") as serial:
                tail = b""
                while True:
                    tail = tail[-512:] + serial.read()
                    match = MARKER.search(tail)
                    if match:
                        break
                    if vm.poll() is not None:
                        raise RuntimeError("VM exited before dump")
                    time.sleep(min(0.02, q.left()))
            addr = int(match[1], 16)
            size, rows, stride = map(int, match.groups()[1:])
        q.call("stop")
        if q.call("query-status")["running"]:
            raise RuntimeError("VM still running")
    finally:
        snapshot(out, "after", targets)
    if not size or size != rows * stride or addr + size > 512 * 1024**2:
        raise ValueError((addr, size, rows, stride))
    dest = out / "rows.bin"
    q.call("pmemsave", val=addr, size=size, filename=str(dest))
    if dest.stat().st_size != size:
        raise RuntimeError("short memory dump")
    q.call("quit")
    if vm.wait(timeout=q.left()):
        raise RuntimeError("nonzero QEMU exit")
    return dict(addr=addr, bytes=size, rows=rows, stride=stride, sha256=digest(dest))


def run(args, out):
    env = dict(LD_LIBRARY_PATH=":".join(str(ROOT / p) for p in
               ("usr/lib/x86_64-linux-gnu", "lib/x86_64-linux-gnu")))
    cmd = [str(QEMU), "-machine", "pc,accel=kvm", "-cpu", "host", "-S",
           "-smp", "6", "-m", "512M", "-nodefaults", "-display", "none",
           "-no-reboot", "-L", str(ROOT / "usr/share/qemu"), "-bios", str(BIOS),
           "-qmp", "stdio", "-serial", "file:serial.log"]
    files = [Path(__file__).resolve(), QEMU, BIOS]
    if not args.self_test:
        kernel = Path(args.image).resolve(strict=True)
        files.append(kernel)
        cmd.extend(["-kernel", str(kernel), "-append",
                    "console=ttyS0,115200 loglevel=7 panic=-1 " + args.params])
    save(out / "identity.json", dict(command=cmd, env=env, cwd=str(out),
         host=list(os.uname()), timeout=args.timeout, self_test=args.self_test,
         sha256={str(p): digest(p) for p in files}, start_ns=time.time_ns(),
         start_mono_ns=time.monotonic_ns(),
         host_boot=digest(Path('/proc/sys/kernel/random/boot_id'))))
    with (out / "stderr.log").open("wb") as err, (out / "qmp.jsonl").open("wb", buffering=0) as log:
        vm = subprocess.Popen(cmd, cwd=out, env={**os.environ, **env}, bufsize=0,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
        try:
            return collect(vm, Monitor(vm, log, args.timeout), out, args.self_test)
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("image", nargs="?")
    parser.add_argument("outdir", type=Path)
    parser.add_argument("params", nargs="?", default="")
    args = parser.parse_args()
    if args.self_test == bool(args.image) or not 0 < args.timeout < math.inf:
        parser.error("use IMAGE OUTDIR PARAMS or --self-test OUTDIR and a positive timeout")
    out = args.outdir.resolve()
    out.mkdir(parents=True, exist_ok=False)
    result = dict(ok=False, self_test=args.self_test)
    try:
        result.update(run(args, out))
        result["ok"] = True
    except BaseException:
        result["error"] = traceback.format_exc()
        raise
    finally:
        result["end_ns"] = time.time_ns()
        result["end_mono_ns"] = time.monotonic_ns()
        save(out / "result.json", result)


if __name__ == "__main__":
    main()
