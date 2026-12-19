#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AI-assisted offline audit of the 2026-12-20 KA_CANCEL KVM batches."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace


def check(value, what):
    if not value:
        raise ValueError(what)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def host(folder, cpus, mode, kernel, ramdisk):
    start = load(folder / "identity.json")
    end = load(folder / "result.json")
    check(start["ok"] is False and end["ok"] is True and end["exit"] == 0, "exit")
    check(end == dict(start, ok=True, exit=0, end=end["end"]) and
          0 < end["end"] - start["start"] < start["timeout"] * 10**9, "identity")
    cmd = start["cmd"]
    params = f"console=ttyS0,115200 loglevel=7 panic=-1 nokaslr ka_cancel={mode}"
    check(cmd[-2:] == ["-append", params] and "pc,accel=kvm" in cmd and
          int(cmd[cmd.index("-smp")+1]) == cpus == start["cpus"] and
          start["kernel"] == kernel and start["initrd"] == ramdisk, "guest")
    check(not (folder / "stderr.log").read_bytes(), "stderr")
    qmp = [json.loads(x) for x in (folder / "qmp.jsonl").read_text().splitlines()]
    check("QMP" in qmp[0] and not any("error" in x for x in qmp), "monitor")
    ops = "qmp_capabilities query-status query-kvm query-cpus-fast cont quit".split()
    calls = [x for x in qmp if "id" in x]
    check(len(calls) == 12, "QMP length")
    for i, op in enumerate(ops):
        a, b = calls[2*i:2*i+2]
        check(a["execute"] == op and a["id"] == b["id"] == i+1 and "return" in b, op)
    ev = [x for x in qmp if "event" in x]
    check([x["event"] for x in ev] == ["RESUME", "SHUTDOWN"] and
          ev[-1]["data"]["reason"] == "host-qmp-quit", "shutdown")
    check(calls[3]["return"]["running"] is False and calls[5]["return"]["enabled"] is True,
          "KVM")
    ts = calls[7]["return"]
    check(sorted(x["cpu-index"] for x in ts) == list(range(cpus)), "vCPU")
    pins = {str(x["thread-id"]): 2*x["cpu-index"]+2 for x in ts}
    before = load(folder / "schedstat.before.json")
    after = load(folder / "schedstat.after.json")
    check(len(before) == cpus+1 and before.keys() == after.keys() and pins.keys() < before.keys(),
          "pin set")
    for tid in before:
        cpu = pins.get(tid, 0)
        for data in (before, after):
            check(data[tid]["cpu"] == cpu and data[tid]["affinity"] == [cpu], "affinity")
    return start, end["end"], params


def parse(line):
    data = {}
    for part in line.split():
        k, v = part.split("=")
        check(k not in data, "duplicate " + k)
        data[k] = int(v) if re.fullmatch("-?[0-9]+", v) else v
    return SimpleNamespace(**data)


