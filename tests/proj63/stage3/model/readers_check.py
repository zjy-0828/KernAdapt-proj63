#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""KernAdapt proj63, AI assisted. Offline checks for the four #08 diagnostic boots."""
from pathlib import Path
import collections
import hashlib
import json
import re
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
repo = Path(sys.argv[2]).resolve()
stage = repo / "tests/proj63/stage3"
images = {"f01": "3324e8bf79b99b1f6af8df76ec1f11c359309160db71992de374bca654c7ef39",
          "c01": "75b2453fe53dbb0e1fa326d1499edcb1e7ca0e06b88e912af056443bece69927"}
config = "a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb"
obj = {"f01": "ffffffff82478400", "c01": "ffffffff82479400"}
guard = {"f01": "ffffffff82478318", "c01": "ffffffff82479318"}


def verify(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(arm, n, raw, meta):
    flag = int(arm == "c01")
    verify(meta["kernel"] == images[arm], "image")
    verify(meta["cpus"] == n and meta["ok"] is True and meta["exit"] == 0
           and meta["start"] < meta["end"], "result")
    cmd = meta["cmd"]
    verify(cmd[cmd.index("-smp")+1] == str(n)
           and Path(cmd[cmd.index("-kernel")+1]).parts[-2:] == (arm, "bzImage")
           and cmd[-1].endswith(" ka_late=1000")
           and "Kernel command line: " + cmd[-1] in raw, "boot parameters")
    verify(raw.count("KA_GUEST_DONE") == 1 and raw.index("KA_GUEST_DONE") > raw.rfind("KA_LATE ") >= 0, "incomplete")
    verify(not re.search(r"WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|FAIL|possible circular locking|bad unlock balance|inconsistent lock state|INFO: task .* blocked|scheduling while atomic", raw), "warning")
    lines = re.findall(r"KA_LATE ([^\n]+)", raw)
    verify(len(lines) == 12 and lines[-1] == f"END candidate={flag}", "layout")
    match = re.fullmatch(f"start candidate={flag} cpus={n} sem={obj[arm]} guard={guard[arm]} "
                         r"reader=(\d+) writer=(\d+)", lines[0])
    verify(match, "object")
    reader, writer = map(int, match.groups())
    verify(reader > 0 and writer > 0 and reader != writer, "pid")
    out = collections.Counter()
    for i in range(1, 6):
        trace, data = lines[2*i-1:2*i+1]
        m = re.fullmatch(r"site=(\d+) n=(\d+) late=(\d+) anon=(\d+) pi=(\d+) restored=(\d+)", data)
        verify(m, "summary")
        site, total, late, anon, pi, restored = map(int, m.groups())
        verify(i == site and total == late+anon+pi == restored == 1000, "counts")
        verify((pi == 1000 if i >= 4 else anon == 1000 if flag or i == 1 else late == 1000), "class")
        verify(trace == f"trace site={site} generation=1 count=1 owner={0 if anon else reader} "
               f"prio={19 if pi else 120} base=120 writer_prio=19 entered=0", "snapshot")
        out.update(n=total, late=late, anon=anon, pi=pi, restored=restored)
    return dict(reader=reader, writer=writer, sem=obj[arm], guard=guard[arm], totals=dict(out))


def boot(arm, n, name):
    folder = root / arm
    run = folder / name
    meta = json.loads((run/"result.json").read_text())
    ident = json.loads((run/"identity.json").read_text())
    verify(meta == dict(ident, ok=True, exit=0, end=meta["end"]), "identity")
    verify(meta["kernel"] == images[arm] and meta["cpus"] == n
           and meta["initrd"] == digest(root/"busy.cpio"), "identity hash")
    rows = [json.loads(line) for line in (run/"qmp.jsonl").read_text().splitlines()]
    replies = {x["id"]: x["return"] for x in rows if "return" in x}
    verify(replies[3] == {"enabled": True, "present": True}
           and sorted(x["cpu-index"] for x in replies[4]) == list(range(n)), "KVM")
    for when in ("before", "after"):
        pin = json.loads((run/f"schedstat.{when}.json").read_text())
        for x in replies[4]:
            cpu = 2 + 2*x["cpu-index"]
            verify(pin[str(x["thread-id"])]["affinity"] == [cpu], "affinity")
    verify(not (run/"stderr.log").stat().st_size, "stderr")
    raw = (run/"serial.log").read_text()
    if name == "regress":
        for marker in ("P63GUARD count anon_last=1 cancel_sleep=1 next_sleep=1 next=1 clear=1",
                       "P63CHECK typed readers=79,74 donor=24 restored=79,74",
                       "P63CHECK rwsem cancel rc=-4 prio=120,59,24,59,120",
                       "P63GUARD PASS", "P63CHAIN PASS", "P63CHECK PASS", "KA_GUEST_DONE"):
            verify(raw.count(marker) == 1, marker)
        return dict(serial=digest(run/"serial.log"), separate_regression_markers=True)
    result = check(arm, n, raw, meta)
    result["serial"] = digest(run/"serial.log")
    if arm == "c01" and n == 4:
        for name, before, after, reason in [
            ("owner", f'owner={result["reader"]}', "owner=0", "snapshot"),
            ("prio", "prio=19 base=120", "prio=120 base=120", "snapshot"),
            ("early", "entered=0", "entered=1", "snapshot"),
            ("class", "late=0 anon=1000", "late=1000 anon=0", "class"),
            ("restore", "restored=1000", "restored=999", "counts"),
            ("guard", guard[arm], obj[arm], "object"),
            ("warning", "KA_GUEST_DONE", "WARNING:\nKA_GUEST_DONE", "warning"),
            ("image", "", "", "image")]:
            try:
                check(arm, n, raw.replace(before, after, 1),
                      dict(meta, kernel=images["f01"]) if name == "image" else meta)
            except ValueError as exc:
                verify(str(exc) == reason, name)
                negatives.append(name)
            else:
                raise ValueError("accepted " + name)
    return result


negatives, boots, totals, logs = [], {}, {}, []
for arm in images:
    folder = root / arm
    verify(digest(folder/"bzImage") == images[arm] and digest(folder/".config") == config, arm)
    verify(obj[arm] + " b obj\n" in (folder/"System.map").read_text(), "obj symbol")
    count = collections.Counter()
    for n in (4, 6):
        name = f"late-{n}"
        value = boot(arm, n, name)
        boots[arm + "/" + name] = value
        count.update(value["totals"])
        logs.append(folder/name/"serial.log")
    totals[arm] = dict(count)
separate = boot("c01", 6, "regress")
verify(digest(stage/"late.c") ==
       "f2995ae077b7ba5dc79e870425e1e06a1235821cb7dd871b8165d96a80cf360c", "fixture")
verify(digest(root/"lab/rwsem.c.F") ==
       "eed719711097f53f82c12915b9e97b1bad1abed5561eb475d4da8009f14f2025", "F")
patched = subprocess.check_output(["patch", "--batch", "--fuzz=0", "--quiet", "-o", "-",
                                   str(root/"lab/rwsem.c.F"), str(stage/"claim.patch")])
verify(hashlib.sha256(patched).hexdigest() ==
       "1d9b6ca7595bb3d8bbe75d46124e8d7531357c2e9a7e009d85da9dc7ed68953b", "claim.patch")
replay = subprocess.check_output([sys.executable, "-IB", stage/"model.py", "--serial", *logs])
verify(replay == (root/"results/model01.json").read_bytes(), "model drift")
old = repo/"tests/proj63/integration/models"
verify(subprocess.check_output([sys.executable, "-IB", old/"reader_slot_model.py"]) ==
       (old/"results.json").read_bytes(), "reference drift")
verify(not json.loads(replay)["missing"], "incomplete matrix")
print(json.dumps(dict(images=images, config=config, boots=boots, totals=totals,
                      rejected=negatives, separate=separate,
                      model_sha256=hashlib.sha256(replay).hexdigest()), indent=2))

