#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline independent review of the named stage3 joint03 build and serials.
AI assisted. No imports from the runner or existing test validators.
--soak requires a completed 1801 s run. Never promote a partial run.
"""
import argparse
import copy
import gzip
import hashlib
import json
import re
import struct
import subprocess
import zlib
from pathlib import Path

REV = "3bb97c39578cfba1c37c04f6898d26776f151a53"
IMAGE = "ba03e6538728c5a80654ca23eacb9ee9d70f74b961cce5860993e1001029557c"
INITRD = "4c6ab30db716b46bac6abb164e38cfb4b70c35fbd714ae872e793cb8eff86cc6"
BIOS = "8f27163afee12e1334fa44b108a4bcce81ec06fb3261fbaa8e2543933933f110"
QEMU = "5ed3c1bb3c9b40aa56d736c03e0d4510749d17c73669219e97a92c8bd70ee66b"
MANIFEST = "fc7057bf6fad7835f54d3eab5f82f527c70abcc581a2d41473036491725a0178"
VMLINUX = "3f3254aa707ebbca308e370bbeb151df8b15b58ee38bd06d62e186eafd44d182"
ARCHIVE = "c0bcd5ea7b99f4794c1944f5f0271f7a3d5d77b840b359c83ce612323700e789"
BUILD_LOG = "27888d151224a91f1853c1944904e9923d05a1ba900daf054dec369ddc6e5951"
BOOT = "6740a2fa4b85f5fabe9e4e7bdaf44e745ce86636756f63e30b5a6b846c3bfd83"
EXTRAS = "p63.guard=1 p63.chaincheck=1 p63.check=1 "
PREFIX = "console=ttyS0,115200 loglevel=7 panic=-1 nokaslr "
VERSION = "#1 SMP PREEMPT Sun Dec 20 05:09:08 CST 2026"
BAD = re.compile(r"WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|\bFAIL\b|"
                 r"circular locking|unlock balance|inconsistent lock state|"
                 r"INFO: task .* blocked|scheduling while atomic|possible recursive locking|"
                 r"soft lockup|hard LOCKUP|lockdep is turned off|turning off the locking|"
                 r"Disabling lock debugging|rcu: .*detected stalls|messages dropped", re.I)


def need(value, why):
    if not value:
        raise ValueError(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(p):
    return digest(p.read_bytes())


def extract(image):
    """Parse the x86 boot protocol offsets and the gzip IKCONFIG section."""
    need(image[0x202:0x206] == b"HdrS", "boot header")
    delta, size = struct.unpack_from("<II", image, 0x248)
    offset = ((image[0x1f1] or 4) + 1) * 512 + delta
    payload = image[offset:offset + size]
    elf = zlib.decompress(payload, 31)
    need(elf.startswith(b"\x7fELF") and elf.count(b"IKCFG_ST") == 1 and
         elf.count(b"IKCFG_ED") == 1, "unique IKCONFIG")
    return gzip.decompress(elf.split(b"IKCFG_ST")[1].split(b"IKCFG_ED")[0]), payload, elf


def bind(root):
    folder = root / "joint03"
    prep = root / "prepare03"
    obj = folder / "obj"
    for p in (folder, prep):
        need((p / "worktree").read_bytes() == b"" and (p / "checkout").read_text().strip() == REV,
             "clean checkout")
        need(sha(p / "boot-id") == BOOT, "host ID")
    need(sha(folder / "files.sha256") == MANIFEST, "known build manifest")
    files = {p: h for h, p in (line.split() for line in
                               (folder / "files.sha256").read_text().splitlines())}
    need(all(sha(folder / name) == h for name, h in files.items()), "build hash")
    need(files["bzImage"] == IMAGE and sha(root / "busy.cpio") == INITRD, "artifacts")
    need(sha(root / "logs/freeze03.log") == BUILD_LOG and
         (root / "logs/freeze03.rc").read_text().strip() == "0", "freeze log")
    need(sha(obj / "vmlinux") == VMLINUX and sha(obj / "kernel/locking/built-in.a") == ARCHIVE,
         "objects")
    for name in [".config", "System.map", "Module.symvers"]:
        need(sha(obj / name) == files[name], name)
    members = subprocess.check_output(["ar", "t", "kernel/locking/built-in.a"], cwd=obj,
                                      text=True).splitlines()
    fixtures = ["guard", "chain_check", "regress", "joint"]
    fixture_names = [f"kernel/locking/ka3_{f}.o" for f in fixtures]
    need([m for m in members if "ka3_" in m] == fixture_names and
         all(f"kernel/locking/{m}.o" in members for m in
             ("rtmutex_api", "rwsem", "mutex", "ww_rt_mutex", "lockdep")), "archive members")
    for f in fixtures:
        directory = "stage3" if f == "joint" else "latency16"
        path = f"tests/proj63/{directory}/{f}.c"
        blob = subprocess.check_output(["git", "-C", str(root / "repo"), "show", REV + ":" + path])
        need(digest(blob) == files[f"ka3_{f}.c"], path)
    expected = (root / "candidate/Makefile.F").read_bytes()
    expected += "".join(f"obj-y += ka3_{f}.o\n" for f in fixtures).encode()
    need(digest(expected) == files["Makefile"], "test overlay")
    for name in ["rwsem.c", "rtmutex.c", "rwbase_rt.c"]:
        need(sha(root / "candidate/linux/kernel/locking" / name) == files[name],
             "core differs from candidate " + name)
    boot = obj / "arch/x86/boot"
    need(sha(boot / "bzImage") == IMAGE, "object bzImage")
    cfg, payload, elf = extract((folder / "bzImage").read_bytes())
    need(payload == (boot / "compressed/vmlinux.bin.gz").read_bytes() and
         elf == (boot / "compressed/vmlinux.bin").read_bytes() and VERSION.encode() in elf,
         "ELF binding")
    need(cfg == (folder / ".config").read_bytes(), "embedded .config")
    lines = cfg.decode().splitlines()
    for item in ("SMP PREEMPT PREEMPT_COUNT DEBUG_RT_MUTEXES DEBUG_MUTEXES DEBUG_LOCK_ALLOC "
                 "PROVE_LOCKING LOCKDEP DEBUG_RWSEMS DEBUG_ATOMIC_SLEEP RT_MUTEXES FUTEX_PI "
                 "PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI PROJ63_RWLOCK_PI "
                 "PROJ63_RWLOCK_READER_PI").split():
        need(lines.count(f"CONFIG_{item}=y") == 1, item)
    for item in "PREEMPT_RT SCHED_PROXY_EXEC".split():
        need(f"# CONFIG_{item} is not set" in lines, item)
    symbols = (folder / "System.map").read_text()
    # Linux x86-64: mutex.rtmutex at +0, rw_semaphore.rwbase at +0,
    # rwbase_rt.rtmutex at +8 after the 4-byte readers field and alignment.
    def symbol(s):
        matches = re.findall(r"^([0-9a-f]+) d " + s + "$", symbols, re.M)
        need(len(matches) == 1, s)
        return f"{int(matches[0], 16) + (8 if s.endswith('_s') else 0):016x}"
    locks = {d: [symbol(a), symbol(b)] for d, a, b in
             (("MS", "outer_m", "inner_s"), ("SM", "outer_s", "inner_m"))}
    need(len(set(locks["MS"] + locks["SM"])) == 4, "disjoint lock pairs")
    return dict(rev=REV, files=files, boot_sha256=BOOT, initrd=INITRD, vmlinux=VMLINUX,
                payload=digest(payload), elf=digest(elf), embedded_config=digest(cfg),
                lock_bases=locks, objects=members, freeze_log=BUILD_LOG)


def check_qmp(data, cpu_count, start, end, before, after, media=None, strict_clock=True):
    need(not any("error" in r for r in data), "QMP error")
    calls = ["qmp_capabilities", "query-status", "query-kvm", "query-cpus-fast", "cont", "quit"]
    if media:
        calls.insert(3, "query-block")
    seq = [r for r in data if "event" not in r]
    need(len(seq) == 1 + 2 * len(calls) and "QMP" in seq[0], "QMP structure")
    answers = {}
    for i, call in enumerate(calls, 1):
        req, ans = seq[i*2-1:i*2+1]
        need(req.get("execute") == call and req.get("id") == ans.get("id") == i
             and "return" in ans, "QMP " + call)
        answers[call] = ans["return"]
    need(answers["query-status"]["running"] is False and
         answers["query-kvm"] == {"enabled": True, "present": True}, "KVM")
    if media:
        device, = answers["query-block"]
        disk = device["inserted"]
        need(device["device"] == "udfdisk" and disk["ro"] is True and
             disk["file"] == media and disk["drv"] == "raw", "read-only UDF medium")
    events = [row for row in data if "event" in row]
    need([row["event"] for row in events] == ["RESUME", "SHUTDOWN"] and
         events[1]["data"] == {"guest": False, "reason": "host-qmp-quit"}, "QMP event order")
    times = [e["timestamp"]["seconds"] * 10**9 + e["timestamp"]["microseconds"] * 1000
             for e in events]
    need(start <= times[0] and times[1] <= end, "QMP timestamps outside invocation")
    if strict_clock:
        need(times[0] < times[1], "QMP timestamp")
    cpus = answers["query-cpus-fast"]
    need(len(cpus) == cpu_count and sorted(c["cpu-index"] for c in cpus) == list(range(cpu_count))
         and all(c["target"] == "x86_64" for c in cpus), "QMP vCPUs")
    mapping = {str(c["thread-id"]): 2 * c["cpu-index"] + 2 for c in cpus}
    need(len(mapping) == cpu_count and set(before) == set(after) and
         set(mapping) < set(before) and len(before) == cpu_count + 1, "thread IDs")
    main, = set(before) - set(mapping)
    mapping[main] = 0
    for tid, pin in mapping.items():
        for snap in [before[tid], after[tid]]:
            need(snap["cpu"] == pin and snap["affinity"] == [pin], "affinity")
        a, b = [list(map(int, snap[tid]["schedstat"].split())) for snap in [before, after]]
        need(len(a) == len(b) == 3 and a[0] < b[0] and all(x <= y for x, y in zip(a, b)),
             "scheduler counters")
    return times[1]-times[0], mapping


def common(lines):
    reference = [f"P63GUARD case={i} rc={rc} next={n} restored=1 exclusive=1"
                 for i, (rc, n) in enumerate([(-4, 1), (-4, 1), (0, 2), (0, 2)])]
    reference += ["P63GUARD count anon_last=1 cancel_sleep=1 next_sleep=1 next=1 clear=1"]
    match = re.fullmatch(r"P63GUARD race cancel=(\d+) acquire=(\d+)", lines[5])
    need(match and sum(map(int, match.groups())) == 32, "guard race")
    reference += [match[0], "P63GUARD PASS"]
    for case in [0, 1]:
        edges = [(1, 1, 79), (2, 2, 44), (3, 3, 19), (4, 3, 19), (4, 2, 44)]
        if case:
            edges += [(5, 1, 79)]
        for step, donor, p in edges:
            reference.append(f"P63CHAIN edge case={case} phase={step} donor={donor} "
                             f"owner_prio={p} bridge_prio={p} next={2 if donor == 3 else -1}")
        reference.append(f"P63CHAIN case={case} highest_rc=-4 second_rc={-4 if case else 0} "
                         f"x_after_a={79 if case else 44} x_order=1 second_order={0 if case else 2} "
                         "restored=1 clean=1 reusable=1")
    reference += ["P63CHAIN PASS",
                  "P63CHECK native rwlock read_write=1 preempt=1 irqsave=1 bh=1 restored=1",
                  "P63CHECK mutex cancel rc=-4 prio=120,59,24,59,120",
                  "P63CHECK rwsem cancel rc=-4 prio=120,59,24,59,120",
                  "P63CHECK rwsem downgrade shared=1 exclusive_after=1",
                  "P63CHECK progress reads=256 writes=256",
                  "P63CHECK typed readers=79,74 donor=24 restored=79,74", "P63CHECK PASS"]
    need(lines == reference, "common regression rows")
    return dict(rows=len(reference), guard_race_cancel=int(match[1]), guard_race_acquire=int(match[2]))


def parse_serial(raw, locks, seconds, append, cpus):
    need(not BAD.search(raw), "guest fault")
    need(raw.count("Linux version ") == 1 and "Linux version 6.18.0 " in raw and VERSION in raw,
         "serial kernel banner")
    cleaned = [re.sub(r"^\[\s*\d+\.\d+\] ", "", line) for line in raw.splitlines()]
    for row in ["Command line: " + append, "Kernel command line: " + append,
                "Hypervisor detected: KVM", f"smp: Brought up 1 node, {cpus} CPUs",
                "clocksource: Switched to clocksource kvm-clock",
                "Run /init as init process", "KA_GUEST_DONE"]:
        need(cleaned.count(row) == 1, "serial row " + row)
    need(cleaned[-1] == "KA_GUEST_DONE" and "Lock dependency validator:" in raw, "guest completion")
    markers = [s for s in cleaned if re.search(r"P63(?:GUARD|CHAIN|CHECK)|KA_JOINT", s)]
    start = f"KA_JOINT BEGIN seconds={seconds} cpus={cpus} lockdep=1"
    need(markers.count(start) == 1 and cleaned.index(start) > cleaned.index("Kernel command line: " + append),
         "joint begin")
    k = markers.index(start)
    if EXTRAS in append:
        base = common(markers[:k])
    else:
        need(k == 0 and seconds, "unexpected fixture set")
        base = None
    rows = markers[k+1:]
    need(len(rows) >= 5 and (len(rows) - 1) % 4 == 0 and
         cleaned.index(rows[-1]) < cleaned.index("Run /init as init process"), "incomplete tick group")
    m = re.fullmatch(r"KA_JOINT END rounds=(\d+) elapsed_ns=(\d+) restored=1", rows[-1])
    need(m, "joint end")
    total, duration = map(int, m.groups())
    need(total >= 100 and duration >= seconds * 10**9 and (seconds or total == 100), "completion budget")
    pids = None
    epoch = elapsed = 0
    ticks = []
    for pos in range(0, len(rows)-1, 4):
        group = rows[pos:pos+4]
        tick = re.fullmatch(r"KA_JOINT tick round=(\d+) elapsed_ns=(\d+)", group[3])
        need(tick, "clock")
        curr, ns = map(int, tick.groups())
        need(epoch < curr <= total and elapsed < ns <= duration and
             (curr == total) == (ns == duration), "tick sequence")
        need((not pos and curr == 1) or (pos and ns >= len(ticks) * 30 * 10**9),
             "tick timing")
        for j, direction in enumerate(["MS", "SM"]):
            a, b = locks[direction]
            item = re.fullmatch(f"KA_JOINT path={direction} round={curr} a={a} b={b} "
                                r"low=(\d+) mid=(\d+) high=(\d+) rc=-4 l2=19,59,89 clean=1", group[j])
            need(item, "wrong order, address or cancellation " + direction)
            ids = tuple(map(int, item.groups()))
            need(min(ids) > 0 and len(set(ids)) == 3 and (pids is None or pids == ids), "actors")
            pids = ids
        need(group[2] == f"KA_JOINT path=typed round={curr} owner={pids[0]} donor={pids[2]} "
             "restored=89 clean=1", "typed owner/donor")
        epoch, elapsed = curr, ns
        ticks.append((curr, ns))
    # cycle(verbose) is chosen on the previous epoch's elapsed time.
    expected = (seconds + 29) // 30 if seconds else 1
    need(len(ticks) == expected, f"tick coverage expected {expected}")
    return dict(seconds=seconds, rounds=total, elapsed_ns=duration, cpus=cpus,
                sampled_rounds=len(ticks), ticks=ticks, actors=pids, common=base,
                surviving_other_messages=[s for s in cleaned if re.search(r"\bfailed\b", s, re.I)])


def read_boot(folder):
    j = lambda f: json.loads((folder / f).read_bytes())
    need(not (folder / "stderr.log").read_bytes(), "QEMU stderr")
    return dict(identity=j("identity.json"), result=j("result.json"),
                qmp=[json.loads(line) for line in (folder / "qmp.jsonl").read_text().splitlines()],
                before=j("schedstat.before.json"), after=j("schedstat.after.json"),
                serial=(folder / "serial.log").read_text(encoding="utf-8"))



def matching_host(root, folder, data):
    """Match the three optional team5 snapshots by this invocation's ID, image and thread set."""
    identity = data["identity"]
    found = []
    for live_path in sorted((root / "logs").glob("*/soak-live.json")):
        if not live_path.stat().st_size:
            continue
        live = json.loads(live_path.read_bytes())
        q = live.get("qemu", {})
        if q.get("start") != identity["start"]:
            continue
        paths = [live_path.with_name(f"soak-{phase}.json") for phase in ("before", "live", "after")]
        snapshots = [json.loads(path.read_bytes()) for path in paths]
        need(all(digest((s["boot"] + "\n").encode()) == identity["boot"] for s in snapshots),
             "host boot mismatch")
        need(q["kernel"] == IMAGE and Path(q["guest"]).parts[-2:] == folder.parts[-2:] and
             q["tasks"].keys() == data["before"].keys(), "live invocation")
        for tid, task in q["tasks"].items():
            before = data["before"][tid]
            after = data["after"][tid]
            need(task["mask"] == [before["cpu"]] == [task["cpu"]], "live thread pin")
            nums = lambda t: list(map(int, t["schedstat"].split()))
            need(len(nums(task)) == 3 and all(a <= b <= c for a, b, c in
                 zip(nums(before), nums(task), nums(after))), "live scheduling counters")
        t0, t1, t2 = [x["monotonic_ns"] for x in snapshots]
        need(t0 < t1 < t2, "monotonic sample order")
        wall = snapshots[2]["realtime_ns"] - snapshots[0]["realtime_ns"]
        found.append(dict(outer_monotonic_ns=t2-t0, outer_realtime_ns=wall,
                          realtime_minus_monotonic_ns=wall-(t2-t0),
                          sched_policies={tid: t["policy"] for tid, t in q["tasks"].items()},
                          snapshot_sha256={str(f.relative_to(root)): sha(f) for f in paths}))
    need(len(found) <= 1, "duplicate host evidence")
    return found[0] if found else None


