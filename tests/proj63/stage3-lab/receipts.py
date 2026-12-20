#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Collect raw receipts from a stopped stage-three lab. Never launches guests."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import zipfile
from functools import lru_cache

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("lab", type=Path)
p.add_argument("--archive", type=Path, help="write a new local ZIP of receipts, no bootable binaries")
args = p.parse_args()
s = args.lab.resolve()
roots = re.compile(r"(?:logs|results|f01|c01|cancel\d+|joint\d+|team[1-6]|legacy\d+|ops\d+|u\d+-[a-z]+|press\d+-[NRW]|cfg\d+-[01-]+|prepare\d+|extra\d+|full\d+|compare\d+|first\d+|plain\d+|series\d+|attr\d+)")
skip = {"obj","linux","tree","src",".git","__pycache__","media","geniso","objects","build-tree","source","linux-6.18","cache","backups","scratch"}
metadata = {"identity.json","result.json","monotonic.json","serial.log","qmp.jsonl","stderr.log",
            "schedstat.before.json","schedstat.after.json","checkout",".config","files.sha256",
            "boot-id","status","revision","begin","end","built","rc","passed","worktree",
            "Makefile","inputs","before","after","kmsg.raw","patches","modinfo","imports","list",
            "check-claim","check-signal","check-udf","SHA256SUMS"}
def rel(path):
    return str(path.relative_to(s))

@lru_cache(maxsize=None)
def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda:f.read(1048576),b''):
            h.update(data)
    return h.hexdigest()

def obj(path):
    return json.loads(path.read_text())

def check(ok, what):
    if not ok:
        raise ValueError(what)

def artifacts():
    for root in sorted(s.iterdir()):
        if not root.is_dir() or root.is_symlink() or not roots.fullmatch(root.name):
            continue
        for d, children, files in os.walk(root, followlinks=False):
            children[:] = sorted(x for x in children if x not in skip and not x.startswith("linux-"))
            for file in sorted(files):
                f = Path(d)/file
                if f.is_symlink() or not f.is_file():
                    continue
                if file in metadata or f.suffix in {".log",".json",".jsonl",".tsv",".sha256",".txt",".rc",".sh",".md",".py",".c",".h",".path",".patch",".csv",".diff",".config"}:
                    yield f
    # Preserve the generated diagnostics for the two strict UDF arms.
    for file in (s/"team1/full/pair02/src").rglob("*"):
        if file.is_file() and not file.is_symlink() and file.suffix not in {".pyc",".o"}:
            yield file
    yield s/"queue.tsv"
    for x in ("functional.sha256","lock-files.sha256"):
        yield s/"candidate"/x

def checked_input(meta, name, key):
    cmd = meta["cmd"]
    path = Path(cmd[cmd.index(name)+1])
    check(path.is_absolute() and path.is_relative_to(s), path)
    check(sha(path) == meta[key], f"{key} mismatch {path}")
    return path

files = sorted(set(artifacts()))
boots, images, clocks, flags = [], {}, [], []
for path in files:
    if path.name != "identity.json":
        continue
    ident = obj(path)
    if "cmd" not in ident or "kernel" not in ident:
        continue
    d = path.parent
    result = d/"result.json"
    r = obj(result) if result.exists() else None
    if r:
        check(all(ident[k] == r[k] for k in ident if k != "ok"), d)
    bz = checked_input(ident, "-kernel", "kernel")
    init = checked_input(ident, "-initrd", "initrd")
    b = bz.parent
    serial = d/"serial.log"
    raw = serial.read_text(errors="replace") if serial.exists() else ""
    cfg = b/".config"
    checkout = b/"checkout"
    record = dict(kernel=ident["kernel"], config=sha(cfg) if cfg.is_file() else None,
                  manifest=sha(b/"files.sha256") if (b/"files.sha256").is_file() else None,
                  checkout=checkout.read_text().strip() if checkout.is_file() else None)
    for name in ("built.json", "source.json", "receipt.json", "build.json"):
        if (b/name).is_file():
            record[name] = sha(b/name)
    if (b/"rwsem.c").exists():
        record["rwsem_c"] = sha(b/"rwsem.c")
    images[rel(bz)] = record
    m = d/"monotonic.json"
    mono = obj(m) if m.exists() else None
    if mono:
        check(mono["boot"] == ident["boot"] and mono["clock"] == "CLOCK_MONOTONIC"
              and mono["start"] < mono["end"], m)
        clocks.append((mono["boot"],mono["start"],mono["end"],rel(d)))
    diag = [x[:180] for x in raw.splitlines() if re.search(
         r"BUG:|Oops:|WARNING:|Call Trace:|panic|FAIL|possible circular|scheduling while atomic|soft lockup",x)
         and "panic=" not in x]
    wall = r["end"] - ident["start"] if r and "end" in r else None
    item = dict(folder=rel(d), image=rel(bz), initrd=rel(init), cpus=ident["cpus"],
                guest_ok=r.get("ok") if r else None, exit=r.get("exit") if r else None,
                command_sha256=sha(path), serial_sha256=sha(serial) if serial.exists() else None,
                qmp_sha256=sha(d/"qmp.jsonl") if (d/"qmp.jsonl").is_file() else None,
                host_wall_ns=wall, host_monotonic_ns=mono["end"]-mono["start"] if mono else None,
                acpi_genetlink=raw.count("Failed to create genetlink family for ACPI event"),
                diagnostic_lines=diag[:6])
    if (d/"kmsg.raw").is_file():
        item["kmsg_sha256"] = sha(d/"kmsg.raw")
    boots.append(item)
    if not item["guest_ok"] or diag or wall is None or wall <= 0:
        flags.append(rel(d))
clocks.sort()
overlaps = [(a[3],b[3]) for a,b in zip(clocks,clocks[1:]) if a[0] == b[0] and a[2] >= b[1]]
summary = dict(description="Launcher status only. Separate task checks determine eligibility.",
               attempted=len(boots), guest_ok=sum(x["guest_ok"] is True for x in boots),
               missing=sum(x["guest_ok"] is None for x in boots), images=len(images),
               selected_files=len(files), manual_review=flags,
               acpi_genetlink=sum(x["acpi_genetlink"]>0 for x in boots),
               monotonic_count=len(clocks), monotonic_overlaps=overlaps)
report = json.dumps(dict(summary=summary,images=images,boots=boots),ensure_ascii=False,indent=2,sort_keys=True)+"\n"
if args.archive:
    with zipfile.ZipFile(args.archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        manifest = []
        for f in files:
            z.write(f,rel(f))
            manifest.append(f"{sha(f)}  {rel(f)}")
        z.writestr("index.json", report)
        manifest.append(hashlib.sha256(report.encode()).hexdigest()+"  index.json")
        z.writestr("SHA256SUMS", "\n".join(manifest)+"\n")
    with zipfile.ZipFile(args.archive) as z:
        check(z.testzip() is None,"failed ZIP CRC")
        for row in z.read('SHA256SUMS').decode().splitlines():
            digest, name = row.split("  ",1)
            check(hashlib.sha256(z.read(name)).hexdigest() == digest, name)
print(report,end="")

