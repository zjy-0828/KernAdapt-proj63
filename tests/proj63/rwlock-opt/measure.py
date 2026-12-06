#!/usr/bin/env python3
"""Contemporaneous, balanced 2x2 cold boots with the unchanged fixed-work fixture."""
import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "perf-vm"))
import measure as original

ARMS = ("oldoff", "oldon", "newoff", "newon")
SWITCH = {"oldoff": "rwsem", "oldon": "rwlock", "newoff": "rwsem", "newon": "rwlock"}
# The serial decoder checks the observed feature bits against these exact arms.
original.BITS.update({arm: original.BITS[key] for arm, key in SWITCH.items()})
require = original.require
write_json = original.write_json
sha = original.sha
SOURCE_FILES = ("include/linux/proj63_thread_rwlock.h", "kernel/locking/rwbase_rt.c",
                "kernel/locking/rwsem.c", "kernel/locking/rtmutex.c",
                "kernel/locking/proj63_perf_fixture.c")


def order(blocks):
    for block in range(blocks):
        shift = block // 2 % 4
        row = [ARMS[(i + shift) % 4] for i in (0, 1, 3, 2)]
        for arm in row[::(-1 if block % 2 else 1)]:
            yield block + 1, arm


def environment(out, m):
    images = m["images"]
    require(set(images) == set(ARMS) and m["blocks"] > 0, "images/blocks")
    require(m["append"] == original.ARGS and m["smp"] == original.SMP and m["accel"] == "tcg", "guest protocol")
    require(m["host_cpus"] == [16, 18, 20, 22], "different host mask")
    require(len({i["initrd_sha256"] for i in images.values()}) == 1, "initrd mismatch")
    ids = [images[a]["source_id"] for a in ARMS]
    require(ids[0] == ids[1] and ids[2] == ids[3] and ids[0] != ids[2], "version source mismatch")
    for old, new in zip(ARMS[:2], ARMS[2:]):
        require(images[old]["config_sha256"] == images[new]["config_sha256"], "version config mismatch")
    cfgs = {}
    for arm in ARMS:
        path = out / (arm + ".config")
        require(sha(path) == images[arm]["config_sha256"], "altered config " + arm)
        cfg = original.config(path)
        require(all(cfg.get(k) == "y" for k in ("FUTEX_PI", "RT_MUTEXES", "SMP", "PREEMPT")), arm)
        require(cfg.get("NR_CPUS") == "2" and not any(cfg.get(k) == "y" for k in
                ("PREEMPT_RT", "LOCK_STAT", "SCHED_PROXY_EXEC", "DEBUG_MUTEXES", "DEBUG_RWSEMS",
                 "DEBUG_RT_MUTEXES", "PROVE_LOCKING")), arm + " changed instrumentation")
        observed = "".join("1" if cfg.pop(k, "n") == "y" else "0" for k in original.FLAGS)
        require(observed == original.BITS[arm], arm + " feature bits")
        cfgs[arm] = cfg
    require(all(cfgs[a] == cfgs["oldoff"] for a in ARMS), "extra Kconfig delta")
    for version in ("old", "new"):
        require(images[version+"off"]["kernel_sha256"] != images[version+"on"]["kernel_sha256"],
                "identical off/on images")
    hashes = m["source_files"]
    require(all(set(hashes[v]) == set(SOURCE_FILES) for v in ("old", "new")), "source manifest")
    require(hashes["old"][SOURCE_FILES[-1]] == hashes["new"][SOURCE_FILES[-1]] == m["fixture_sha256"],
            "fixed workload changed")
    changed = {k for k in SOURCE_FILES if hashes["old"][k] != hashes["new"][k]}
    require(changed == set(SOURCE_FILES[:3]), "unexpected source difference")


