#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline diagnostics for Linux 6.18 x86-64 GCC builds. Never grants a pass."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

SOURCE = "kernel/locking/spinlock_debug.c"
HEADER = "include/linux/rwlock_types.h"
KNOWN = {
    SOURCE: "7a807e0f42ca04519873390d2358a3a2608d736d0404621c9f2ea4b8ee84c2b1",
    HEADER: "6a2732d4a34602cfb0a51d7022d04cd40d89d94157b7fff6882a371ba5b9cfc9",
}
ACCESS = re.compile(
    r"^(read|write \(marked\)) to (0x[0-9a-f]+) of (\d+) bytes by task (\d+) on cpu (\d+):$", re.M)
FRAME = re.compile(r"^\s*(do_raw_write_(?:un)?lock)\+(0x[\da-f]+)/(0x[\da-f]+)$", re.M)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1048576), b""):
            h.update(data)
    return h.hexdigest()


def require(test, why):
    if not test:
        raise ValueError(why)


def symbols(obj):
    names = {"tasklist_lock", "do_raw_write_lock", "do_raw_write_unlock"}
    table = {}
    listing = subprocess.check_output(["nm", "-S", obj / "vmlinux"], text=True)
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[-1] in names:
            addr, size, kind, name = parts
            require(kind == ("D" if name == "tasklist_lock" else "T") and name not in table, line)
            table[name] = (int(addr, 16), int(size, 16))
    require(table.keys() == names, "missing ELF symbols")
    lines = (obj / "System.map").read_text().splitlines()
    for name, (addr, _) in table.items():
        require([s.split()[0] for s in lines if s.endswith(" " + name)] == [f"{addr:x}"],
                "System.map mismatch: " + name)
    return table


def sites(obj, table):
    # Match return PCs, not the address of the call instruction. Reject changed codegen.
    found = {}
    for name, (base, size) in table.items():
        if name == "tasklist_lock":
            continue
        dis = subprocess.check_output(
            ["objdump", "-d", "--no-show-raw-insn", "--disassemble=" + name, obj / "vmlinux"],
            text=True)
        ops = re.findall(r"^([0-9a-f]+):\s+(.+)$", dis, re.M)
        for i, (_, op) in enumerate(ops[:-1]):
            m = re.search(r"^call\s+\w+ <__tsan_(?:unaligned_)?(read|volatile_write)(4|8)>$", op)
            if not m:
                continue
            read = m[1] == "read"
            if read and name.endswith("unlock"):
                continue
            field, offset = ("owner", 16) if m[2] == "8" else ("owner_cpu", 12)
            j = i + (2 if read else 1)
            if j >= len(ops):
                continue
            memory = ops[j][1]
            if not re.match(r"^" + ("cmp" if read else "mov[qbl]?") +
                            rf"\s+[^,]+,{offset:#x}\(%rbx\)$", memory):
                continue
            pc = int(ops[i + 1][0], 16) - base
            kind = "read" if read else "write (marked)"
            found[(name, pc, size)] = (kind, offset, int(m[2]), field, memory)
    return found


def diagnose(block, table, checks):
    require("Reported by Kernel Concurrency Sanitizer on:" in block and
            re.search(r"^={30,}$", block, re.M), "incomplete report")
    hits = list(ACCESS.finditer(block))
    require(len(hits) == 2, "unsupported access format")
    base, extent = table["tasklist_lock"]
    pair = {}
    for i, hit in enumerate(hits):
        kind, addr, width, tid, cpu = hit.groups()
        stack = block[hit.end():hits[i + 1].start() if i == 0 else len(block)]
        frame = FRAME.match(stack)
        require(frame, "unexpected first frame")
        name, pc, size = frame.groups()
        key = (name, int(pc, 16), int(size, 16))
        require(key in checks, "unverified instruction site")
        expected, offset, nbytes, field, asm = checks[key]
        require(kind == expected and kind not in pair and int(width) == nbytes
                and int(addr, 16) == base + offset and offset + nbytes <= extent,
                "access mismatch")
        require(re.search(r"^\s*do_exit\+", stack, re.M), "missing exit stack")
        pair[kind] = dict(frame=frame[0].strip(), address=addr, width=nbytes, field=field,
                          instruction=asm, tid=int(tid), cpu=int(cpu),
                          via_release_task="release_task+" in stack)
    require(len({v["field"] for v in pair.values()}) == 1, "different fields")
    return pair


