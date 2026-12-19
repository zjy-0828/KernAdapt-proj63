#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run under the scheduler's fd 9, or independently replay #15 without --run."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from overlay import (ARCHIVE, ARMS, CONFIG, LEGACY, PATCHES, PROGRESS, ROOT, STAGE,
                     digest, prepare, require)

BUSY = "4c6ab30db716b46bac6abb164e38cfb4b70c35fbd714ae872e793cb8eff86cc6"
QEMU = "5ed3c1bb3c9b40aa56d736c03e0d4510749d17c73669219e97a92c8bd70ee66b"
BIOS = "8f27163afee12e1334fa44b108a4bcce81ec06fb3261fbaa8e2543933933f110"
FILES = ("bzImage", "System.map", ".config", "embedded.config", "source.json", "ka15.c")
BAD = re.compile(r"\bBUG:|WARNING:|Oops:|Kernel panic|Call Trace:|\bFAIL\b|possible .*locking|"
                 r"bad unlock balance|inconsistent lock state|INFO: task .* blocked|"
                 r"scheduling while atomic|turning off the locking correctness validator|"
                 r"sleeping function called|soft lockup|hard LOCKUP|detected stalls", re.I)


def load(path):
    return json.loads(path.read_text())


def save(path, data):
    with path.open("x") as out:
        print(json.dumps(data, indent=2, sort_keys=True), file=out)


def project(arm):
    enabled = set()
    if arm != "rt":
        enabled.update(("PROJ63_RWSEM_PI", "PROJ63_RWLOCK_PI"))
    if arm in PROGRESS:
        enabled.add("PROJ63_RWSEM_READER_PI")
    if arm == "observe":
        enabled.add("PROJ63_THREAD_RWLOCK_OBSERVE")
    return enabled


def config(path, arm):
    lines = path.read_text().splitlines()
    keys = [x.split("=", 1)[0] for x in lines if x.startswith("CONFIG_")]
    require(len(keys) == len(set(keys)), "ambiguous config")
    yes = {x[7:-2] for x in lines if x.startswith("CONFIG_") and x.endswith("=y")}
    proj = {x[7:].split("=")[0] for x in lines if x.startswith("CONFIG_PROJ63_")}
    require(proj == project(arm) and proj <= yes, f"{arm}: {proj}")
    common = set(("X86_64 SMP IKCONFIG PREEMPT PREEMPT_COUNT RT_MUTEXES PROVE_LOCKING "
                  "LOCKDEP DEBUG_LOCK_ALLOC DEBUG_RT_MUTEXES DEBUG_ATOMIC_SLEEP").split())
    require(common <= yes and "LOCK_STAT" not in yes, f"unexpected debug config {common-yes}")
    require(("PREEMPT_RT" in yes) == (arm == "rt") and
            ("DEBUG_RWSEMS" in yes) == (arm != "rt"), "kernel type")


def build(folder, arm, archive, jobs):
    folder.mkdir(parents=True, exist_ok=False)
    tree, obj = folder/"linux", folder/"obj"
    tree.mkdir()
    obj.mkdir()
    env = dict(os.environ, LC_ALL="C", KBUILD_BUILD_USER="proj63", KBUILD_BUILD_HOST="ka15",
               KBUILD_BUILD_VERSION="1", KBUILD_BUILD_TIMESTAMP="2026-12-20 00:00:00 UTC")
    log = folder/"build.log"
    steps = []

    def command(argv, output=None):
        args = list(map(str, argv))
        with log.open("ab") as stream:
            step = dict(args=args, begin=time.time_ns())
            status = subprocess.run(args, env=env, cwd=folder, stdout=output or stream, stderr=stream)
            step.update(end=time.time_ns(), rc=status.returncode)
            steps.append(step)
            with (folder/"build.jsonl").open("a") as receipt:
                print(json.dumps(step), file=receipt)
            status.check_returncode()

    command(["tar", "-xJf", archive, "--strip-components=1", "-C", tree])
    sources = prepare(tree, arm, tree, folder)
    require(sources == load(HERE/"sparse.json")[arm], "staged files differ from sparse review")
    save(folder/"source.json", sources)
    shutil.copyfile(tree/"kernel/locking/ka15.c", folder/"ka15.c")
    require(digest(STAGE/"debug.config") == CONFIG, "input configuration")
    text = (STAGE/"debug.config").read_text()
    lines = [line for line in text.splitlines() if not line.startswith(
        ("# CONFIG_PROJ63_", "CONFIG_PROJ63_", "CONFIG_PREEMPT_RT=", "# CONFIG_PREEMPT_RT "))]
    lines.extend("CONFIG_"+sym+"=y" for sym in sorted(project(arm)))
    lines.append("CONFIG_PREEMPT_RT=y" if arm == "rt" else "# CONFIG_PREEMPT_RT is not set")
    (obj/".config").write_text("\n".join(lines)+"\n")
    make = ["make", "-C", tree, f"O={obj}", "ARCH=x86_64"]
    command(make + ["olddefconfig"])
    config(obj/".config", arm)
    command(make + [f"-j{jobs}", "bzImage"])
    for name in (".config", "System.map", "arch/x86/boot/bzImage"):
        shutil.copyfile(obj/name, folder/Path(name).name)
    with (folder/"embedded.config").open("xb") as output:
        command(["bash", tree/"scripts/extract-ikconfig", folder/"bzImage"], output)
    require(digest(folder/".config") == digest(folder/"embedded.config"), "embedded config")
    for name, h in sources["diagnostic"].items():
        require(digest(tree/name) == h, name)
    save(folder/"built.json", dict(arm=arm, archive=ARCHIVE, steps=steps, config_input=CONFIG,
                                  files={name: digest(folder/name) for name in FILES}))