def analyze(out):
    m = json.loads((out / "run.json").read_text())
    environment(out, m)
    rows = []
    serials = set()
    for index, (block, arm) in enumerate(order(m["blocks"]), 1):
        rows.extend(original.decode(out, m, block, arm, index))
        serials.add(sha(out / f"{block:02}-{arm}.serial.txt"))
    require(len(serials) == m["blocks"] * len(ARMS), "duplicate boot")
    original.write_csv(out / "boots.csv", rows)
    lookup = {(r["block"], r["arm"], r["kind"], r["load"]): r for r in rows}
    paired, summaries = [], []
    for kind in original.CASES:
        for load in original.LOADS:
            for metric in original.METRICS:
                contrasts = []
                for block in range(1, m["blocks"] + 1):
                    values = {a: lookup[block, a, kind, load][metric] for a in ARMS}
                    require(all(v > 0 for v in values.values()), "zero denominator")
                    old = values["oldon"] / values["oldoff"]
                    new = values["newon"] / values["newoff"]
                    row = dict(block=block, kind=kind, load=load, metric=metric, **values,
                               old_gap=(old-1)*100, new_gap=(new-1)*100,
                               on_change=(values["newon"]/values["oldon"]-1)*100,
                               off_change=(values["newoff"]/values["oldoff"]-1)*100,
                               ratio_of_ratios=(new/old-1)*100)
                    contrasts.append(row)
                paired.extend(contrasts)
                row = dict(kind=kind, load=load, metric=metric, blocks=len(contrasts))
                for key in (*ARMS, "old_gap", "new_gap", "on_change", "off_change", "ratio_of_ratios"):
                    values = [c[key] for c in contrasts]
                    row[key] = statistics.median(values)
                    if key not in ARMS:
                        row[key+"_min"] = min(values)
                        row[key+"_max"] = max(values)
                        row[key+"_negative"] = sum(v < 0 for v in values)
                summaries.append(row)
    original.write_csv(out / "pairs.csv", paired)
    original.write_csv(out / "summary.csv", summaries)
    print(f"{len(serials)} valid boots, {len(rows)} distributions, {sum(r['count'] for r in rows)} timed rounds")


def now():
    return datetime.now(timezone.utc).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--old", type=Path)
    p.add_argument("--new", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--blocks", type=int, default=10)
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    out = a.out.resolve()
    if a.replay:
        return analyze(out)
    require(a.old and a.new and a.blocks >= 1, "supply --old --new --blocks")
    cpus = [16, 18, 20, 22]
    require(set(cpus) <= os.sched_getaffinity(0), "unavailable CPUs")
    labs = {"old": a.old.resolve(), "new": a.new.resolve()}
    out.mkdir(parents=True, exist_ok=False)
    images = {}
    for arm in ARMS:
        key = SWITCH[arm]
        with tempfile.TemporaryDirectory(dir=out) as scratch:
            stage = Path(scratch)
            images[arm] = original.image(labs[arm[:3]], key, stage)
            (stage / (key+".config")).replace(out / (arm+".config"))
    cmd0, env, version = original.qemu_command(labs["old"], "tcg")
    hashes = {v: {k: sha(lab / "source" / k) for k in SOURCE_FILES} for v, lab in labs.items()}
    m = dict(images=images, blocks=a.blocks, source_files=hashes, host_cpus=cpus, accel="tcg",
             smp=original.SMP, append=original.ARGS, qemu_args=cmd0, qemu_version=version,
             host=platform.uname()._asdict(), watchdog_seconds=60, started_utc=now(),
             order="forward/reverse rotating four-treatment rows", runner_sha256=sha(Path(__file__)),
             decoder_sha256=sha(Path(original.__file__)), fixture_sha256=sha(HERE.parent/"perf-vm"/"fixture.c"))
    environment(out, m)
    write_json(out / "run.json", m)
    for index, (block, arm) in enumerate(order(a.blocks), 1):
        stem = f"{block:02}-{arm}"
        im = images[arm]
        cmd = ["taskset", "-c", "16,18,20,22", *cmd0, "-kernel", im["kernel"],
               "-initrd", im["initrd"], "-append", original.ARGS]
        raw, meta = out/(stem+".serial.txt"), out/(stem+".json")
        info = dict(index=index, block=block, arm=arm, command=cmd, started_utc=now(),
                    host_loadavg=os.getloadavg(), status="running")
        write_json(meta, info)
        print("boot", stem, flush=True)
        start = time.monotonic()
        with raw.open("xb") as fd:
            try:
                r = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=fd,
                                   stderr=subprocess.STDOUT, timeout=60)
                info.update(status="exited", returncode=r.returncode)
            except subprocess.TimeoutExpired:
                info.update(status="watchdog", returncode=None)
        info.update(host_elapsed_s=time.monotonic()-start, serial_sha256=sha(raw))
        write_json(meta, info)
        original.decode(out, m, block, arm, index)
    analyze(out)


if __name__ == "__main__":
    main()