def verify(data, locks, seconds, host=None):
    ident, result = data["identity"], data["result"]
    need(ident["ok"] is False and result["ok"] is True and result["exit"] == 0 and
         result == {**ident, "ok": True, "exit": 0, "end": result["end"]}, "identity/exit")
    for k, v in dict(kernel=IMAGE, initrd=INITRD, qemu=QEMU, bios=BIOS, boot=BOOT, cpus=6).items():
        need(ident[k] == v, "wrong " + k)
    start, end = ident["start"], result["end"]
    need(0 < end-start <= ident["timeout"] * 10**9, "guest span")
    cmd = ident["cmd"]
    base = "/home/zhoujingyi/ka-stage3-1220"
    qemu = "/home/zhoujingyi/proj63-runtime/qemu/usr"
    append = cmd[-1]
    need(append == f"{PREFIX}{EXTRAS}ka_joint={seconds}" or
         (seconds and append == f"{PREFIX}ka_joint={seconds}"), "params")
    need(cmd == [qemu + "/bin/qemu-system-x86_64", "-machine", "pc,accel=kvm", "-cpu", "host",
                 "-S", "-smp", "6", "-m", "768M", "-nodefaults", "-no-reboot", "-display", "none",
                 "-nic", "none", "-L", qemu + "/share/qemu", "-bios", qemu + "/share/seabios/bios-256k.bin",
                 "-qmp", "stdio", "-serial", "file:serial.log", "-kernel", base + "/joint03/bzImage",
                 "-initrd", base + "/busy.cpio", "-append", append], "command")
    qmp_ns, cpus = check_qmp(data["qmp"], 6, start, end, data["before"], data["after"])
    observations = parse_serial(data["serial"], locks, seconds, append, 6)
    wall_covers = observations["elapsed_ns"] <= qmp_ns and qmp_ns >= seconds * 10**9
    if host:
        need(observations["elapsed_ns"] <= host["outer_monotonic_ns"], "host monotonic span")
        observations["host"] = host
        observations["wall_covers_guest"] = wall_covers
        if not wall_covers:
            observations["timing_warning"] = "QMP realtime short. Outer host monotonic span and guest elapsed checked separately."
    else:
        need(wall_covers, "host cross-check")
    observations.update(start=start, end=end, qmp_ns=qmp_ns, pins=cpus, append=append)
    return observations