def check_receipt(path, keys):
    # Match names only. Never follow paths supplied by receipts.
    rows = [line.split(maxsplit=1) for line in path.read_text().splitlines()]
    for key, expected in keys.items():
        require([r[0] for r in rows if len(r) == 2 and Path(r[1]).name == key] == [expected],
                f"{path.name} mismatch: {key}")


def inspect(build, boot):
    obj = build / "obj"
    log = boot / "serial.log"
    text = log.read_text(errors="replace")
    config = (obj / ".config").read_text().splitlines()
    require(all("CONFIG_" + k + "=y" in config for k in ("X86_64", "DEBUG_SPINLOCK", "KCSAN"))
            and "CONFIG_PREEMPT_RT=y" not in config, "unexpected kernel config")
    require(re.search(r"^Kernel command line: .*\bnokaslr\b", text, re.M), "missing nokaslr")
    require("kcsan: enabled early" in text and "GUEST_DONE" in text,
            "missing KCSAN startup or guest completion")
    image = digest(obj / "arch/x86/boot/bzImage")
    serial = digest(log)
    config_hash = digest(obj / ".config")
    map_hash = digest(obj / "System.map")
    checked = []
    receipts = (
        (boot / "boot-inputs.sha256", {"bzImage": image, "final.config": config_hash}),
        (boot / "serial.sha256", {"serial.log": serial}),
        (build / "receipt/build.sha256", {"bzImage": image, "final.config": config_hash,
                                          "embedded.config": config_hash, "System.map": map_hash}),
        (build / "witness", {"bzImage": image, "embedded": config_hash}),
        (build / "probe.sha256", {"bzImage": image, "embedded": config_hash}),
    )
    for path, fields in receipts:
        if path.is_file():
            check_receipt(path, fields)
            checked.append(path.name)
    table = symbols(obj)
    checks = sites(obj, table)
    hashes = {f: digest(build / "linux" / f) for f in KNOWN}
    require(hashes == KNOWN, "source changed, review fields manually")
    warnings = list(re.finditer(r"^.*BUG: KCSAN:.*$", text, re.M))
    reports = []
    for i, warn in enumerate(warnings):
        item = dict(line=text.count("\n", 0, warn.start()) + 1, headline=warn[0])
        block = text[warn.start():warnings[i + 1].start() if i + 1 < len(warnings) else len(text)]
        try:
            require("data-race in " in warn[0], "other KCSAN report")
            item["pair"] = diagnose(block, table, checks)
        except ValueError as exc:
            item["unresolved"] = str(exc)
        reports.append(item)
    return dict(build=build.name, boot=boot.name, source_sha256=hashes, serial_sha256=serial,
                image_sha256=image, checked_receipts=checked,
                config_sha256=config_hash, map_sha256=map_hash,
                elf_sha256=digest(obj / "vmlinux"), tasklist_lock=hex(table["tasklist_lock"][0]),
                guest_done="GUEST_DONE" in text, reports=reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", metavar="DIR", type=Path,
                        help="BUILD BOOT pairs, e.g. ctrl ctrl cs cs-15")
    paths = parser.parse_args().paths
    if len(paths) % 2:
        parser.error("supply BUILD BOOT pairs")
    results = []
    status = 0
    for build, boot in zip(paths[::2], paths[1::2]):
        try:
            result = inspect(build, boot)
            if any("unresolved" in r for r in result["reports"]):
                status = 2
            elif result["reports"]:
                status = max(status, 1)
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            result = dict(build=build.name, boot=boot.name, error=str(exc))
            status = 2
        results.append(result)
    print(json.dumps(results, indent=2))
    return status


if __name__ == "__main__":
    sys.exit(main())
