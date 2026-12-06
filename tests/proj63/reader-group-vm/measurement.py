#!/usr/bin/env python3
"""Boot alternating off/on QEMU TCG guests, or replay a complete saved run."""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mutex-vm"))
from analyze import FAULT, write_csv, write_json
from run import image, qemu_command, sha
from judge import CASES, case_errors, decode

ARMS = ("off", "on")
ARGS = "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr proj63.readers=1"
SMP = "2,sockets=1,cores=2,threads=1"
BIT = "PROJ63_READER_GROUP_PI"
FIXED = ("SMP", "PREEMPT", "RT_MUTEXES", "PROVE_LOCKING", "DEBUG_MUTEXES",
         "DEBUG_RT_MUTEXES", "DEBUG_RWSEMS", "DETECT_HUNG_TASK_BLOCKER", "PROJ63_MUTEX_PI",
         "PROJ63_RWSEM_PI", "PROJ63_READER_GROUP_VM_TEST")


def order(pairs):
    for pair in range(1, pairs + 1):
        for arm in ARMS if pair % 2 else reversed(ARMS):
            yield pair, arm


def environment(out, m):
    if (m["pairs"] < 1 or set(m["images"]) != set(ARMS) or m["append"] != ARGS or
            m["smp"] != SMP or m["accel"] != "tcg"):
        raise ValueError("protocol mismatch")
    common = None
    src, initrd, kernels = set(), set(), set()
    for arm in ARMS:
        img = m["images"][arm]
        path = out / f"{arm}.config"
        if sha(path) != img["config_sha256"]:
            raise ValueError(f"{arm} config checksum")
        lines = path.read_text().splitlines()
        setting = f"CONFIG_{BIT}=y" if arm == "on" else f"# CONFIG_{BIT} is not set"
        if lines.count(setting) != 1 or sum(BIT in line for line in lines) != 1:
            raise ValueError(f"{arm} switch mismatch")
        lines.remove(setting)
        if (common is not None and lines != common or "CONFIG_NR_CPUS=2" not in lines or
            any(f"CONFIG_{k}=y" not in lines for k in FIXED) or any(f"CONFIG_{k}=y" in lines
                for k in ("PREEMPT_RT", "SCHED_PROXY_EXEC", "PROJ63_RWSEM_VM_TEST", "PROJ63_MUTEX_VM_TEST"))):
            raise ValueError(f"{arm} unexpected config")
        common = lines
        for k in ("config_sha256", "source_id", "initrd_sha256", "kernel_sha256"):
            if not re.fullmatch("[0-9a-f]{64}", img[k]):
                raise ValueError(f"invalid {arm} {k}")
        src.add(img["source_id"])
        initrd.add(img["initrd_sha256"])
        kernels.add(img["kernel_sha256"])
    if (len(src), len(initrd), len(kernels)) != (1, 1, 2):
        raise ValueError("source, initrd or kernel identity")


def analyze(out):
    m = json.loads((out / "run.json").read_text())
    environment(out, m)
    results, snaps = [], []
    for index, (pair, arm) in enumerate(order(m["pairs"]), 1):
        stem = f"{pair:02d}-{arm}"
        raw, meta = out / (stem + ".serial.txt"), out / (stem + ".json")
        serial = raw.read_text(errors="replace") if raw.exists() else ""
        info = json.loads(meta.read_text()) if meta.exists() else {}
        rows, errors = decode(serial)
        if (not raw.exists() or sha(raw) != info.get("serial_sha256") or
            tuple(info.get(k) for k in ("index", "pair", "arm", "status", "returncode"))
                != (index, pair, arm, "exited", 0)):
            errors.append("missing, incomplete or altered boot")
        cmd = info.get("command", [])
        img = m["images"][arm]
        for flag, val in (("-kernel", img["kernel"]), ("-initrd", img["initrd"]), ("-append", ARGS),
                          ("-accel", "tcg"), ("-smp", SMP), ("-nic", "none"), ("-cpu", "max")):
            if cmd.count(flag) != 1 or cmd[cmd.index(flag)+1:cmd.index(flag)+2] != [val]:
                errors.append("unexpected command " + flag)
        if (FAULT.search(serial) or re.search("soft lockup|detected stalls|sleeping function called", serial, re.I)
            or any(serial.count(s) != 1 for s in ("P63_GUEST release=6.18.0 online=0-1 sched_ext=absent",
                                                  "P63_POWEROFF", "reboot: Power down"))):
            errors.append("guest diagnostics, release, topology or shutdown")
        if [r["case"] for i, r in enumerate(rows) if i == 0 or r["case"] != rows[i-1]["case"]] != list(CASES):
            errors.append("case blocks missing, out of order or interleaved")
        for case in CASES:
            block = [r for r in rows if r["case"] == case]
            issues = errors + case_errors(case, arm, block)
            results.append(dict(pair=pair, arm=arm, case=case, valid=int(not issues), errors=" | ".join(issues)))
            for r in block:
                if r["kind"] == "P63G":
                    snaps.append(dict(pair=pair, arm=arm, **r))
    write_csv(out / "summary.csv", results)
    if snaps:
        write_csv(out / "snapshots.csv", snaps)
    failures = [r for r in results if not r["valid"]]
    bad = {(r["pair"], r["arm"]) for r in failures}
    n = m["pairs"] * 2
    print(f"{n-len(bad)}/{n} boots, {len(results)-len(failures)}/{len(results)} cases")
    for r in failures[:6]:
        print(r)
    return int(bool(failures))


def now():
    return datetime.now(timezone.utc).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=10)
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    out = a.out.resolve()
    if a.replay:
        return analyze(out)
    if a.lab is None or a.pairs < 1:
        p.error("supply --lab and a positive --pairs")
    lab = a.lab.resolve()
    common, env, version = qemu_command(lab, "tcg")
    out.mkdir(parents=True, exist_ok=False)
    imgs = {arm: image(lab, arm, out) for arm in ARMS}
    m = dict(images=imgs, pairs=a.pairs, append=ARGS, smp=SMP, accel="tcg", qemu=version,
             watchdog_seconds=60, started_utc=now())
    environment(out, m)
    write_json(out / "run.json", m)
    for index, (pair, arm) in enumerate(order(a.pairs), 1):
        stem = f"{pair:02d}-{arm}"
        cmd = [*common, "-kernel", imgs[arm]["kernel"], "-initrd", imgs[arm]["initrd"], "-append", ARGS]
        raw, meta = out / (stem + ".serial.txt"), out / (stem + ".json")
        info = dict(index=index, pair=pair, arm=arm, command=cmd, started_utc=now(), status="running")
        write_json(meta, info)
        print(f"boot {stem}", flush=True)
        start = time.monotonic()
        with raw.open("xb") as fd:
            try:
                result = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=fd,
                                        stderr=subprocess.STDOUT, timeout=m["watchdog_seconds"])
                info.update(status="exited", returncode=result.returncode)
            except subprocess.TimeoutExpired:
                info.update(status="watchdog", returncode=None)
            except OSError as exc:
                info.update(status="launch_failed", returncode=None, error=str(exc))
        info.update(elapsed_s=round(time.monotonic() - start, 3), serial_sha256=sha(raw))
        write_json(meta, info)
    return analyze(out)


if __name__ == "__main__":
    sys.exit(main())
