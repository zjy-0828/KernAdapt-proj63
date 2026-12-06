#!/usr/bin/env python3
"""Validate public admission, locked queue snapshots and incompatible negative controls."""
import argparse
from hashlib import sha256
from pathlib import Path
import re


def require(value, why):
    if not value:
        raise ValueError(why)


def audit(path, mode, reader_pi, lockdep):
    raw = path.read_bytes()
    s = raw.decode(errors="replace")
    require(re.search(r"Kernel command line:.*\bproj63\.rwsem_progress=" + mode + r"(?:\s|$)", s), "boot mode")
    require(s.count("reboot: Power down") == 1, "power down")
    require(not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.* at |soft lockup|possible circular locking|inconsistent lock state|rcu: .*detected stalls", s, re.I), "kernel diagnostic")
    records = {}
    done = []
    for name, body in re.findall(r"\bP63PG (case|done)([^\r\n]*)", s):
        if name == "done":
            done.append(body)
            continue
        pairs = dict(re.findall(r"(\w+)=([^\s]+)", name + body))
        identity = pairs.pop("case"), pairs.pop("phase")
        require(identity not in records, "duplicate phase " + str(identity))
        records[identity] = {
            k: int(v, 16 if k in ("fifo", "order", "grants", "tree") else 10)
            for k, v in pairs.items()
        }
    reclaim = int(mode != "baseline")
    tail = int(mode == "reclaim")
    summary = f" cases={6+reclaim} reclaim={reclaim} tail={tail} reader_pi={reader_pi} lockdep={lockdep}"
    # The original six-case snapshot also exists as a pre-rotation negative.
    old = f" cases=6 reclaim=0 reader_pi={reader_pi} lockdep={lockdep}"
    require(done == [summary] or (mode == "baseline" and done == [old]), "suite identity")
    expected = {}
    def phase(case, name, **fields):
        expected[case, name] = fields
    idle = dict(count=-(1 << 31), owner=-1, fifo=0, tree=0, slots=0, inside_r=0, inside_w=0)
    for case in ("batch", "cancel_before", "cancel_after", "downgrade", "transfer", "reserved"):
        phase(case, "idle", **idle)
    phase("batch", "initial_queue", fifo=0x3f, order=0x123456, tree=0xbf, count=1 << 30)
    phase("batch", "first_four", fifo=0x70, order=0x567, tree=0x170, count=4, owner=7, inside_r=4)
    phase("batch", "first_writer", fifo=0x70, count=1 << 30, owner=7, inside_w=1)
    phase("cancel_before", "removed", fifo=2, tree=2, count=1 << 30)
    phase("cancel_after", "committed_before_signal", fifo=0, tree=1, count=-(1 << 31)+1)
    phase("downgrade", "three", fifo=0, count=3, owner=7, inside_r=3)
    phase("transfer", "after_reader_exit", fifo=0, count=1, owner=7, slots=0, inside_r=1)
    phase("reserved", "credit_before_writer", fifo=0, tree=0x81, count=-(1 << 31)+1, slots=0)
    phase("reserved", "medium", reclaim=reclaim, R_prio=79, H_prio=19)
    if reclaim:
        phase("reserved", "writer_during_medium", fifo=1, tree=1, count=1 << 30, owner=7, slots=0, inside_r=0)
        expected["reserved", "credit_before_writer"]["grants"] = 1
        expected["cancel_after", "committed_before_signal"]["grants"] = 1
        phase("rotation", "after_expiry", fifo=0x4f, order=0x71234 if tail else 0x12347,
              grants=0, count=1 << 30, inside_r=0)
        phase("rotation", "second_handoff", fifo=8 if tail else 0x40, grants=7 if tail else 0xf,
              count=-(1 << 31)+4, inside_r=tail)
        phase("rotation", "idle", **idle)
    else:
        phase("reserved", "blocked_during_medium", fifo=0, tree=1, count=1, owner=7, slots=0, inside_r=0)
    require(records.keys() == expected.keys(), "missing or extra phases")
    for key, fields in expected.items():
        require(all(records[key].get(k) == v for k, v in fields.items()), f"{key}: {records[key]} expected {fields}")
    medium = records["reserved", "medium"]
    require(medium["ticks_after"] > medium["ticks_before"] and medium["duration_ns"] > 0, "medium did not run")
    return sha256(raw).hexdigest(), len(records), medium["duration_ns"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("baseline", "head", "reclaim"), required=True)
    p.add_argument("--reader-pi", type=int, choices=(0, 1), required=True)
    p.add_argument("--lockdep", type=int, choices=(0, 1), required=True)
    p.add_argument("--expect", type=int, required=True)
    p.add_argument("serial", type=Path, nargs="+")
    a = p.parse_args()
    require(a.expect == len(a.serial) and a.expect > 0, "boot count")
    seen = set()
    for f in a.serial:
        digest, phases, duration = audit(f, a.mode, a.reader_pi, a.lockdep)
        require(digest not in seen, "reused serial")
        seen.add(digest)
        print(f"{f.name} sha256={digest} phases={phases} medium_observation_ns={duration}")
    print(f"{len(seen)} valid {a.mode} boots")


if __name__ == "__main__":
    main()
