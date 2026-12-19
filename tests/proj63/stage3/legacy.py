#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AI-assisted KVM runner. Reuse original per-case assertions, bind fresh inputs."""
import contextlib
import argparse
import fcntl
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from guest import boot, digest

T = Path(__file__).resolve().parent
sys.path.insert(0, str(T.parent / "mutex-vm"))
import analyze as mx


def suite(name):
    spec = importlib.util.spec_from_file_location(name, T.parent / name / "measurement.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs, tl = suite("rwsem-vm"), suite("rwlock-vm")


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def trial(raw, g):
    on = g == "on"
    r, errors = mx.decode(raw)
    cases = mx.CASES + ("chain_release", "chain_cancel")
    need(len(r["start"]) == len(r["complete"]) == 1, "mutex suite")
    for k, v in dict(mode="native", rt=0, scx=0, proxy=0, cpus=2, pi_config=int(on),
                     chain_protocol=1, critical_iters=250000, medium_iters=12000000).items():
        need(r["start"][0][k] == str(v), k)
    for field in ("begin", "end"):
        need(tuple(x["case"] for x in r[field]) == cases, field)
    need(set(x["case"] for x in r["event"]) == set(cases), "mutex case set")
    for i, case in enumerate(cases):
        e = [x for x in r["event"] if x["case"] == case]
        chain = case in mx.CHAIN_CASES
        need(r["begin"][i] == dict(case=case, lock_id="3" if chain else "1") and
             r["end"][i] == dict(case=case, violations="0", in_lock="0"), case)
        errors += (mx.check_chain if chain else mx.check_case)(case, e, on, {"mode": r["start"][0]["mode"]})
    need(re.findall(r"P63RW_BEGIN pi=(\d+)", raw) == [str(int(on))], "rwsem arm")
    need(re.findall(r"P63RW_END case=(\w+) violations=(\d+)", raw) ==
         [(k, "0") for k in rs.CASES], "rwsem violations")
    events = []
    for i, m in enumerate(rs.RECORD.finditer(raw), 1):
        case, ev, role, *values = m.groups()
        events.append(dict(case=case, event=ev, role=role, seq=i,
                           **dict(zip("tid cpu base eff readers writers value".split(), map(int, values)))))
    need(raw.count("P63RW case=") == len(events) and
         set(x["case"] for x in events) == set(rs.CASES), "rwsem records")
    for case in rs.CASES:
        errors += rs.check_case(case, g, [x for x in events if x["case"] == case])
    need(not errors, errors)
    return dict(mutex=len(cases), rwsem=len(rs.CASES))


def old(raw, g):
    on = int(g == "on")
    need("online=0-3 rt_runtime_us=-1 rt_period_us=1000000" in raw, "rt bandwidth")
    need(re.findall(r"P63TL_BEGIN pi=(\d+) control=(\d+)", raw) == [(str(on), "0")], g)
    need(re.findall(r"P63TL_END case=(\w+) violations=(\d+)", raw) ==
         [(c, "0") for c in tl.CASES], "typed violations")
    events, ops = [], []
    for line in raw.splitlines():
        if m := tl.EVENT.search(line):
            c, role, phase, *vals = m.groups()
            events.append(dict(case=c, role=role, phase=phase, seq=len(events)+1,
                               **dict(zip(tl.FIELDS, map(int, vals)))))
        if m := tl.CONTRACT.search(line):
            k = m[1]
            bh, irq = k.endswith("_bh"), k.endswith("_irqsave")
            need(tuple(map(int, m.groups()[1:])) == (513 if bh else 1, int(irq), int(bh), 0, 1), k)
            ops.append(k)
    need(tuple(ops) == tl.NATIVE and raw.count("P63TL_NATIVE op=") == len(ops), "native")
    need(raw.count("P63TL case=") == len(events) and
         set(x["case"] for x in events) == set(tl.CASES), "typed records")
    for c in tl.CASES:
        errs = tl.check_case(c, g, [x for x in events if x["case"] == c])
        need(not errs, errs)
    pulses = re.findall(r"P63TL_PULSE case=(\w+) active=(\d+) owner_on_cpu=(\d+) done=1 cpu=1 base=9", raw)
    need(pulses == [(c, str(on), str(1-on)) for c in tl.CASES[:2]] and
         raw.count("P63TL_PULSE") == 2, "preemptor")
    return dict(typed=3, native=6)

sys.path.insert(0, str(T.parents[1] / "rwlock"))
import audit_typed_reader as v5


def sequence():
    for i in range(1, 21):
        for g in (("off", "on") if i % 2 else ("on", "off")):
            yield "pair", i, g, 2, "proj63.lock=native proj63.chain=1 proj63.rwsem=1", ["P63 complete", "P63RW_END case=nonowner"]
            if i <= 10:
                yield "old", i, g, 4, "proj63.rwlock=1", ["P63TL_NATIVE op=write_bh"]
            if i <= 3:
                yield "compat", i, g, 4, "ka_compat=1", ["P63COMPAT"]
        if i <= 2:
            for g in (("A", "B", "on") if i == 1 else ("on", "B", "A")):
                yield "v5", i, g, 6, "", ["P63TR_DONE cases=2 raw=1 legacy=1"]


def verify(folder, bz, rd, n, params, tags, mode, g):
    meta = json.loads((folder/"result.json").read_text())
    orig = json.loads((folder/"identity.json").read_text())
    need(orig["ok"] is False and meta["ok"] and meta["exit"] == 0 and
         all(meta[k] == v for k, v in orig.items() if k != "ok"), "guest status")
    need(meta["kernel"] == digest(bz) and meta["initrd"] == digest(rd) and
         meta["cpus"] == n and meta["required"] == tags, "guest identity")
    need(meta["cmd"][-1] == "console=ttyS0,115200 loglevel=7 panic=-1 nokaslr " + params, "parameters")
    q = [json.loads(x) for x in (folder/"qmp.jsonl").read_text().splitlines()]
    ids = {x["execute"]: x["id"] for x in q if "execute" in x}
    replies = {x["id"]: x["return"] for x in q if "return" in x}
    need(replies[ids["query-kvm"]]["enabled"] and not replies[ids["query-status"]]["running"]
         and "quit" in ids, "QMP")
    cpus = {str(x["thread-id"]): 2*x["cpu-index"] + 2 for x in replies[ids["query-cpus-fast"]]}
    need(len(cpus) == n, "ncpus")
    for stage in ("before", "after"):
        snap = json.loads((folder/f"schedstat.{stage}.json").read_text())
        need(all(snap[t]["affinity"] == [cpu] for t, cpu in cpus.items()), "pinning")
    path = folder/"serial.log"
    raw = path.read_text()
    need(raw.count("KA_GUEST_DONE") == 1 and not mx.FAULT.search(raw)
         and not re.search(r"Oops:|WARNING:|Call Trace:|soft lockup|detected stalls|scheduling while atomic|FAIL", raw), "serial")
    if mode == "pair":
        result = trial(raw, g)
    elif mode == "old":
        result = old(raw, g)
    elif mode == "compat":
        v = int(g == "on")
        need(raw.count("P63COMPAT") == 1 and
             f"P63COMPAT mutex=768 rwsem=384 thread_rwlock=384 rt=0 mpi={v} spi={v} tpi={v} gpi=0 prove=1 cpus=4 readers_per_test=2 PASS" in raw, "compat")
        result = dict(compat=1)
    else:
        v5.audit(path.read_bytes(), "C" if g == "on" else g)
        result = dict(v5=1)
    return dict(guest=folder.name, serial=digest(path), kernel=digest(bz), initrd=digest(rd),
                start=meta["start"], end=meta["end"], cases=result)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("lab", type=Path)
    p.add_argument("--run", action="store_true")
    args = p.parse_args()
    lab = args.lab.resolve()
    if args.run:
        need(os.path.samefile("/proc/self/fd/9", Path.home()/".cache/kernadapt-proj63/host-heavy.lock"), "lease")
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    v5.verify_identity()
    records = []
    for mode, i, g, n, params, tags in sequence():
        folder = lab/"boots"/f"{mode}-{i:02}-{g}"
        b = lab/g
        bz = b/"bzImage"
        rd = b/f"{mode}.cpio" if mode in ("v5","old") else lab.parent/"busy.cpio"
        if not folder.exists() and args.run:
            with contextlib.redirect_stdout(sys.stderr):
                boot(folder, bz, rd, n, params, tags, 120)
        r = verify(folder, bz, rd, n, params, tags, mode, g)
        need(not records or records[-1]["end"] < r["start"], "overlap")
        records.append(r)
    need(len(records) == 72, "incomplete plan")
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()