def negative(data, locks):
    """Corrupt copies only. Fail if a mutation is not rejected by the expected rule."""
    trials = {}
    def expect(name, test, why):
        try:
            verify(test, locks, 0)
        except ValueError as e:
            need(why in str(e), f"wrong rejection {name}: {e}")
            trials[name] = str(e)
        else:
            raise ValueError("accepted false record " + name)
    for field in ["kernel", "initrd", "qemu", "bios", "boot"]:
        t = copy.deepcopy(data)
        t["identity"][field] = t["result"][field] = "0" * 64
        expect(field, t, "wrong " + field)
    for name, pattern, replacement, why in [
        ("object", r"path=MS round=1 a=[0-9a-f]+", "path=MS round=1 a=0000000000000000", "MS"),
        ("wrong_owner", r"typed round=1 owner=\d+", "typed round=1 owner=1", "owner"),
        ("wrong_waiter", r"typed round=1 owner=\d+ donor=\d+", "typed round=1 owner=260 donor=1", "donor"),
        ("mid_changed", r"mid=\d+", "mid=1", "actors"),
        ("wrong_withdrawal", "l2=19,59,89", "l2=19,89,59", "MS"),
        ("rc", "rc=-4 l2", "rc=0 l2", "MS"),
        ("missing_sm", "KA_JOINT path=SM .*", "", "incomplete tick"),
        ("dirty_slot", "restored=89 clean=1", "restored=89 clean=0", "typed"),
        ("early_write", "anon_last=1", "anon_last=0", "common"),
        ("wrong_next", "x_after_a=44", "x_after_a=79", "common"),
        ("fewer_race", "race cancel=2 acquire=30", "race cancel=2 acquire=29", "race"),
        ("no_irqsave", "irqsave=1", "irqsave=0", "common"),
        ("short", "END rounds=100", "END rounds=99", "budget"),
        ("warn", "KA_GUEST_DONE", "WARNING: possible circular locking\nKA_GUEST_DONE", "fault"),
        ("second_boot", "KA_GUEST_DONE", "Linux version 6.18.0\nKA_GUEST_DONE", "kernel banner"),
        ("tail", "KA_GUEST_DONE", "", "serial row")]:
        t = copy.deepcopy(data)
        t["serial"], n = re.subn(pattern, replacement, data["serial"], count=1)
        need(n == 1 and t["serial"] != data["serial"], "no mutation " + name)
        expect(name, t, why)
    t = copy.deepcopy(data)
    t["result"]["exit"] = 1
    expect("qemu_exit", t, "exit")
    t = copy.deepcopy(data)
    next(x["return"] for x in t["qmp"] if x.get("id") == 3 and "return" in x)["enabled"] = False
    expect("no_kvm", t, "KVM")
    t = copy.deepcopy(data)
    next(iter(t["after"].values()))["affinity"] = [99]
    expect("wrong_pin", t, "affinity")
    return trials


