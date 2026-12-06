#!/usr/bin/env python3
"""Rebuild event/sample tables and validate synchronization directly from serial logs."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import sys

from chain_checks import CASES as CHAIN_CASES, check_chain

CASES = ("uncontended", "inversion", "multiple", "cancel", "fatal")
BASE = {"L": 79, "M": 49, "W": 39, "H": 19}  # Linux normal_prio, for FIFO 20/50/60/80
NUMERIC = ("lock_id", "tid", "cpu", "ns", "base", "eff", "value")
EVENT_FIELDS = ("pair", "group", "variant", "mode", "case", "lock_id", "role",
                "tid", "cpu", "name", "ns", "base", "eff", "value")
FAULT = re.compile(r"Kernel panic|BUG:|WARNING: CPU:|DEBUG_LOCKS_WARN_ON|possible (?:circular locking dependency|recursive locking)|turning off the locking correctness validator")


def write_json(path, data):
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


def write_csv(path, rows, fields=None):
    if fields is None:
        fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def decode(serial):
    records = {k: [] for k in ("start", "event", "begin", "end", "complete")}
    errors = []
    for line in serial.splitlines():
        _, sep, message = line.partition("P63 ")
        if not sep:
            continue
        kind, _, values = message.strip().partition(" ")
        if kind not in records:
            errors.append(message.strip())
            continue
        try:
            record = dict(item.split("=", 1) for item in values.split())
            if kind == "event":
                if set(record) != set(EVENT_FIELDS[4:]):
                    raise ValueError("unexpected event fields")
                for key in NUMERIC:
                    record[key] = int(record[key])
            records[kind].append(record)
        except (ValueError, KeyError) as exc:
            errors.append(f"malformed serial record {message}: {exc}")
    return records, errors


def check_case(case, events, pi, row):
    table = {(e["role"], e["name"]): e for e in events}
    errors = []

    def check(ok, description):
        if not ok:
            errors.append(description)

    def ev(role, name):
        return table[role, name]

    def ns(role, name):
        return ev(role, name)["ns"]

    def priority(name, expected):
        actual = ev("L", name)["eff"]
        row[f"L_{name}_prio"] = actual
        check(actual == expected, f"L.{name} effective {actual}, expected {expected}")

    lock_id = 2 if row["mode"] == "rtmutex" else 1
    check(len(table) == len(events), "duplicate event")
    tids = {}
    for e in events:
        role = e["role"]
        check(e["lock_id"] == lock_id and e["cpu"] == 1, "wrong lock or test CPU")
        check(e["base"] == BASE.get(role) and e["tid"] > 0, "base priority or tid")
        check(tids.setdefault(role, e["tid"]) == e["tid"], "actor changed")
    check(len(set(tids.values())) == len(tids), "actors share tid")
    row.update(lock_id=lock_id, **{f"{role}_tid": tid for role, tid in tids.items()})
    try:
        low, w, h = BASE["L"], BASE["W"], BASE["H"]
        priority("held", low)
        priority("after_unlock", low)
        check(ns("L", "held") <= ns("L", "work_start") <= ns("L", "before_unlock")
              <= ns("L", "after_unlock"), "owner work/unlock order")
        # Precomputed workload checksum is independent of elapsed time.
        check(ev("L", "before_unlock")["value"] == checksum(250000), "owner workload")
        if case == "uncontended":
            row["wait_ns"] = ns("L", "held") - ns("L", "attempt")
            check(ns("L", "try_acquired") >= ns("L", "after_unlock"), "trylock after unlock")
            priority("before_unlock", low)
        else:
            waiter_roles = ["H", "W"] if case in ("multiple", "cancel") else ["H"]
            for role in waiter_roles:
                wait_state = {"cancel": 1, "fatal": 258}.get(case, 2)
                sleep = ev(role, "blocked")
                check(sleep["value"] == wait_state and sleep["eff"] == BASE[role],
                      f"{role} sleep state or donor priority")
                snap = ev("L", f"after_{role}_blocked")
                check(ns("L", "held") <= ns(role, "attempt") <= ns(role, "blocked")
                      <= snap["ns"] <= ns("L", "before_unlock"), f"{role} actual wait order")
                check(snap["value"] == tids[role], f"{role} waiter/owner pairing")
            priority("after_H_blocked", h if pi else low)
            if case in ("cancel", "fatal"):
                for role in waiter_roles:
                    signal = ev(role, "signal")
                    interrupted = ev(role, "interrupted")
                    check(signal["value"] == (9 if case == "fatal" else 10), "signal number")
                    check(ns(role, "blocked") <= signal["ns"] <= interrupted["ns"]
                          <= ns("L", f"after_{role}_exit") <= ns("L", "before_unlock"), "cancel/exit order")
                    check(interrupted["value"] == -4 and (role, "acquired") not in table, "expected EINTR")
                    check(ev("L", f"after_{role}_exit")["value"] == tids[role], "withdrawn donor tid")
                priority("before_unlock", low)
                priority("after_H_exit", w if pi and case == "cancel" else low)
                if case == "cancel":
                    priority("after_W_blocked", w if pi else low)
                    priority("after_W_exit", low)
                    check(ns("W", "blocked") < ns("H", "blocked")
                          < ns("L", "after_H_exit") < ns("L", "after_W_exit"), "withdrawal order")
            else:
                for role in waiter_roles:
                    check(ns("L", "before_unlock") <= ns(role, "acquired"), "waiter entered before release")
                priority("before_unlock", h if pi else low)
                row.update(H_attempt_ns=ns("H", "attempt"), H_acquire_ns=ns("H", "acquired"))
                row["wait_ns"] = row["H_acquire_ns"] - row["H_attempt_ns"]
                if case == "multiple":
                    check(ns("H", "blocked") < ns("W", "blocked"), "expected lower donor to arrive last")
                    priority("after_W_blocked", h if pi else low)
                if case == "inversion":
                    gate = ns("L", "gates_open")
                    m_start, m_end = ns("M", "work_start"), ns("M", "work_end")
                    check(ns("H", "blocked") <= gate <= min(m_start, ns("L", "work_start")), "release gate")
                    check(ev("M", "work_end")["value"] == checksum(12000000) and m_start < m_end, "interferer workload")
                    if pi:
                        check(ns("H", "acquired") <= m_start, "M ran before boosted L could serve H")
                    else:
                        check(m_end <= ns("L", "work_start"), "M did not delay L")
                    row.update(gate_ns=gate, gate_to_H_ns=ns("H", "acquired") - gate,
                               M_start_ns=m_start, M_end_ns=m_end)
    except KeyError as exc:
        errors.append(f"missing event or value {exc}")
    if "wait_ns" in row:
        check(row["wait_ns"] >= 0, "negative latency")
    return errors


def checksum(n):
    # Signed 32-bit value of n iterations of the guest's affine recurrence.
    a, b, x = 1664525, 1013904223, 1
    while n:
        if n & 1:
            x = (a * x + b) & 0xffffffff
        b = ((a + 1) * b) & 0xffffffff
        a = (a * a) & 0xffffffff
        n >>= 1
    return x if x < (1 << 31) else x - (1 << 32)


def analyze(out):
    run = json.loads((out / "run.json").read_text())
    chain = run.get("chain_protocol", 0)
    if type(chain) is not int or chain not in (0, 1):
        raise ValueError("unsupported chain protocol")
    if chain and run["groups"] != [["off", "native"], ["on", "native"]]:
        raise ValueError("two-lock chain requires ordinary mutex OFF/ON")
    cases = CASES + CHAIN_CASES if chain else CASES
    configs_ok = {}
    for variant, image in run["images"].items():
        config = out / f"{variant}.config"
        configs_ok[variant] = (config.is_file() and
                               hashlib.sha256(config.read_bytes()).hexdigest() == image["config_sha256"])
    samples, raw_events, boots = [], [], []
    for pair in range(1, run["pairs"] + 1):
        for variant, mode in run["groups"]:
            group = mode if variant == "baseline" else variant
            stem = f"{pair:02d}-{group}"
            meta_path = out / f"{stem}.json"
            meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
            log = out / f"{stem}.serial.txt"
            data = log.read_bytes() if log.exists() else b""
            serial = data.decode(errors="replace")
            records, boot_errors = decode(serial)
            base = dict(pair=pair, group=group, variant=variant, mode=mode)
            if any(meta.get(key) != value for key, value in base.items()):
                boot_errors.append("boot metadata does not match the scheduled group/pair")
            if not configs_ok.get(variant):
                boot_errors.append("missing or changed kernel configuration")
            if meta.get("status") != "exited" or meta.get("returncode") != 0:
                boot_errors.append(f"guest process {meta.get('status', 'not attempted')} rc={meta.get('returncode')}")
            if meta.get("serial_sha256") != hashlib.sha256(data).hexdigest():
                boot_errors.append("missing or changed serial evidence")
            start = records["start"]
            expected = dict(mode=mode, cpus="2", rt="0", scx="0", proxy="0",
                            pi_config=str(int(variant == "on")), critical_iters="250000", medium_iters="12000000")
            if len(start) != 1 or any(start[0].get(k) != v for k, v in expected.items()):
                boot_errors.append("kernel/fixture configuration mismatch")
            if len(start) != 1 or start[0].get("chain_protocol", "0") != str(chain):
                boot_errors.append("guest chain protocol differs from manifest")
            if (tuple(r.get("case") for r in records["begin"]) != cases or
                tuple(r.get("case") for r in records["end"]) != cases or
                {r["case"] for r in records["event"]} != set(cases)):
                boot_errors.append("unexpected, missing or unordered suite cases")
            if (len(records["complete"]) != 1 or "P63_POWEROFF" not in serial or
                not re.search(r"P63_GUEST release=\S+ online=0-1 sched_ext=absent", serial)):
                boot_errors.append("missing guest completion/status/poweroff")
            fault = FAULT.search(serial)
            if fault:
                boot_errors.append(f"kernel diagnostic: {fault.group()}")
            raw_events.extend(dict(**base, **e) for e in records["event"])
            failed = []
            for case in cases:
                row = dict(**base, case=case)
                errors = boot_errors.copy()
                starts = [r for r in records["begin"] if r.get("case") == case]
                ends = [r for r in records["end"] if r.get("case") == case]
                lock_id = "3" if case in CHAIN_CASES else ("2" if mode == "rtmutex" else "1")
                if starts != [dict(case=case, lock_id=lock_id)] or ends != [dict(case=case, violations="0", in_lock="0")]:
                    errors.append("case incomplete or mutual exclusion/exit failed")
                events = [e for e in records["event"] if e["case"] == case]
                if case in CHAIN_CASES:
                    errors += check_chain(case, events, variant == "on", row)
                else:
                    errors += check_case(case, events, mode == "rtmutex" or variant == "on", row)
                row.update(valid=int(not errors), errors=" | ".join(errors))
                samples.append(row)
                if errors:
                    failed.append(case)
            boots.append(dict(**base, status=meta.get("status", "not attempted"),
                              valid=int(not failed), failed_cases=" ".join(failed),
                              errors=" | ".join(boot_errors)))
    write_csv(out / "events.csv", raw_events, EVENT_FIELDS)
    write_csv(out / "samples.csv", samples)
    write_csv(out / "boots.csv", boots)
    summary = []
    for group in dict.fromkeys(r["group"] for r in samples):
        for case in cases:
            rows = [r for r in samples if r["group"] == group and r["case"] == case]
            valid = [r for r in rows if r["valid"]]
            s = dict(group=group, case=case, attempted=len(rows), valid=len(valid), failed=len(rows)-len(valid))
            for metric in ("wait_ns", "gate_to_H_ns"):
                values = sorted(r[metric] for r in valid if metric in r)
                if values:
                    s[metric + "_median"] = statistics.median(values)
                    s[metric + "_p95"] = values[math.ceil(len(values)*0.95)-1]
                    s[metric + "_max"] = values[-1]
                    if len(values) >= 100:
                        s[metric + "_p99"] = values[math.ceil(len(values)*0.99)-1]
            summary.append(s)
    write_csv(out / "summary.csv", summary)
    print(f"{sum(b['valid'] for b in boots)}/{len(boots)} valid boots, "
          f"{sum(r['valid'] for r in samples)}/{len(samples)} valid cases")
    return int(any(not b["valid"] for b in boots))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    sys.exit(analyze(parser.parse_args().out))
