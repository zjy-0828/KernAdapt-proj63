#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline review of the 2026-12-06 private, three-slot experiment. No boot."""
import hashlib
import json
import re
import sys
import tarfile
from collections import Counter
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "tests/proj63/reader-group-vm"))
from judge import CASES, case_errors, decode
from measurement import ARGS, FAULT, FIXED, SMP, order

PINS = {"pi": "e2b20d0e3d38b3c63c7d3c55b34dd6ba24399b285be6daa1ecc56eadc3e535c2",
        "recheck": "1df63325f90df1fdc0f81a6f34bf80762096716a87c8a1542b8936cf5d6ac384"}
seen = set()


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def review(which):
    folder = ROOT / "evidence/proj63" / ("2026-12-06-reader-group-" + which)
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        file = (folder / name).resolve()
        need(file.is_relative_to(folder) and sha(file.read_bytes()) == digest, name)
    tar = folder / "measurement.tar.gz"
    need(sha(tar.read_bytes()) == PINS[which], tar)
    files = {}
    with tarfile.open(tar, "r:gz") as source:
        for member in source:
            if not member.isfile():
                continue
            key = Path(member.name).name
            need(key not in files, key)
            files[key] = source.extractfile(member).read()
    run = json.loads(files["run.json"])
    need(run == json.loads((folder / "run.json").read_text()), "run")
    need(run["pairs"] == 10 and run["accel"] == "tcg" and run["smp"] == SMP
         and run["append"] == ARGS, "topology")
    variants = []
    for arm, setting in [("on", "CONFIG_PROJ63_READER_GROUP_PI=y"),
                         ("off", "# CONFIG_PROJ63_READER_GROUP_PI is not set")]:
        cfg = files[arm + ".config"]
        need(sha(cfg) == run["images"][arm]["config_sha256"], arm)
        lines = cfg.decode().splitlines()
        need(lines.count(setting) == 1 and sum("READER_GROUP_PI" in x for x in lines) == 1, arm)
        lines.remove(setting)
        need(all("CONFIG_" + k + "=y" in lines for k in FIXED)
             and "CONFIG_NR_CPUS=2" in lines and "CONFIG_PREEMPT_RT=y" not in lines, arm)
        variants.append(lines)
    need(variants[0] == variants[1], "config mismatch")
    counts, serials = Counter(), {}
    rejected = []
    for index, (pair, arm) in enumerate(order(10), 1):
        stem = f"{pair:02}-{arm}"
        meta = json.loads(files[stem + ".json"])
        raw = files[stem + ".serial.txt"]
        text = raw.decode(errors="replace")
        digest = sha(raw)
        need(meta["serial_sha256"] == digest and digest not in seen, stem)
        seen.add(digest)
        serials[stem] = digest
        need((meta["index"], meta["pair"], meta["arm"], meta["status"], meta["returncode"])
             == (index, pair, arm, "exited", 0), stem)
        cmd, img = meta["command"], run["images"][arm]
        for k, v in (("-accel","tcg"),("-smp",SMP),("-kernel",img["kernel"]),
                     ("-initrd",img["initrd"]),("-cpu","max"),("-nic","none"),("-append",ARGS)):
            need(cmd.count(k) == 1 and cmd[cmd.index(k)+1] == v, (stem,k))
        need(not FAULT.search(text) and not re.search(
            r"soft lockup|detected stalls|sleeping function called|Oops:|Call Trace:|WARNING:|BUG:", text),
            stem + " diagnostic")
        for mark in ("P63_GUEST release=6.18.0 online=0-1 sched_ext=absent",
                     "P63_POWEROFF", "reboot: Power down"):
            need(text.count(mark) == 1, (stem, mark))
        rows, errors = decode(text)
        need(not errors and [r["case"] for i,r in enumerate(rows)
             if not i or r["case"] != rows[i-1]["case"]] == list(CASES), stem)
        for case in CASES:
            records = [r for r in rows if r["case"] == case]
            issues = case_errors(case, arm, records)
            need(not issues, (stem,case,issues))
            counts[case] += 1
            for row in records:
                rc = row.get("rc")
                if rc:
                    counts[str(rc)] += 1
            if pair == 1 and arm == "on" and case == "cancel_first":
                for key, val, change, bad in (("event","recursive","rc",0),
                                               ("check","full","rc",0),
                                               ("event","double_release","rc",0),
                                               ("event","cancel","rc",0),
                                               ("phase","reopened","s2",0),
                                               ("phase","first","e1",89)):
                    altered = [r.copy() for r in records]
                    row = next(r for r in altered if r.get(key) == val)
                    need(row[change] != bad, "inactive mutation")
                    row[change] = bad
                    need(case_errors(case,arm,altered), "accepted mutation " + val)
                    rejected.append(val + "." + change)
    need(counts == Counter({"sequence":20,"cancel_first":20,"cancel_second":20,
                            "-28":20,"-35":180,"-1":300,"-4":40}), counts)
    need(len([k for k in files if k.endswith(".serial.txt")]) == len(serials) == 20, "boot count")
    return dict(archive=PINS[which], images=run["images"], boots=len(serials), cases=60,
                calls_or_cases=counts, rejected=rejected, raw_serial_sha256=serials)


result = {name:review(name) for name in PINS}
need(result["pi"]["images"] == result["recheck"]["images"], "historical image identities")
print(json.dumps({"scope":"historical 2026-12-06 private three-slot TCG, offline only",
                  "batches":result}, indent=2, sort_keys=True))