def review(root, soak, seconds):
    build = bind(root)
    locks = build["lock_bases"]
    report = dict(build=build, runs={}, soak="not evaluated")
    last = 0
    for name, budget in [("joint", 0)] + ([(soak, seconds)] if soak else []):
        folder = root / "joint03" / name
        data = read_boot(folder)
        host = matching_host(root, folder, data) if budget else None
        run = verify(data, locks, budget, host)
        need(run["start"] > last, "overlapping boots")
        last = run["end"]
        run["sha256"] = {f.name: sha(f) for f in sorted(folder.iterdir())
                         if f.is_file() and f.suffix in (".log", ".json", ".jsonl")}
        report["runs"][name] = run
        if name == "joint":
            report["rejected"] = negative(data, locks)
            need(run["sha256"]["serial.log"] ==
                 "eef01579e5353b681cbb19256cd6070ecfe815964899dad2fabe964e85095125",
                 "frozen short serial")
        else:
            report["soak"] = "guest serial, QMP and before/after pin checks passed"
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--soak", nargs="?", const="soak01", help="joint03 subdirectory")
    cli.add_argument("--seconds", type=int, default=1801)
    args = cli.parse_args()
    if args.soak:
        need(args.soak not in (".", "..", "joint") and Path(args.soak).name == args.soak,
             "invalid soak label")
        need(1800 <= args.seconds <= 3600, "soak seconds")
    print(json.dumps(review(args.root.resolve(), args.soak, args.seconds), indent=2))
