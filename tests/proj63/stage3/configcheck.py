#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline checks for stage 3 KA_CONFIG and KA_WW guests. No guest launches."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
PI = ("MUTEX_PI", "RWSEM_PI", "RWSEM_READER_PI", "RWLOCK_PI", "RWLOCK_READER_PI")
ARMS = ("11111", "01111", "10000", "11010", "11100", "11110", "00000")
DEBUG = ("11", "00", "01", "10")
BAD = re.compile(r"BUG:|WARNING:|Oops:|Kernel panic|Call Trace:|\bFAIL\b|possible circular locking|"
                 r"bad unlock balance|inconsistent lock state|INFO: task .* blocked|"
                 r"scheduling while atomic|turning off the locking correctness validator|"
                 r"possible recursive locking|Unknown symbol|disagrees about version|"
                 r"invalid module format|insmod:|rmmod:", re.I)


def need(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for part in iter(lambda: source.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def manifest(path):
    entries = {}
    for line in path.read_text().splitlines():
        digest, name = line.split(None, 1)
        need(re.fullmatch(r"[0-9a-f]{64}", digest) and name not in entries, line)
        entries[name] = digest
    return entries


def config(run, args):
    ids = manifest(run / "files.sha256")
    for name in (".config", "bzImage", "Module.symvers", "System.map", "ka3_configtest.c",
                 "Makefile", "rwsem.c", "rtmutex.c", "rwbase_rt.c"):
        need(sha(run / name) == ids[name], f"stale build file {name}")
    need("obj-y += ka3_configtest.o" in (run / "Makefile").read_text().splitlines(),
         "fixture missing from build")
    need(ids["ka3_configtest.c"] == sha(HERE / "configtest.c"), "different fixture revision")
    if args.kernel:
        need(ids["bzImage"] == args.kernel, "unexpected bzImage")
    if args.functional:
        reference = manifest(args.functional)
        for name in ("rwsem.c", "rtmutex.c"):
            need(ids[name] == reference["kernel/locking/" + name], f"different {name}")
    keys = {}
    for line in (run / ".config").read_text().splitlines():
        match = re.fullmatch(r"CONFIG_([A-Z0-9_]+)=(.+)|# CONFIG_([A-Z0-9_]+) is not set", line)
        if match:
            key = match[1] or match[3]
            need(key not in keys, f"duplicate configuration {key}")
            keys[key] = match[2] or "n"

    def bit(k):
        need(keys.get(k, "n") in ("y", "n"), k)
        return int(keys.get(k) == "y")

    for name in ("SMP", "X86_64", "RT_MUTEXES", "PREEMPT", "QUEUED_RWLOCKS",
                 "MODULES", "MODULE_UNLOAD", "DEBUG_KERNEL", "DETECT_HUNG_TASK"):
        need(bit(name), f"missing CONFIG_{name}")
    need(not bit("PREEMPT_RT") and not bit("SCHED_PROXY_EXEC"), "unexpected RT/proxy")
    pi = "".join(str(bit("PROJ63_" + k)) for k in PI)
    m, w, r, t, u = map(int, pi)
    d, h = bit("DEBUG_LOCK_ALLOC"), bit("DETECT_HUNG_TASK_BLOCKER")
    dh = f"{d}{h}"
    need(r <= w and t <= w and u <= min(r, t), "unreachable PI dependencies")
    need(not args.pi or args.pi == pi, f"expected {args.pi}, got {pi}")
    need(not args.dh or args.dh == dh, f"expected {args.dh}, got {dh}")
    for key in ("DEBUG_MUTEXES", "DEBUG_RT_MUTEXES", "DEBUG_RWSEMS"):
        need(bit(key) == int(dh != "00"), f"unexpected {key}")
    for key in ("PROVE_LOCKING", "DEBUG_WW_MUTEX_SLOWPATH"):
        need(bit(key) == int(dh == "11"), f"unexpected {key}")
    need(bit("LOCKDEP") == d, "unexpected LOCKDEP")
    syms = {s[2] for line in (run / "System.map").read_text().splitlines()
            if len(s := line.split()) == 3 and s[1] in "Tt"}
    exports = {s[1] for line in (run / "Module.symvers").read_text().splitlines()
               if len(s := line.split()) >= 4 and s[2] == "vmlinux"}
    common = {"mutex_unlock", "ww_mutex_lock", "ww_mutex_trylock", "ww_mutex_unlock",
              "ww_mutex_lock_interruptible", "down_read", "up_read", "down_write",
              "up_write", "down_read_killable", "down_write_killable", "down_read_interruptible"}
    direct = {"mutex_lock", "mutex_lock_interruptible", "mutex_lock_killable",
              "mutex_lock_io", "mutex_trylock"}
    nested = {"mutex_lock_nested", "mutex_lock_interruptible_nested", "_mutex_lock_killable",
              "mutex_lock_io_nested", "_mutex_trylock_nest_lock", "down_read_nested",
              "down_read_killable_nested", "down_write_nested", "down_write_killable_nested"}
    required = common | (nested if d else direct)
    forbidden = direct if d else nested
    for name, enabled in (("__mutex_rt_init", m), ("__mutex_init", not m),
                          ("__proj63_init_rwsem_reader_bank", r), ("proj63_thread_down_write", t),
                          ("proj63_guard_assist_start", u), ("down_read_non_owner", d or r),
                          ("up_read_non_owner", d or r), ("mutex_destroy", bit("DEBUG_MUTEXES"))):
        (required if enabled else forbidden).add(name)
    need(required <= syms and not forbidden & syms, f"entry symbols {required-syms}, {forbidden & syms}")
    need(required <= exports, f"missing exports {required-exports}")
    need(("rwsem_owner" in syms) == bool(h or (not w and bit("DEBUG_RWSEMS"))), "rwsem_owner")
    need("mutex_get_owner" in syms, "mutex_get_owner")
    info = dict(pi=pi, dh=dh, kernel=ids["bzImage"], fixture=ids["ka3_configtest.c"],
                config=ids[".config"], spin=bit("MUTEX_SPIN_ON_OWNER"),
                prove=bit("PROVE_LOCKING"), rwdebug=bit("DEBUG_RWSEMS"),
                wwdebug=bit("DEBUG_WW_MUTEX_SLOWPATH"), entries=sorted(required))
    return info


def boot(folder, info, args):
    before = json.loads((folder / "identity.json").read_text())
    result = json.loads((folder / "result.json").read_text())
    need(before["ok"] is False and result["ok"] is True and result["exit"] == 0, "bad guest status")
    need(all(result[k] == v for k, v in before.items() if k != "ok"), "guest identity changed")
    need(result["cpus"] == 4 and result["kernel"] == info["kernel"], "guest cpus/image")
    cmd = result["cmd"]

    def value(key):
        need(cmd.count(key) == 1, f"guest {key}")
        return cmd[cmd.index(key) + 1]

    need(value("-smp") == "4" and "accel=kvm" in value("-machine"), "guest machine")
    mode = "negative" if args.negative else "1"
    need([s for s in value("-append").split() if s.startswith("ka_config=")] ==
         [f"ka_config={mode}"], "wrong boot parameter")
    log = [json.loads(line) for line in (folder / "qmp.jsonl").read_text().splitlines()]
    replies = {}
    for msg in log:
        if "return" in msg:
            need(msg["id"] not in replies, "repeated QMP id")
            replies[msg["id"]] = msg["return"]
    cmds = [msg for msg in log if "execute" in msg]
    need([msg["execute"] for msg in cmds] == ["qmp_capabilities", "query-status", "query-kvm",
                                             "query-cpus-fast", "cont", "quit"], "QMP commands")
    need(len(replies) == len(cmds) and all(msg["id"] in replies for msg in cmds), "QMP replies")
    need(replies[cmds[1]["id"]]["running"] is False and
         replies[cmds[2]["id"]]["enabled"] is True, "KVM unavailable")
    cpus = replies[cmds[3]["id"]]
    need(sorted(x["cpu-index"] for x in cpus) == [0, 1, 2, 3], "guest CPU topology")
    need(len({x["thread-id"] for x in cpus}) == 4, "duplicate QEMU thread")
    raw = (folder / "serial.log").read_text(errors="replace")
    bad = BAD.search(raw)
    need(not bad, f"serial diagnostic: {bad}")
    need(raw.count("KA_GUEST_DONE") == 1 and raw.count("Kernel command line: " + value("-append")) == 1,
         "missing/duplicate guest boot markers")
    initrd = args.initrd or Path(value("-initrd"))
    need(sha(initrd) == result["initrd"], "different initrd")
    info.update(guest=str(folder), mode=mode, initrd=result["initrd"], start=result["start"],
                serial=sha(folder / "serial.log"))
    return raw, initrd


def lines(raw):
    parsed = []
    for line in raw.splitlines():
        if "KA_CONFIG " in line or "KA_WW " in line or "KA_GUEST_DONE" in line:
            match = re.fullmatch(r"(?:\[\s*[0-9.]+\] )?(?:ka_ww: )?(KA_(?:CONFIG|WW) .+|KA_GUEST_DONE)", line)
            need(match, f"malformed record {line}")
            parsed.append(match[1])
    return parsed


def check_records(raw, info, module):
    rows = lines(raw)
    mode, pi = info["mode"], info["pi"]
    m, w, r, t, u = map(int, pi)
    d, h = map(int, info["dh"])

    def pop():
        need(rows, "truncated serial")
        return rows.pop(0)

    def exact(text):
        row = pop()
        need(row == text, (row, text))

    def fields(prefix, names):
        row = pop()
        need(row.startswith(prefix + " "), (row, prefix))
        tokens = row[len(prefix) + 1:].split()
        pairs = [token.split("=", 1) for token in tokens]
        need([p[0] for p in pairs] == names.split() and all(len(p) == 2 for p in pairs), row)
        return {k: int(v, 16 if k in ("mx", "sem", "obj", "observed") else 10) for k, v in pairs}

    exact(f"KA_CONFIG START mode={mode} cpus=4 pi={pi} d={d} h={h} prove={info['prove']} "
          f"rwdebug={info['rwdebug']} wwdebug={info['wwdebug']} spin={info['spin']}")
    abi = fields("KA_CONFIG ABI", "mutex ww ctx rwsem typed mx sem owner first second waiter")
    need(all(v > 0 for v in abi.values()), abi)
    names = ("owner", "first", "second", "waiter")
    need(len({abi[k] for k in names}) == 4, "non-distinct tasks")
    need(abi["owner"] == 1 and abi["mx"] != abi["sem"] and
         all(abi[k] >= (1 << 63) and not abi[k] % 4 for k in ("mx", "sem")), "bad public identities")
    info["abi"] = abi
    if mode == "negative":
        exact("KA_CONFIG REJECT scope=fixture mix=-22 recurse=-35 object=-18 owner=-1 "
              "transfer=-22 twice=-2 inverse=-22 plain=-22")
    else:
        base = None
        blocks = cancels = 0
        for op in range(3):
            for nested in (0, 1):
                for route in range(3 if op == 0 or op == 1 and not nested else 2):
                    f = fields("KA_CONFIG WAIT", "op route nested obj observed owner waiter "
                               "base prio matched entered rc final")
                    if base is None:
                        base = f["base"]
                    obj = abi["mx" if op == 0 else "sem"]
                    donation = m if op == 0 else w
                    tagged = h and (op == 0 or route == 0)
                    expected = dict(op=op, route=route, nested=nested, obj=obj,
                                    observed=(obj | (0, 2, 3)[op]) if tagged else 0,
                                    owner=abi["owner"], waiter=abi["waiter"], base=base,
                                    prio=19 if donation else base, matched=100,
                                    entered=0 if route else 100, rc=-4 if route else 0, final=base)
                    need(base > 19 and f == expected, (f, expected))
                    if route:
                        cancels += f["matched"]
                    else:
                        blocks += f["matched"]
        info.update(blocks=blocks, cancels=cancels)
        addr = normal = None
        for write in (0, 1):
            f = fields("KA_CONFIG TYPED", "write obj owner waiter base prio final blocked")
            if addr is None:
                addr, normal = f["obj"], f["base"]
            need(addr >= (1 << 63) and addr not in (abi["mx"], abi["sem"]) and normal > 19, f)
            need(f == dict(write=write, obj=addr, owner=abi["first"], waiter=abi["waiter"],
                           base=normal, prio=19 if (t if write else u) else normal,
                           final=normal, blocked=100), f)
        for kind in ("wound", "die"):
            f = fields(f"KA_CONFIG WW kind={kind}", "conflict rc retry recovered")
            need((f["conflict"], f["rc"], f["recovered"]) == (1000, -35, 1000), f)
            need(0 <= f["retry"] <= (1000 if kind == "wound" and not m and info["wwdebug"] else 0), f)
        if r:
            exact("KA_CONFIG PAIRS rounds=1000 read nested kill intr downgrade try transfer depth=1,0")
            exact(f"KA_CONFIG SLOTS rounds=1000 first={abi['first']} second={abi['second']} "
                  f"anon={abi['owner']} writer={abi['waiter']} base={base} final={base} counts=3,2,1,0 late=1000")
            info["debug_pairs"] = bool(info["prove"] and info["rwdebug"])
    exact(f"KA_CONFIG END mode={mode}")
    if module:
        exact(f"KA_WW START pi={m} d={d} h={h} mutex={abi['mutex']} ww={abi['ww']} ctx={abi['ctx']}")
        exact("KA_WW END rounds=1000 static dynamic try intr kill io ww tryww intrww already")
        exact("KA_WW UNLOAD")
    exact("KA_GUEST_DONE")
    need(not rows, "unexpected serial tail")


def cpio_members(path):
    """Read only the two test files. Do not extract guest paths to the host."""
    data = path.read_bytes()
    if data.startswith(b"\x1f\x8b"):
        data = gzip.decompress(data)
    pos = 0
    found = {}
    while pos < len(data):
        if data[pos] == 0:
            pos += 1
            continue
        header = data[pos:pos + 110]
        need(len(header) == 110 and header[:6] in (b"070701", b"070702"), "expected newc initramfs")
        size, length = int(header[54:62], 16), int(header[94:102], 16)
        pos += 110
        need(length > 0 and data[pos + length - 1] == 0, "bad cpio name")
        name = data[pos:pos + length - 1].decode().removeprefix("./").lstrip("/")
        pos = (pos + length + 3) & ~3
        need(pos + size <= len(data), "truncated cpio")
        if name in ("ka_ww.ko", "init"):
            need(name not in found, f"duplicate {name} in initramfs")
            found[name] = data[pos:pos + size]
        pos = (pos + size + 3) & ~3
    return found


def module_check(info, initrd, module):
    files = cpio_members(initrd)
    need(files["ka_ww.ko"] == module.read_bytes(), "module differs from initrd")
    need(files["init"] == (HERE / "wwmodule/init").read_bytes(), "unexpected module init")
    imported = {line.split()[-1] for line in subprocess.check_output(
        ["nm", "-u", str(module)], text=True).splitlines() if line.strip()}
    keys = {"ww_mutex_lock", "ww_mutex_unlock", "ww_mutex_trylock", "ww_mutex_lock_interruptible",
            "mutex_unlock"}
    if info["dh"][0] == "1":
        keys |= {"mutex_lock_nested", "mutex_lock_io_nested", "_mutex_trylock_nest_lock",
                 "mutex_lock_interruptible_nested", "_mutex_lock_killable"}
    else:
        keys |= {"mutex_lock", "mutex_lock_io", "mutex_trylock", "mutex_lock_interruptible",
                 "mutex_lock_killable"}
    keys |= {"__mutex_rt_init", "__rt_mutex_init"} if info["pi"][0] == "1" else {"__mutex_init"}
    need(keys <= imported, f"module imports missing {keys-imported}")
    info.update(module=sha(module), imported=sorted(keys))


def mutations(raw, info, mod):
    """Reject evidence edits independently of the guest's own assertions."""
    cases = [("wrong mode", "KA_CONFIG START mode=", "KA_CONFIG START mode=9"),
             ("missing end", "KA_CONFIG END", "KA_CONFIG OTHER")]
    if info["mode"] == "1":
        cases.extend([("owner", f"owner={info['abi']['owner']} waiter=", "owner=0 waiter="),
                      ("count", "matched=100", "matched=99"),
                      ("cancel", "rc=-4 final=", "rc=0 final="),
                      ("restore", "rc=0 final=", "rc=0 final=9"),
                      ("object", "observed=", "observed=9"),
                      ("backoff", "conflict=1000", "conflict=999")])
        if info["pi"][2] == "1":
            cases.append(("anonymous", "counts=3,2,1,0", "counts=3,2,0,0"))
    else:
        cases.append(("mismatch", "transfer=-22", "transfer=0"))
    if mod:
        cases.append(("unload", "KA_WW UNLOAD", "KA_WW OTHER"))
    for name, old, new in cases:
        need(old in raw, f"mutation not applied: {name}")
        try:
            check_records(raw.replace(old, new, 1), dict(info), mod)
        except ValueError:
            continue
        raise ValueError(f"accepted mutated record: {name}")
    return [name for name, _, _ in cases]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path, nargs="?", help="stage.sh output, including the saved .config")
    p.add_argument("guest", type=Path, nargs="?", help="guest.py output")
    p.add_argument("--pi", help="expected five effective project PI bits")
    p.add_argument("--dh", choices=DEBUG, help="expected DEBUG_LOCK_ALLOC and hung blocker bits")
    p.add_argument("--negative", action="store_true", help="expect the isolated pairing guard boot")
    p.add_argument("--module", type=Path, help="exact ka_ww.ko loaded and unloaded by this boot")
    p.add_argument("--initrd", type=Path, help="relocated original ramdisk")
    p.add_argument("--kernel", help="expected bzImage SHA-256 from the independent index")
    p.add_argument("--functional", type=Path, help="candidate functional.sha256 reference")
    p.add_argument("--build-log", type=Path, action="append", default=[], help="strict build log")
    p.add_argument("--mutations", action="store_true", help="also exercise malformed serial inputs")
    p.add_argument("--matrix", action="store_true", help="list planned PI and debug pairs only")
    args = p.parse_args()
    if args.matrix:
        need(not args.run and not args.guest, "--matrix takes no build or guest")
        for dh in DEBUG:
            for pi in ARMS:
                print(pi, dh)
        return
    if not args.run or not args.guest:
        p.error("provide both build and guest directories")
    info = config(args.run, args)
    raw, initrd = boot(args.guest, info, args)
    check_records(raw, info, args.module is not None)
    if args.module:
        module_check(info, initrd, args.module)
    for path in args.build_log:
        log = path.read_text(errors="replace")
        need(log.strip() and not re.search(r"\b(?:warning|error|fatal error):|undefined reference|"
                                          r"modpost: .*undefined", log, re.I), f"check build log {path}")
    info["build_logs"] = [str(x) for x in args.build_log]
    if args.mutations:
        info["rejected"] = mutations(raw, info, args.module is not None)
    print(json.dumps(info, sort_keys=True))


if __name__ == "__main__":
    main()