def row(r, num, ordered, race, ids):
    check(r.n == num and r.base == r.final == 89 and r.boost == 19 and
          r.clean == r.reacquire == 1 and r.w_cpu in (0, 1) and r.rid > 0 and
          0 < r.rd_unlock <= r.rd_out, f"state {num}")
    pos = num - 1
    if pos < ordered * 8:
        arm, index = divmod(pos, ordered)
        check((r.group, r.run, r.slot, r.event, r.i, r.multi, r.skew_us) ==
              ("ordered", arm//4, arm//2 % 2, ("signal", "grant")[arm % 2], index, 0, 0),
              f"ordered {num}")
    else:
        group, index = divmod(pos - ordered*8, race)
        check(r.i == index and r.group == ("run", "sleep", "reuse")[group] and
              r.event == ("race" if index % 10 else "none") and r.multi == (index % 2 == 0)
              and -8 <= r.skew_us <= 8 and r.run in (0, 1) and r.slot in (0, 1)
              and (r.slot == 0 if group == 2 else r.run == 1-group), f"race {num}")
    role = int(r.group == "reuse" and r.i % 2)
    check(ids.setdefault(role, r.rid) == r.rid and len(set(ids.values())) == len(ids), "reuse")
    check(r.retained == (89 if r.event == "signal" else -1), "restoration")
    if r.event == "none":
        check(r.send == r.sent == r.rc == 0, "no signal")
    else:
        check(0 < r.send <= r.sent, "signal times")
    if r.event == "signal":
        check(r.rc == -4 and max(r.ret, r.sent) <= r.rd_unlock, "cancel first")
    if r.event == "grant":
        check(r.rc == 0 and r.ret <= r.send <= r.sent <= r.wr_unlock, "grant first")
    if r.rc == -4:
        check(r.order == r.wr_unlock == r.wr_out == 0 and r.send and
              0 <= r.response == r.ret-r.send <= 5_000_000_000, "EINTR")
    else:
        check(r.rc == r.response == 0 and r.order == 1 and
              r.rd_unlock <= r.ret <= r.wr_unlock <= r.wr_out, "grant")
    if r.multi:
        check(r.second == (1 if r.rc else 2) and
              (r.rd_unlock if r.rc else r.wr_unlock) <= r.next_ret <= r.next_out, "writer 2")
    else:
        check(r.second == r.next_ret == r.next_out == 0, "single")


def serial(raw, mode, cpus, params):
    check(raw.count("Linux version 6.18.0 ") == raw.count("Lock dependency validator:") ==
          raw.count("Kernel command line: " + params + "\n") == raw.count("KA_GUEST_DONE") == 1
          and raw.strip().endswith("KA_GUEST_DONE"), "boot")
    check(not re.search(r"\bBUG:|WARNING:|Oops:|Kernel panic|Call Trace:|\bFAIL\b|possible .*locking|"
                        r"bad unlock balance|inconsistent lock state|INFO: task .* blocked|"
                        r"scheduling while atomic|turning off the locking correctness validator|"
                        r"sleeping function called|soft lockup|hard LOCKUP", raw, re.I), "diagnostic")
    lines = [x.split("KA_CANCEL ")[1] for x in raw.splitlines() if "KA_CANCEL " in x]
    check(lines.pop(0) == f"BEGIN mode={mode} cpus={cpus} preempt=1 rt_debug=1 "
          "rwsem_debug=1 alloc_debug=1", "BEGIN")
    e = lines.pop()
    check(e.startswith("END mode=" + mode + " "), "END")
    end = parse(e[4:])
    ordered = {"smoke": 1, "ordered": 100}.get(mode, 0)
    race = {"smoke": 3, "race": 50}.get(mode, 0)
    progress = {"smoke": 1, "progress": 1000}.get(mode, 0)
    release = {"smoke": 4, "release": 10000}.get(mode, 0)
    ids, rows = {}, []
    for n in range(1, ordered*8 + race*3 + 1):
        line = lines.pop(0)
        check(line.startswith("ROW "), "row")
        r = parse(line[4:])
        row(r, n, ordered, race, ids)
        rows.append(r)
    if progress:
        p = progress
        check(lines.pop(0) == f"PROGRESS last={p} count_cancel={p} downgrade={p} "
              f"empty_try={p*3} clean=1", "progress")
    rec = None
    if release:
        line = lines.pop(0)
        check(line.startswith("RELEASE "), "release")
        rec = parse(line[8:])
        check(rec.n == rec.multi == rec.slow == release and rec.deferred == 0 and
              0 < rec.p99_ns <= rec.max_ns and rec.balanced == 1, "release summary")
    hidden = progress + release//2
    good = sum(r.rc == -4 and r.response <= 100_000_000 for r in rows)
    check(not lines and end.total == end.reacquire == len(rows)+3*progress+release and
          end.cancel == hidden + sum(r.rc == -4 for r in rows) and
          end.cancel + end.grants == end.total and good <= end.within100ms <= good+hidden, "totals")
    return rows, rec, end


def summary(rows):
    ns = sorted(r.response for r in rows if r.rc == -4)
    return dict(total=len(rows), cancelled=len(ns), grants=len(rows)-len(ns),
                within100ms=sum(x <= 100_000_000 for x in ns),
                p99_ns=ns[(99*len(ns)-1)//100] if ns else None,
                max_ns=max(ns, default=None), multi=sum(r.multi for r in rows),
                no_signal=sum(r.event == "none" for r in rows))


def main(root, progress):
    report = {"boots": {}, "release": {}, "groups": {}}
    records, starts, serials, spans = [], set(), set(), []
    ramdisk = sha(root/"busy.cpio")
    for arm, manifest in (
            ("cancel01", "441cae5e94dc99de05883aa7d90f30d109f63437bab1b92eba78b748eef51f3a"),
            ("cancel02", "3cbbee71fd7ee575aa820579cc085212bf9147bd89a50fb0fc691a0409ae4a4c")):
        build = root / arm
        check(sha(build/"files.sha256") == manifest, arm)
        hashes = {Path(n).name: h for h, n in
                  (line.split() for line in (build/"files.sha256").read_text().splitlines())}
        for name in ("bzImage", ".config", "Makefile", "rwsem.c"):
            check(sha(build/name) == hashes[name], name)
        check(sha(root/"cancel02/ka3_cancel.c") == hashes["ka3_cancel.c"], "fixture")
        cfg = (build/".config").read_text().splitlines()
        for key in ("PREEMPT PREEMPT_COUNT DEBUG_RT_MUTEXES DEBUG_RWSEMS LOCKDEP "
                    "DEBUG_ATOMIC_SLEEP PROVE_LOCKING DEBUG_LOCK_ALLOC PROJ63_RWSEM_PI "
                    "PROJ63_RWSEM_READER_PI").split():
            check(f"CONFIG_{key}=y" in cfg, key)
        check("CONFIG_PREEMPT_RT=y" not in cfg, "RT")
        cases = [("smoke", 4)]
        if arm == "cancel02":
            cases += [("ordered", 4), ("race", 4)]
            cases += [(f"race-4-{i}", 4) for i in range(2, 21)]
            cases += [(f"release-{c}-{i}", c) for c in (2, 4, 6) for i in range(1, 21)]
            if progress:
                cases += [(f"progress-4-{21 if i == 20 and not (root / 'cancel02/progress-4-20/result.json').exists() else i}", 4) for i in range(1, 21)]
        for name, cpus in cases:
            folder = build / name
            mode = name.split("-")[0]
            try:
                start, end, params = host(folder, cpus, mode, hashes["bzImage"], ramdisk)
                digest = sha(folder/"serial.log")
                check(start["start"] not in starts and digest not in serials, "duplicate")
                starts.add(start["start"])
                serials.add(digest)
                spans.append((start["start"], end))
                rows, rec, totals = serial((folder/"serial.log").read_text(), mode, cpus, params)
            except Exception as exc:
                raise ValueError(str(folder)) from exc
            report["boots"][arm+"/"+name] = dict(vars(totals), serial_sha256=digest,
                                                release=vars(rec) if rec else None)
            if mode in ("race", "ordered"):
                records.extend(rows)
            if mode == "smoke":
                report[arm] = [r.response for r in rows if r.group == "ordered"
                               and r.event == "signal" and r.run]
            if mode == "release":
                report["release"].setdefault(cpus, []).append((rec.p99_ns, rec.max_ns))
    spans.sort()
    check(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), "overlap")
    for k, pairs in report["release"].items():
        p, m = zip(*pairs)
        report["release"][k] = dict(boots=len(p), p99_ns_range=[min(p), max(p)], max_ns=max(m))
    for g in ("ordered", "run", "sleep", "reuse"):
        report["groups"][g] = summary([r for r in records if r.group == g])
    report["all_detail"] = summary(records)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args()
    main(args.root, args.progress)