def verify_build(folder, arm):
    done = load(folder/"built.json")
    require(done["arm"] == arm and done["archive"] == ARCHIVE and done["config_input"] == CONFIG,
            "source identity")
    require({name: digest(folder/name) for name in FILES} == done["files"], "stale build")
    steps = [json.loads(x) for x in (folder/"build.jsonl").read_text().splitlines()]
    require(steps == done["steps"] and len(steps) == 4 and
            all(x["rc"] == 0 for x in steps), "build status")
    manifest = load(folder/"source.json")
    require(manifest == load(HERE/"sparse.json")[arm] and manifest["reverse_ok"] and
            manifest["patches"] == dict(PATCHES[:ARMS[arm]]), "source matrix")
    require(digest(folder/"ka15.c") == digest(HERE/"ka15.c") ==
            manifest["diagnostic"]["kernel/locking/ka15.c"], "fixture revision")
    require(digest(folder/".config") == digest(folder/"embedded.config"), "embedded config")
    config(folder/".config", arm)
    syms = {parts[2] for line in (folder/"System.map").read_text().splitlines()
            if len(parts := line.split()) == 3 and parts[1] in ("t", "T")}
    require({"ka15_probe", "run_ka15", "down_write_killable", "downgrade_write"} <= syms, "map")
    for name in ("read_lock", "read_unlock", "write_lock", "write_unlock"):
        require(("proj63_thread_"+name in syms) == (arm == "observe"), name)
    require(("proj63_thread_down_write" in syms) == (arm in ("gate", "progress", "observe")),
            "typed gate")
    return done["files"]["bzImage"]


def serial(raw, arm, tag, cmdline):
    require(raw.count("Linux version 6.18.0 ") == raw.count("Lock dependency validator:") ==
            raw.count("Kernel command line: "+cmdline+"\n") == raw.count("KA_GUEST_DONE") == 1
            and raw.strip().endswith("KA_GUEST_DONE"), "incomplete serial")
    require(not BAD.search(raw), "kernel diagnostic")
    lines = [x.split("KA15 ", 1)[1] for x in raw.splitlines() if "KA15 " in x]
    require(len(lines) == 12, "event count")
    rt, pg, obs = int(arm == "rt"), int(arm in PROGRESS), int(arm == "observe")
    header = re.fullmatch(rf"BEGIN arm={arm} id={re.escape(tag)} rt={rt} typed={1-rt} "
                          rf"reader={pg} observe={obs} cpus=4 r=(\d+) w=(\d+) next=(\d+)", lines[0])
    require(header and len(set(header.groups())) == 3 and min(map(int, header.groups())) > 0,
            "worker identities")
    for i in range(1, 11):
        n = i * 100
        stale = n if arm in LEGACY else 0
        expected = (f"STEP n={n} positive={n} delayed={n} stale_target={stale} fast={n-stale} "
                    f"downgrade={n} grant={pg*n} cancel={n} guard_cancel={pg*n} retry={n} payload={2*n}")
        require(lines[i] == expected, lines[i])
    require(lines[-1] == f"END arm={arm} id={tag} rounds=1000 clean=1 lockdep=1", "endpoint")
    return {k: int(v) for k, v in (x.split("=") for x in lines[-2].split()[1:])}


