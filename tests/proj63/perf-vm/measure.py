#!/usr/bin/env python3
"""Collect and replay paired fixed-work kernel lock measurements under TCG."""
import argparse
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mutex-vm"))
from analyze import FAULT, write_csv, write_json
from run import image, qemu_command, sha

ARMS = ("base", "mutex", "rwsem", "rwlock", "group")
CASES = ("mutex", "rwsem", "rwlock", "group")
FLAGS = ("PROJ63_MUTEX_PI", "PROJ63_RWSEM_PI", "PROJ63_RWLOCK_PI", "PROJ63_READER_GROUP_PI")
BITS = dict(zip(ARMS, ("0000", "1000", "1100", "1110", "1101")))
COMPARISONS = dict(zip(CASES, (("base", "mutex"), ("mutex", "rwsem"), ("rwsem", "rwlock"), ("rwsem", "group"))))
LOADS = {"solo": (512, 16), "inversion": (128, 2048)}
ARGS = "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.perf=1"
SMP = "2,sockets=1,cores=2,threads=1"
METRICS = ("wall_ns", "rounds_per_s", "p50_ns", "p95_ns", "p99_ns", "max_ns")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def order(blocks):
    # Five treatments, ten Williams sequences. Adjacent forward/reverse
    # blocks balance which member of each contrast is run first.
    for block in range(blocks):
        shift = (block // 2) % 5
        row = [ARMS[(i + shift) % 5] for i in (0, 1, 4, 2, 3)]
        for arm in row[::(-1 if block % 2 else 1)]:
            yield block + 1, arm


def expected_sum(n, steps):
    # Each iteration computes f^steps(i) mod 2^32 for affine f.
    a, b = 1, 0
    for _ in range(steps):
        a, b = (1664525 * a) & 0xffffffff, (1664525 * b + 1013904223) & 0xffffffff
    return (a * n * (n - 1) // 2 + b * n) & 0xffffffff


def config(path):
    return dict(re.findall(r"^CONFIG_(\w+)=(.+)$", path.read_text(), re.M))


def validate_env(out, m):
    images = m["images"]
    require(set(images) == set(ARMS) and m["blocks"] >= 1, "image arms or blocks")
    require(m["append"] == ARGS and m["smp"] == SMP and m["accel"] == "tcg", "guest protocol")
    require(len(m["host_cpus"]) >= 2 and len(set(m["host_cpus"])) == len(m["host_cpus"]), "host CPU mask")
    shared = None
    require(len({im["initrd_sha256"] for im in images.values()}) == 1 and
            len({im["source_id"] for im in images.values()}) == 1 and
            len({im["kernel_sha256"] for im in images.values()}) == len(ARMS), "source, initrd or image identity")
    for arm, im in images.items():
        path = out / (arm + ".config")
        require(sha(path) == im["config_sha256"], "altered config " + arm)
        for key in ("source_id", "kernel_sha256", "initrd_sha256", "config_sha256"):
            require(re.fullmatch("[0-9a-f]{64}", im[key]), arm + " " + key)
        cfg = config(path)
        require(all(cfg.get(k) == "y" for k in ("FUTEX_PI", "RT_MUTEXES", "SMP", "PREEMPT")), "common config")
        require(cfg.get("NR_CPUS") == "2" and not any(cfg.get(k) == "y" for k in
                ("PREEMPT_RT", "SCHED_PROXY_EXEC", "SCHED_CLASS_EXT", "PROVE_LOCKING", "DEBUG_MUTEXES",
                 "DEBUG_RT_MUTEXES", "DEBUG_RWSEMS", "LOCK_STAT")), "unsupported guest config")
        bits = "".join("1" if cfg.pop(k, "n") == "y" else "0" for k in FLAGS)
        require(bits == BITS[arm], "unexpected config " + arm)
        if shared is not None:
            require(cfg == shared, f"{arm} extra config delta " + str(set(cfg.items()) ^ set(shared.items())))
        shared = cfg


def percentile(data, q):
    return sorted(data)[math.ceil(len(data) * q / 100) - 1]


def decode(out, m, block, arm, index):
    stem = f"{block:02}-{arm}"
    meta = json.loads((out / (stem + ".json")).read_text())
    serial = out / (stem + ".serial.txt")
    require(meta["serial_sha256"] == sha(serial) and meta["status"] == "exited" and meta["returncode"] == 0,
            stem + " missing boot, watchdog or serial hash mismatch")
    require((meta["block"], meta["arm"], meta["index"]) == (block, arm, index), stem + " boot order")
    im = m["images"][arm]
    expected_cmd = ["taskset", "-c", ",".join(map(str, m["host_cpus"])), *m["qemu_args"],
                    "-kernel", im["kernel"], "-initrd", im["initrd"], "-append", ARGS]
    require(meta["command"] == expected_cmd, stem + " command")
    for flag, value in (("-accel", "tcg"), ("-smp", SMP), ("-cpu", "max"), ("-nic", "none"), ("-m", "384M")):
        require(expected_cmd.count(flag) == 1 and expected_cmd[expected_cmd.index(flag)+1] == value, flag)
    text = serial.read_text(errors="replace")
    require(not FAULT.search(text) and not re.search("soft lockup|detected stalls|sleeping function called", text, re.I),
            stem + " guest diagnostics")
    for marker in ("P63P done", "P63_POWEROFF", "reboot: Power down", "P63P cfg " + " ".join(BITS[arm])):
        require(text.count(marker) == 1, stem + " " + marker)
    clocks = re.findall(r"P63P guest 6\.18\.0 0-1 (\S+)", text)
    require(clocks == ["hpet"] and
            re.findall(r"clocksource: Switched to clocksource (\S+)", text) == ["hpet"] and
            text.index("Switched to clocksource hpet") < text.index("P63P cfg"),
            stem + " guest clock/topology/release")
    events = [ln.split("P63P ", 1)[1].split() for ln in text.splitlines() if "P63P " in ln]
    rows = []
    for kind in CASES:
        for load, (count, work) in LOADS.items():
            header = [e for e in events if e[:3] == ["case", kind, load]]
            require(len(header) == 1, stem + " case header")
            nr, wall, check = map(int, header[0][3:])
            require((nr, check) == (count, expected_sum(count, work)) and wall > 0, stem + " work / time")
            waits = []
            boosts = overlaps = medium_finished = 0
            for e in events:
                if e[:3] != ["raw", kind, load]:
                    continue
                require(int(e[3]) == len(waits) and len(e[4:]) == 8, stem + " sample order")
                for encoded in e[4:]:
                    fields = list(map(int, encoded.split(":")))
                    wait = fields[0]
                    require(wait >= 0 and len(fields) == (1 if load == "solo" else 5), stem + " sample shape")
                    if load == "inversion":
                        _, owner, mid_start, mid_end, prio = fields
                        feature_enabled = BITS[arm][CASES.index(kind)] == "1"
                        require(0 <= owner <= wait and -wall <= mid_start < mid_end <= wall and
                                (prio == 89 or (prio == 19 and feature_enabled)) and
                                (kind != "rwlock" or feature_enabled or mid_start >= owner),
                                f"{stem} {kind} bad handoff {encoded}")
                        boosts += int(prio == 19)
                        overlaps += int(mid_start < owner and mid_end > 0)
                        medium_finished += int(mid_end <= owner)
                    waits.append(wait)
            require(len(waits) == count and 0 < sum(waits) <= wall, stem + " incomplete time distribution")
            rows.append(dict(block=block, arm=arm, kind=kind, load=load, count=count, checksum=check,
                             wall_ns=wall, rounds_per_s=1e9 * count / wall,
                             p50_ns=percentile(waits, 50), p95_ns=percentile(waits, 95),
                             p99_ns=percentile(waits, 99), max_ns=max(waits), clocksource=clocks[0],
                             boosted=boosts if load == "inversion" else "",
                             medium_interval_overlap=overlaps if load == "inversion" else "",
                             medium_done_before_release=medium_finished if load == "inversion" else ""))
    require(len(events) == 3 + sum(1 + count // 8 for count, _ in LOADS.values()) * len(CASES),
            stem + " unknown or duplicated fixture record")
    return rows


def replay(out):
    m = json.loads((out / "run.json").read_text())
    validate_env(out, m)
    rows = []
    for index, (block, arm) in enumerate(order(m["blocks"]), 1):
        rows.extend(decode(out, m, block, arm, index))
    require(len({row["clocksource"] for row in rows}) == 1, "guest clocksource drift")
    write_csv(out / "boots.csv", rows)
    keyed = {(r["block"], r["arm"], r["kind"], r["load"]): r for r in rows}
    pairs, summary = [], []
    for kind, (off, on) in COMPARISONS.items():
        for load in LOADS:
            for metric in METRICS:
                contrasts = []
                for block in range(1, m["blocks"] + 1):
                    a, b = (keyed[block, arm, kind, load][metric] for arm in (off, on))
                    require(a > 0, "zero comparison denominator")
                    contrasts.append(dict(block=block, kind=kind, load=load, metric=metric,
                                          off_arm=off, on_arm=on, off=a, on=b, delta_pct=(b / a - 1) * 100))
                pairs.extend(contrasts)
                diffs = [p["delta_pct"] for p in contrasts]
                summary.append(dict(kind=kind, load=load, metric=metric, blocks=len(contrasts),
                                    off_median=statistics.median(p["off"] for p in contrasts),
                                    on_median=statistics.median(p["on"] for p in contrasts),
                                    paired_pct_median=statistics.median(diffs),
                                    paired_pct_min=min(diffs), paired_pct_max=max(diffs),
                                    on_greater=sum(d > 0 for d in diffs)))
    write_csv(out / "pairs.csv", pairs)
    write_csv(out / "summary.csv", summary)
    print(f"{len(rows)//8} valid boots, {len(rows)} workload distributions; "
          f"{sum(r['count'] for r in rows)} raw timed rounds", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lab", type=Path)
    parser.add_argument("--blocks", type=int, default=10)
    parser.add_argument("--host-cpus", default="16,18,20,22")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.replay:
        return replay(out)
    require(args.lab and args.blocks > 0, "supply --lab and positive --blocks")
    cpus = [int(s) for s in args.host_cpus.split(",")]
    require(set(cpus) <= os.sched_getaffinity(0), "host CPU affinity unavailable")
    lab = args.lab.resolve()
    out.mkdir(parents=True, exist_ok=False)
    qemu, env, version = qemu_command(lab, "tcg")
    imgs = {arm: image(lab, arm, out) for arm in ARMS}
    m = dict(images=imgs, blocks=args.blocks, qemu_version=version, qemu_args=qemu,
             host=platform.uname()._asdict(), host_cpus=cpus, accel="tcg", smp=SMP, append=ARGS,
             order="Williams, five treatments, reversed alternating blocks", watchdog_seconds=60,
             runner_sha256=sha(Path(__file__)), fixture_sha256=sha(HERE / "fixture.c"),
             started_utc=datetime.now(timezone.utc).isoformat())
    validate_env(out, m)
    write_json(out / "run.json", m)
    for index, (block, arm) in enumerate(order(args.blocks), 1):
        stem = f"{block:02}-{arm}"
        raw = out / (stem + ".serial.txt")
        im = imgs[arm]
        cmd = ["taskset", "-c", ",".join(map(str, cpus)), *qemu, "-kernel", im["kernel"],
               "-initrd", im["initrd"], "-append", ARGS]
        info = dict(index=index, block=block, arm=arm, command=cmd, status="running",
                    started_utc=datetime.now(timezone.utc).isoformat(), host_loadavg=os.getloadavg())
        meta = out / (stem + ".json")
        write_json(meta, info)
        print("boot", stem, flush=True)
        start = time.monotonic()
        with raw.open("xb") as fd:
            try:
                res = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=fd,
                                     stderr=subprocess.STDOUT, timeout=m["watchdog_seconds"])
                info.update(status="exited", returncode=res.returncode)
            except subprocess.TimeoutExpired:
                info.update(status="watchdog", returncode=None)
        info.update(host_elapsed_s=time.monotonic()-start, serial_sha256=sha(raw))
        write_json(meta, info)
        decode(out, m, block, arm, index)
    replay(out)


if __name__ == "__main__":
    main()
