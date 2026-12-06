#!/usr/bin/env python3
"""Run or replay vanilla v6.18 rwsem and rwlock_t smoke tests on identical guests."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mutex-vm"))
from analyze import FAULT, write_csv, write_json
from run import qemu_command, sha


OPS = ("rwsem_lock", "rw_lock")
PARAMS = dict(nreaders_stress=2, nwriters_stress=2, shutdown_secs=5, stat_interval=0,
              stutter=0, rt_boost=0, shuffle_interval=0, long_hold=0, verbose=0)


def now():
    return datetime.now(timezone.utc).isoformat()


def check_log(text, op, row):
    errors = []
    start = list(re.finditer(r"(?P<op>\w+)-torture:--- Start of test.*", text))
    end = list(re.finditer(r"(?P<op>\w+)-torture:--- End of test: (?P<result>\w+).*", text))
    for name, matches in (("start", start), ("end", end)):
        if len(matches) != 1 or matches[0]["op"] != op:
            errors.append(f"expected one {op} {name}")
            continue
        params = dict(re.findall(r"(\w+)=(-?\d+)\b", matches[0].group()))
        if any(params.get(key) != str(value) for key, value in PARAMS.items()):
            errors.append(f"incorrect {name} workload parameters")
    if len(end) == 1 and end[0]["result"] != "SUCCESS":
        errors.append("upstream did not report success")
    guest = list(re.finditer(r"P63_RW_GUEST release=6\.18\.0 online=0-1(?=\s|$)", text))
    power = list(re.finditer(r"reboot: Power down", text))
    if len(guest) != 1 or len(power) != 1:
        errors.append("guest version, CPU set, or poweroff missing")
    if start and end and power and not start[0].start() < end[0].start() < power[0].start():
        errors.append("start, result, poweroff out of order")
    if FAULT.search(text) or re.search(r"soft lockup|watchdog: BUG|rcu: .*detected stalls", text, re.I):
        errors.append("kernel fault")
    for kind in ("Reads", "Writes"):
        hits = list(re.finditer(rf"{kind}\s*:\s+Total:\s+(\d+)\s+Max/Min:\s+(\d+)/(\d+)\s*(?:\?+\s*)?Fail:\s+(\d+)", text))
        if len(hits) != 1:
            errors.append(f"expected one final {kind} counter")
            continue
        total, maximum, minimum, fail = map(int, hits[0].groups())
        row.update({f"{kind.lower()}_{key}": value for key, value in
                    (("total", total), ("max", maximum), ("min", minimum), ("fail", fail))})
        if fail or minimum <= 0 or maximum < minimum or total != maximum + minimum:
            errors.append(f"{kind}: failure or incomplete progress by two workers")
        if start and end and not start[0].start() < hits[0].start() < end[0].start():
            errors.append(f"{kind}: final statistics outside test")
    return errors


def sequence(pairs):
    for i in range(1, pairs + 1):
        for op in (OPS if i % 2 else reversed(OPS)):
            yield i, op


def analyze(out):
    manifest = json.loads((out / "run.json").read_text())
    if manifest["pairs"] < 1 or manifest["parameters"] != PARAMS:
        raise ValueError("bad workload manifest")
    config = out / "kernel.config"
    configs = set(config.read_text().splitlines())
    config_ok = (sha(config) == manifest["config_sha256"] and "CONFIG_LOCK_TORTURE_TEST=y" in configs
                 and "CONFIG_SMP=y" in configs and "CONFIG_PREEMPT_RT=y" not in configs)
    rows = []
    for i, op in sequence(manifest["pairs"]):
        name = f"{i:02d}-{op}"
        meta_path, raw = out / f"{name}.json", out / f"{name}.serial.txt"
        meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
        row = dict(pair=i, op=op)
        errors = []
        if not config_ok:
            errors.append("wrong kernel configuration")
        if not raw.is_file() or meta.get("serial_sha256") != sha(raw):
            errors.append("missing or changed serial log")
        if (meta.get("op"), meta.get("pair"), meta.get("status"), meta.get("returncode")) != (op, i, "exited", 0):
            errors.append("boot incomplete or wrong assignment")
        errors.extend(check_log(raw.read_text(errors="replace") if raw.is_file() else "", op, row))
        row.update(valid=int(not errors), errors=" | ".join(errors))
        rows.append(row)
    write_csv(out / "summary.csv", rows)
    print(f"{sum(row['valid'] for row in rows)}/{len(rows)} valid boots", flush=True)
    return int(any(not row["valid"] for row in rows))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=3)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    out = args.out.resolve()
    if args.replay:
        return analyze(out)
    if args.lab is None or args.pairs < 1:
        p.error("supply a lab and a positive pair count")
    lab = args.lab.resolve()
    build = lab / "build"
    subprocess.run(["sha256sum", "-c", "image.sha256"], cwd=build, check=True)
    qemu, env, version = qemu_command(lab, "tcg")
    out.mkdir(parents=True, exist_ok=False)
    kernel, rd = build / "arch/x86/boot/bzImage", build / "initramfs.cpio"
    shutil.copyfile(build / ".config", out / "kernel.config")
    write_json(out / "run.json", dict(pairs=args.pairs, parameters=PARAMS, qemu=version,
               kernel_sha256=sha(kernel), initrd_sha256=sha(rd), config_sha256=sha(out/"kernel.config"),
               kernel_release="6.18", watchdog_seconds=40, started_utc=now()))
    for i, op in sequence(args.pairs):
        name = f"{i:02d}-{op}"
        raw = out / f"{name}.serial.txt"
        cmdline = (f"console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr "
                   f"locktorture.torture_type={op} " +
                   " ".join(f"locktorture.{k}={v}" for k,v in PARAMS.items()))
        cmd = [*qemu, "-kernel", str(kernel), "-initrd", str(rd), "-append", cmdline]
        meta = dict(pair=i, op=op, command=cmd, status="running", started_utc=now())
        write_json(out / f"{name}.json", meta)
        print(f"boot {name}", flush=True)
        start = time.monotonic()
        with raw.open("wb") as f:
            try:
                job = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=f,
                                     stderr=subprocess.STDOUT, timeout=40)
                meta.update(status="exited", returncode=job.returncode)
            except subprocess.TimeoutExpired:
                meta.update(status="watchdog", returncode=None)
            except OSError as exc:
                meta.update(status="launch_failed", returncode=None, error=str(exc))
        meta.update(elapsed_s=round(time.monotonic() - start, 3), serial_sha256=sha(raw))
        write_json(out / f"{name}.json", meta)
    return analyze(out)


if __name__ == "__main__":
    sys.exit(main())
