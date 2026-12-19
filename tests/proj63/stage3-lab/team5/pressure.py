#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the predeclared pressure series under the owner's lease or replay it."""
import argparse
import csv
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
T = LAB / "repo/tests/proj63/stage3"
sys.path[:0] = [str(T), str(T.parent / "latency16")]
import pressure_check as pc
from boot import QEMU, BIOS

PREFIX = os.getenv("KA_PRESS_PREFIX", "press02")
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", PREFIX):
    raise SystemExit("KA_PRESS_PREFIX must be a build-directory basename, e.g. press02")
OUT = HERE / PREFIX
CONFIGS = {"N": "00000", "W": "01000", "R": "01100"}
KEYS = ["MUTEX_PI", "RWSEM_PI", "RWSEM_READER_PI", "RWLOCK_PI", "RWLOCK_READER_PI"]
ORDERS = ["NWR", "WRN", "RNW", "NRW", "RWN", "WNR"]
PLAN = HERE / "schedule.tsv"
INITRD = LAB / "busy.cpio"


def check(test, msg):
    if not test:
        raise ValueError(msg)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(x):
    return json.dumps(x, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def write_once(p, data):
    if p.exists():
        check(p.read_text() == data, "changed input or result: " + str(p))
    else:
        with p.open("x") as f:
            f.write(data)


def schedule():
    with PLAN.open() as f:
        actual = [tuple(row) for row in list(csv.reader(f, delimiter="\t"))[1:]]
    rows = [(f"B{b}", a, "3") for b, group in enumerate(ORDERS, 1) for a in group]
    rows += [(f"E{b}", "R", "2") for b in range(1, 7)]
    expect = [(f"{i:02}", *r) for i, r in enumerate(rows, 1)]
    check(actual == expect, "unexpected schedule")
    return actual


def build(arm):
    return LAB / f"{PREFIX}-{arm}"


def bind():
    sources = {}
    for name in ("functional.sha256", "lock-files.sha256"):
        for s in (LAB / "candidate" / name).read_text().splitlines():
            h, fn = s.split()
            sources.setdefault(fn, h)
    platform = {"initrd": digest(INITRD), "qemu": digest(QEMU), "bios": digest(BIOS)}
    tools = {p.name: digest(p) for p in (PLAN, T/"pressure.c", T/"guest.py",
             T/"pressure_check.py", T.parent/"latency16/boot.py", T/"stage.sh", T/"debug.config")}
    arms = {}
    for arm, bits in CONFIGS.items():
        path = build(arm)
        h = {}
        for line in (path/"files.sha256").read_text().splitlines():
            expected, name = line.split()
            check(name == Path(name).name and name not in h, "bad manifest entry")
            h[name] = digest(path / name)
            check(expected == h[name], f"{arm} {name}: manifest mismatch")
        check(h["ka3_pressure.c"] == tools["pressure.c"], f"{arm} fixture differs")
        for name in ("rwsem.c", "rwbase_rt.c", "rtmutex.c"):
            check(h[name] == sources["kernel/locking/" + name], f"{arm} {name} differs")
        objects = re.findall(r"ka3_\w+\.o", (path/"Makefile").read_text())
        check(objects == ["ka3_pressure.o"], f"{arm} fixture set {objects}")
        cfg = (path/".config").read_text().splitlines()
        def flag(name):
            token = "CONFIG_" + name
            if token + "=y" in cfg:
                return "y"
            if "# " + token + " is not set" in cfg:
                return "n"
            return "absent"
        flags = {k: flag("PROJ63_" + k) for k in KEYS}
        check("".join(str(int(flags[k] == "y")) for k in KEYS) == bits, f"{arm}: wrong PI config")
        check(flag("SMP") == "y" and not any(flag(k) == "y" for k in
              ("PREEMPT_RT", "DEBUG_LOCK_ALLOC", "PROVE_LOCKING", "DETECT_HUNG_TASK_BLOCKER",
               "BPF_SYSCALL", "FTRACE", "KPROBES")), f"{arm}: debugging/RT/tracing differs")
        arms[arm] = dict(kernel=h["bzImage"], config=h[".config"], flags=flags,
                         hashes=h, manifest=digest(path/"files.sha256"),
                         checkout=(path/"checkout").read_text().strip(),
                         worktree=(path/"worktree").read_text().splitlines(),
                         built=(path/"built").read_text().strip(), path=str(path))
    check(len({x["kernel"] for x in arms.values()}) == 3, "image overlap")
    return dict(arms=arms, tools=tools, platform=platform)


def verify(path, arm, mode, info, images):
    r = pc.boot(path, images)
    check((r["arm"], r["mode"]) == (arm, int(mode)), f"{path} wrong arm or mode")
    check(all(r[k] == v for k,v in info["platform"].items()), f"{path} platform differs")
    meta = pc.read_json(path/"result.json")
    for opt, item in (("-kernel", build(arm)/"bzImage"), ("-initrd", INITRD), ("-bios", BIOS)):
        cmd = meta["cmd"]
        check(cmd.count(opt) == 1 and cmd[cmd.index(opt)+1] == str(item), f"{path} {opt}")
    check(cmd[0] == str(QEMU) and meta["required"] == ["KA_PRESSURE END"], "guest launcher")
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("plan", "check", "run", "replay", "partial"))
    p.add_argument("--through", type=int, choices=range(1, 25), default=24,
                   help="pause after this ordinal, resume with run")
    a = p.parse_args()
    rows = schedule()
    if a.action == "plan":
        print(PLAN.read_text(), end="")
        return
    info = bind()
    images = {k: v["kernel"] for k,v in info["arms"].items()}
    print("verified images", images)
    if a.action == "check":
        print(dump(info))
        return
    start = a.action == "run"
    if start:
        check(Path("/proc/self/fd/9").samefile(Path.home()/".cache/kernadapt-proj63/host-heavy.lock"),
              "missing fd9 lease")
        check(set(range(0, 13, 2)).issubset(os.sched_getaffinity(0)), "missing CPUs")
        OUT.mkdir(exist_ok=True)
        write_once(OUT / "inputs.json", dump(info))
        write_once(OUT / "schedule.tsv", PLAN.read_text())
        write_once(OUT / "host-boot", Path("/proc/sys/kernel/random/boot_id").read_text())
    else:
        check((OUT / "inputs.json").read_text() == dump(info), "manifest changed")
        check((OUT / "schedule.tsv").read_bytes() == PLAN.read_bytes(), "plan changed")
    prior = []
    for i, group, arm, mode in rows:
        if int(i) > a.through and start:
            break
        dest = OUT / f"{i}-{group}-{arm}"
        if not dest.exists():
            if a.action == "partial":
                break
            check(start, f"missing {dest}")
            cmd = ["python3", "-B", str(T/"guest.py"), str(build(arm)/"bzImage"),
                   str(INITRD), str(dest), "6", "ka_pressure="+mode, "KA_PRESSURE END"]
            print(datetime.datetime.now().astimezone().isoformat(), *cmd)
            ret = subprocess.run(cmd)
            write_once(OUT / (dest.name+".rc"), str(ret.returncode)+"\n")
            ret.check_returncode()
        check((OUT/(dest.name+".rc")).read_text() == "0\n", "failed or interrupted " + str(dest))
        r = verify(dest, arm, mode, info, images)
        check(r["boot"] == digest(OUT/"host-boot"), "wrong host boot")
        check(not prior or prior[-1][1] <= r["start"], "order or overlap")
        prior.append((dest, r["end"]))
        print(f"validated {dest.name} mode={mode} serial={r['serial_sha256'][:12]}")
    n = len(prior)
    check(n > 0, "no records")
    paths = [x[0] for x in prior]
    report = pc.analyze(paths, images, n == len(rows))
    result = OUT / ("matrix.json" if n == len(rows) else f"partial-{n:02}.json")
    write_once(result, dump(report))
    print(f"{n}/{len(rows)} checked -> {result}")


if __name__ == "__main__":
    main()