def verify_guest(out, arm, kernel, params, required):
    origin, final = load(out/"identity.json"), load(out/"result.json")
    require(origin["ok"] is False and final == dict(origin, ok=True, end=final["end"], exit=0) and
            final["ok"] is True and final["start"] < final["end"], "guest exit")
    mono = load(out/"monotonic.json")
    require(mono["boot"] == final["boot"] and mono["clock"] == "CLOCK_MONOTONIC" and
            0 < mono["end"]-mono["start"] <= final["timeout"] * 10**9, "guest clock")
    cmd = final["cmd"]
    cmdline = "console=ttyS0,115200 loglevel=7 panic=-1 nokaslr " + params
    require(final["kernel"] == kernel and final["initrd"] == BUSY and final["qemu"] == QEMU and
            final["bios"] == BIOS and final["required"] == required and final["cpus"] == 4 and
            cmd[-2:] == ["-append", cmdline] and cmd[cmd.index("-smp")+1] == "4" and
            "pc,accel=kvm" in cmd and not (out/"stderr.log").read_bytes(), "guest identity")
    messages = [json.loads(x) for x in (out/"qmp.jsonl").read_text().splitlines()]
    require("QMP" in messages[0] and not any("error" in x for x in messages), "QMP")
    pairs = [x for x in messages if "id" in x]
    require(len(pairs) == 12, "QMP commands")
    for i, op in enumerate("qmp_capabilities query-status query-kvm query-cpus-fast cont quit".split()):
        a, b = pairs[i*2:i*2+2]
        require(a["execute"] == op and a["id"] == b["id"] == i+1 and "return" in b, op)
    events = [x for x in messages if "event" in x]
    require([x["event"] for x in events] == ["RESUME", "SHUTDOWN"] and
            events[-1]["data"]["reason"] == "host-qmp-quit" and
            pairs[3]["return"]["running"] is False and pairs[5]["return"]["enabled"] is True, "KVM")
    cpus = pairs[7]["return"]
    require(sorted(x["cpu-index"] for x in cpus) == [0, 1, 2, 3], "CPUs")
    pins = {str(x["thread-id"]): 2*x["cpu-index"]+2 for x in cpus}
    before, after = (load(out/f"schedstat.{phase}.json") for phase in ("before", "after"))
    require(len(pins) == 4 and len(before) == 5 and
            pins.keys() < before.keys() == after.keys(), "thread identity")
    for records in (before, after):
        for tid, record in records.items():
            require(record["affinity"] == [record["cpu"]] == [pins.get(tid, 0)], "affinity")
    counters = serial((out/"serial.log").read_text(), arm, out.name, cmdline)
    return dict(arm=arm, id=out.name, kernel=kernel, serial=digest(out/"serial.log"),
                counters=counters, clock=mono, start=origin["start"], end=final["end"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    parser.add_argument("--arm", action="append", choices=ARMS)
    parser.add_argument("--run", action="store_true", help="requires the scheduler's fd 9")
    parser.add_argument("--through", type=int, choices=range(1, 21), default=20)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--archive", type=Path,
                        default=Path.home()/"proj63-runtime/cache/linux-6.18.tar.xz")
    parser.add_argument("--initrd", type=Path, default=ROOT.parent/"busy.cpio")
    args = parser.parse_args()
    arms = args.arm or list(ARMS)
    lab = args.lab.resolve()
    require(len(arms) == len(set(arms)) and args.jobs > 0, "duplicate arm or job count")
    require(re.fullmatch(r"[A-Za-z0-9_.-]{1,36}", lab.name), "short ASCII batch name")
    if args.run:
        require(os.path.samefile("/proc/self/fd/9", Path.home()/".cache/kernadapt-proj63/host-heavy.lock"),
                "missing lease")
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(digest(args.initrd) == BUSY and digest(args.archive) == ARCHIVE, "runtime inputs")
        sys.path.insert(0, str(STAGE))
        from guest import boot, BIOS as bios, QEMU as qemu
        require(digest(qemu) == QEMU and digest(bios) == BIOS, "KVM inputs")
    results, images = [], {}
    for arm in arms:
        folder = lab/arm
        if args.run and not folder.exists():
            print(f"building {folder}", file=sys.stderr, flush=True)
            build(folder, arm, args.archive.resolve(), args.jobs)
        images[arm] = kernel = verify_build(folder, arm)
        for i in range(1, args.through+1):
            tag = f"{lab.name}-{arm}-{i:02}"
            out = folder/"boots"/tag
            params = "ka15=" + tag
            required = [f"KA15 END arm={arm} id={tag} rounds=1000 clean=1 lockdep=1", "KA_GUEST_DONE"]
            if args.run and not out.exists():
                with contextlib.redirect_stdout(sys.stderr):
                    boot(out, folder/"bzImage", args.initrd.resolve(), 4, params, required, 120)
            try:
                results.append(verify_guest(out, arm, kernel, params, required))
            except Exception as exc:
                raise ValueError(f"check failed {out}") from exc
    require(len(set(images.values())) == len(arms), "cross-arm image reuse")
    require(len({x["serial"] for x in results}) == len(results), "duplicate serial")
    for host in {x["clock"]["boot"] for x in results}:
        spans = sorted((x["clock"]["start"], x["clock"]["end"]) for x in results
                       if x["clock"]["boot"] == host)
        require(all(a[1] < b[0] for a, b in zip(spans, spans[1:])), "overlapping boots")
    report = dict(arms=images, boots_per_arm=args.through, boots=len(results),
                  complete_matrix=set(arms) == set(ARMS) and args.through == 20,
                  stale_recipient_expected_only_for=list(LEGACY), records=results)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

