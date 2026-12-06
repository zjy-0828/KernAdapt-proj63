"""Attribute trace-enabled LockCoop slice increases to real ordinary mutex wait intervals."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
from collections import Counter
from contextlib import redirect_stdout
import io
import sys

from audit import require, verify


def parse_events(text):
    # An unbuffered libbpf stderr line can split a buffered stdout event at
    # any byte. Keep the raw file immutable and remove this exact marker.
    normalized = text.replace("EXIT: unregistered from user space\n", "")
    records = []
    for line in normalized.splitlines():
        if not line.startswith("MUTEX_PI ns="):
            continue
        values = {k: int(v, 16 if k in ("lock", "backend") else 10)
                  for k, v in re.findall(r"(\w+)=(-?[0-9a-f]+)\b", line)}
        require(values.keys() == {"ns", "kind", "site", "lock", "backend", "owner",
                                  "waiter", "donor", "before", "after", "result"},
                f"incomplete event in {line}")
        records.append(values)
    return records


def summarize(path, pi):
    meta = json.loads((path.parent / "boot.json").read_text())
    require(meta["exit"] == 0 and meta["serial_sha"] == hashlib.sha256(path.read_bytes()).hexdigest(),
            "boot raw checksum")
    with redirect_stdout(io.StringIO()):
        owners, waiters = verify(path, pi)
    text = path.read_text()
    require(text.count("MUTEX_PI_STATUS lost=0 map_failed=0") == 1, "incomplete event capture")
    events = parse_events(text)
    results = []
    for o in owners:
        ws = {w["tid"]: w for w in waiters if w["trial"] == o["trial"]}
        same_lock = [e for e in events if e["lock"] == o["lock"]]
        owner_scope = [e for e in same_lock if e["owner"] == o["owner"]
                       and o["held"] <= e["ns"] < o["work_end"]]
        pairs = []
        for tid, w in ws.items():
            begins = [e for e in owner_scope if e["kind"] == 1 and e["waiter"] == tid]
            ends = [e for e in same_lock if e["kind"] == 4 and e["waiter"] == tid]
            require(len(begins) == len(ends) == 1, "wait edge multiplicity")
            start, end = begins[0], ends[0]
            require(start["backend"] == end["backend"] and start["result"] == (8 if pi else 32)
                    and w["req"] <= start["ns"] < o["work_end"] <= end["ns"] <= w["acq"],
                    "same waiter, backend and public lock interval")
            pairs.append((start, end))
        site = Counter()
        fanin = Counter()
        for e in owner_scope:
            if e["kind"] != 8:
                continue
            require(e["before"] < e["after"] and e["result"] == 120, "effective slice increase")
            active = sum(start["backend"] == e["backend"] and start["ns"] <= e["ns"] < end["ns"]
                         for start, end in pairs)
            require(active > 0, "grant lacks a real same-lock waiter")
            fanin[active] += 1
            site[e["site"]] += 1
        begin = min(s["ns"] for s, _ in pairs)
        skips = sum(e["kind"] in (6, 7) for e in owner_scope)
        delta = sorted({e["after"]-e["before"] for e in owner_scope if e["kind"] == 8})
        results.append(dict(trial=o["trial"], owner=o["owner"], lock=hex(o["lock"]),
                            real_waits=len(pairs), slice_increases=sum(site.values()),
                            with_four_or_more=sum(n for w, n in fanin.items() if w >= 4),
                            delta_ns="|".join(map(str, delta)), tick=site[4], running=site[1],
                            enqueue=site[2], dispatch=site[3], explicit_skips=skips,
                            first_req_to_begin_ns=begin-min(w["req"] for w in ws.values()),
                            rival_batches=o["rival_batches"]))
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pi", type=int, choices=(0, 1), required=True)
    p.add_argument("serial", type=Path)
    args = p.parse_args()
    rows = summarize(args.serial, args.pi)
    out = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
