#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check stage3 guest.py records, derive per-boot values, then pair by block.

AI-assisted. Inputs are read-only. Use --matrix only for the complete series.
Window statistics from the guest are checked for consistency. Each fixed H
quantile is recomputed from 1,024 raw observations in the serial log.
"""
import argparse
from functools import lru_cache
import hashlib
from itertools import permutations
import json
from pathlib import Path
import re
from statistics import median


ARMS = {(0, 0): "N", (1, 0): "W", (1, 1): "R"}
FIXED = [(1, 8192, 8192), (0, 8192, 8192), (2, 8192, 8192),
         (2, 16384, 2048), (2, 2048, 16384)]
LOADS = [(2, 0, 0, -1), (2, 1, 0, -1), (2, 0, 1, -1), (2, 1, 1, -1),
         (2, 1, 0, -1), (1, 1, 0, -1)]
LOADS += [(n, 1, 0, slow) for n in (2, 3, 8) for slow in (0, 1)]
BAD = re.compile(r"\bBUG:|\bWARNING:|Oops:|Call Trace:|Kernel panic|\bFAIL\b|"
                 r"bad unlock balance|possible circular locking|inconsistent lock state|"
                 r"INFO: task .* blocked|scheduling while atomic|soft lockup|hard LOCKUP|"
                 r"watchdog:.*lockup|rcu: .*stall|detected stalls|KASAN:|UBSAN:", re.I)
DIGEST = re.compile("[0-9a-f]{64}")
MASK = (1 << 32) - 1


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_json(path):
    return json.loads(path.read_text())


def qmp_check(path):
    lines = [json.loads(s) for s in (path / "qmp.jsonl").read_text().splitlines()]
    require("QMP" in lines[0], "QMP greeting")
    names = ["qmp_capabilities", "query-status", "query-kvm", "query-cpus-fast",
             "cont", "quit"]
    stream = [r for r in lines[1:] if "event" not in r]
    require(len(stream) == 2 * len(names), "QMP transaction count")
    for i, name in enumerate(names, 1):
        command, reply = stream[2 * i - 2:2 * i]
        require(command["execute"] == name and command["id"] == reply["id"] == i
                and "return" in reply, f"QMP {name}")
    require(stream[3]["return"]["running"] is False and
            stream[5]["return"]["enabled"] is True, "paused KVM")
    vcpus = stream[7]["return"]
    require(sorted(c["cpu-index"] for c in vcpus) == list(range(6)), "vCPUs")
    pins = {str(c["thread-id"]): 2 + 2 * c["cpu-index"] for c in vcpus}
    before = read_json(path / "schedstat.before.json")
    after = read_json(path / "schedstat.after.json")
    require(len(pins) == 6 and len(before) == 7 and before.keys() == after.keys()
            and pins.keys() < before.keys(), "QEMU task set")
    for tid, initial in before.items():
        cpu = pins.get(tid, 0)
        final = after[tid]
        require(initial["cpu"] == final["cpu"] == cpu and
                initial["affinity"] == final["affinity"] == [cpu], "affinity")
        a, b = (list(map(int, x["schedstat"].split())) for x in (initial, final))
        require(len(a) == len(b) == 3 and b[0] > a[0], "thread did not execute")
    return sorted(map(int, pins))


def identity(path):
    first = read_json(path / "identity.json")
    last = read_json(path / "result.json")
    require(first["ok"] is False and last["ok"] is True and last["exit"] == 0,
            "incomplete guest")
    require(all(first[k] == last.get(k) for k in first if k != "ok"),
            "identity/result mismatch")
    for key in ("boot", "kernel", "initrd", "bios", "qemu"):
        require(DIGEST.fullmatch(first[key]), key)
    require(last["end"] > last["start"] and last["cpus"] == 6, "guest metadata")
    cmd = first["cmd"]
    for key, value in (("-machine", "pc,accel=kvm"), ("-cpu", "host"),
                       ("-smp", "6"), ("-serial", "file:serial.log"), ("-nic", "none")):
        require(cmd.count(key) == 1 and cmd[cmd.index(key) + 1] == value, key)
    require(cmd.count("-append") == 1 and "-S" in cmd, "guest command")
    last["params"] = cmd[cmd.index("-append") + 1]
    last["tids"] = qmp_check(path)
    return last


@lru_cache(maxsize=None)
def affine(steps):
    # One step maps x to a*x+b modulo 2^32. Sum over arithmetic input seeds.
    a, b = 1, 0
    for _ in range(steps):
        a, b = (a * 1664525) & MASK, (b * 1664525 + 1013904223) & MASK
    return a, b


def checksum(count, seed, steps, stride=1):
    a, b = affine(steps)
    return (a * (count * seed + stride * count * (count - 1) // 2) + b * count) & MASK


def p99(values):
    return sorted(values)[(99 * len(values) + 99) // 100 - 1]


class Serial:
    def __init__(self, path, params):
        data = (path / "serial.log").read_bytes()
        raw = data.decode().replace("\r\n", "\n")
        require(not BAD.search(raw), "kernel warning, lockup or failure")
        require(raw.count("KA_GUEST_DONE") == 1 and
                raw.count("KA_PRESSURE END") == 1 and
                raw.index("KA_PRESSURE END") < raw.index("KA_GUEST_DONE"),
                "completion markers")
        require("Command line: " + params + "\n" in raw, "serial command line")
        self.digest = hashlib.sha256(data).hexdigest()
        self.rows = [s.split("KA_PRESSURE ", 1)[1].split()
                     for s in raw.splitlines() if "KA_PRESSURE " in s]
        self.index = 0
        self.last = 0
        self.clock = re.findall(r"clocksource: Switched to clocksource (\S+)", raw)
        self.throttling = len(re.findall(r"RT throttling activated", raw))
        self.unstable = bool(re.search(r"Marking .*unstable|clocksource .*unstable", raw))

    def fields(self, key, n):
        require(self.index < len(self.rows), "missing " + key)
        row = self.rows[self.index]
        self.index += 1
        require(row[0] == key and len(row) == n + 1, f"expected {key}, got {row}")
        return row[1:]

    def numbers(self, key, n):
        return list(map(int, self.fields(key, n)))


def solo(serial):
    rates = {}
    for i, name in enumerate(("read_ops_s", "write_ops_s")):
        elapsed = 0
        for batch in range(16):
            op, seq, dt, value = serial.numbers("SOLO", 4)
            require((op, seq) == (i, batch) and dt > 0 and
                    value == checksum(2048, 0, 16), "solo work")
            elapsed += dt
        rates[name] = 32768 * 1e9 / elapsed
    return rates


def handoff(serial, case, arm):
    idx, medium, s0, s1, *sums = serial.numbers("FIX", 9)
    require(idx == case and (medium, s0, s1) == FIXED[case], "fixed load")
    expected = [checksum(1032, -16, s0, 2), checksum(1032, -15, s1, 2),
                checksum(1032, -8, 64)]
    expected += [checksum(1032, -8, 48000)] * medium + [0] * (2 - medium)
    require(sums == expected, "fixed workload checksum")
    wait, tail, total = [], [], []
    delays, times, finish = [[], []], [[], []], [[], []]
    held, overlapping, boost0, boost1 = 0, 0, 0, 0
    for j in range(1024):
        row = serial.numbers("H", 16)
        (test, n, gate, req, got, rel, a, b, p, c, d, q, m0, e0, m1, e1) = row
        require((test, n) == (case, j) and gate > serial.last and
                0 <= req <= got <= rel and 0 <= a < b <= got and 0 <= c < d <= got,
                f"fixed timestamps {case}/{j}")
        require(p in (89, 19) and q in (84, 19) and
                (arm == "R" or (p, q) == (89, 84)), "reader priority")
        for k, (start, end) in enumerate(((m0, e0), (m1, e1))):
            if k < medium:
                require(0 <= start < end, "medium interval")
                delays[k].append(start)
                times[k].append(end - start)
                finish[k].append(end)
            else:
                require(start == end == 0, "unexpected interferer")
        held += req < min(b, d)
        overlapping += max(a, c) < min(b, d)
        boost0 += p == 19
        boost1 += q == 19
        wait.append(got - req)
        tail.append(got - max(b, d))
        total.append(max(rel, e0, e1))
        serial.last = gate + total[-1]
    return dict(case=case, requests=len(wait), both_held_at_request=held,
                work_intersection=overlapping, last_priority_19=[boost0, boost1],
                p50_ns=median(wait), p99_ns=p99(wait), max_ns=max(wait),
                last_read_pre_unlock_to_grant_p99_ns=p99(tail),
                background_start_p99_ns=[p99(x) for x in delays[:medium]],
                background_elapsed_p99_ns=[p99(x) for x in times[:medium]],
                background_finish_p99_ns=[p99(x) for x in finish[:medium]],
                gate_to_last_measured_endpoint_p99_ns=p99(total))


def window(serial, case, arm):
    index, nr, mixed, paced, long_id, begin, cut, drain = serial.numbers("WINDOW", 8)
    require(index == case and (nr, mixed, paced, long_id) == LOADS[case], "window load")
    require(serial.last < begin < cut <= drain and
            cut - begin == (250_000_000 if case < 4 else 2_000_000_000), "window bounds")
    roles, pids, recovery = {}, set(), []
    last_prime = serial.last
    for idx in range(nr + 3):
        row = serial.numbers("ROW", 23)
        (test, i, pid, cpu, fifo, prime, half1, half2, pending, first,
         req, got, drop, peak_req, peak_got, observed, quantile, min_gap,
         retry, retry_got, retry_drop, value, boosts) = row
        require(all(x >= 0 for x in row) and (test, i) == (case, idx) and
                pid > 0 and pid not in pids, "role identity")
        pids.add(pid)
        reader = i < nr
        j = i if reader else i - nr
        name = ("R" if reader else "W") + str(j)
        acquired = half1 + half2
        count = acquired + pending
        require(count and pending in (0, 1) and pending == int(got >= cut),
                f"invalid drain {case}/{name}")
        require(begin <= first <= req < cut and req <= got <= drop <= drain and
                first <= peak_req <= req and peak_req <= peak_got <= drop,
                f"request timestamps {case}/{name}")
        peak = peak_got - peak_req
        lower = max(cut - req, 0) if pending else 0
        require(0 <= quantile <= peak and 0 <= observed <= peak and
                max(min(peak_got, cut) - peak_req, min(got, cut) - req) <= observed
                and got - req <= peak, f"wait bounds {case}/{name}")
        if peak_req == req:
            require(peak_got == got, "final maximum")
        else:
            require(peak_got <= req, "overlap of one actor's requests")
        if count == 1:
            require(first == req == peak_req and quantile == peak and min_gap == 0,
                    "single request")
        else:
            require(first < req and min_gap <= (req - first) // (count - 1), "request gap")
        midpoint = begin + (cut - begin) // 2
        if not pending:
            require((got < midpoint and half1 > 0 and half2 == 0) or
                    (got >= midpoint and half2 > 0), "window half")
        if reader:
            require((cpu, fifo) == (1 + j % 2, 30) and
                    last_prime < prime < begin and retry == retry_got == retry_drop == 0,
                    "reader placement or prime")
            last_prime = prime
            steps = 16384 if j == long_id else 2048
            units = acquired + 1  # initial read included in work only
            require(arm == "R" or boosts == 0, "anonymous reader boost")
        else:
            require(cpu == 3 + j and fifo == (60 - 10 * j if mixed else 50)
                    and prime == 0 and drain <= retry <= retry_got <= retry_drop,
                    "writer placement or reacquisition")
            recovery.append((retry, retry_drop))
            if paced and count > 1:
                require(min_gap >= 200_000, "pace shorter than 200 us")
            steps = 512
            units = count  # a late writer still executes its critical section
        require(boosts <= units and (arm != "N" or boosts == 0), "boost count")
        require(value == checksum(units, j, steps), f"work checksum {case}/{name}")
        roles[name] = dict(pid=pid, cpu=cpu, fifo=fifo, steps=steps, service=acquired,
                           first_half=half1, second_half=half2, pending=pending,
                           first_request_ns=first - begin, tail_lower_bound_ns=lower,
                           max_visible_ns=observed, max_full_ns=peak, issued_p99_ns=quantile,
                           pending_to_grant_ns=got - cut if pending else None,
                           last_release_minus_cut_ns=drop - cut,
                           post_drain_reacquire_ns=retry_got - retry if not reader else None,
                           post_drain_grant_minus_cut_ns=retry_got - cut if not reader else None,
                           boosted_samples=boosts, min_gap_ns=min_gap)
    require(recovery[2][1] <= recovery[1][0] and recovery[1][1] <= recovery[0][0],
            "post-pressure retry order")
    serial.last = recovery[0][1]
    return dict(case=case, readers=nr, mixed=mixed, paced=paced, long_id=long_id,
                length_ns=cut - begin, drain_ns=drain - cut, roles=roles)


def boot(path, expected):
    meta = identity(path)
    s = Serial(path, meta["params"])
    args = s.fields("BEGIN", 6)
    mode, writer, reader, runtime, period = map(int, args[:5])
    arm = ARMS[(writer, reader)]
    require(mode in (1, 2, 3) and
            re.findall(r"(?:^| )ka_pressure=(\S+)", meta["params"]) == [str(mode)],
            "mode or argument")
    require(re.fullmatch("[0-9a-f]{16}", args[-1]) and int(args[-1], 16) > 0,
            "subject address")
    require(period > 0 and (runtime == -1 or 0 < runtime <= period), "RT budget")
    if expected:
        require(meta["kernel"] == expected[arm], "unexpected kernel")
    run = dict(path=str(path), arm=arm, mode=mode, clock=s.clock,
               unstable=s.unstable, rt_throttle_messages=s.throttling,
               rt_runtime_us=runtime, rt_period_us=period, subject=args[-1],
               serial_sha256=s.digest, solo={}, fixed={}, windows={})
    for key in ("kernel", "boot", "initrd", "qemu", "bios", "start", "end", "tids"):
        run[key] = meta[key]
    if mode & 1:
        run["solo"] = solo(s)
        run["fixed"][0] = handoff(s, 0, arm)
        for i in range(4):
            run["windows"][i] = window(s, i, arm)
    if mode & 2:
        for i in range(1, 5):
            run["fixed"][i] = handoff(s, i, arm)
        for i in range(4, 12):
            run["windows"][i] = window(s, i, arm)
    s.fields("END", 0)
    require(s.index == len(s.rows), "unexpected records")
    return run


def window_summary(rows, case):
    low = [w["roles"]["W2"] for w in rows]
    high = [w["roles"]["W0"] for w in rows]
    readers = [v for w in rows for name, v in w["roles"].items() if name.startswith("R")]
    misses = sum(v["service"] == 0 for v in low)
    target = {1: 6, 4: 12}.get(case)
    return dict(boots=len(rows), W2_zero=misses, W2_services_min=min(v["service"] for v in low),
                W2_services_median=median(v["service"] for v in low),
                W2_services_total=sum(v["service"] for v in low),
                W2_pending=sum(v["pending"] for v in low),
                W2_peak_visible_ns=max(v["max_visible_ns"] for v in low),
                W2_peak_full_ns=max(v["max_full_ns"] for v in low),
                W2_peak_pending_lower_ns=max(v["tail_lower_bound_ns"] for v in low),
                W2_above_60ms=sum(v["max_full_ns"] > 60_000_000 for v in low),
                W2_max_recovery_ns=max((v["pending_to_grant_ns"] for v in low
                                        if v["pending"]), default=None),
                W2_max_retry_ns=max(v["post_drain_reacquire_ns"] for v in low),
                W2_zero_target_met=(misses == 0 if target == len(rows) else None),
                W0_p99_median_ns=median(v["issued_p99_ns"] for v in high),
                W0_services_median=median(v["service"] for v in high),
                reader_services_median=median(v["service"] for v in readers),
                reader_zero=sum(v["service"] == 0 for v in readers),
                reader_pending=sum(v["pending"] for v in readers),
                reader_windows=len(readers), drain_max_ns=max(w["drain_ns"] for w in rows))


def arm_summary(runs):
    fixed, windows, rates = {}, {}, {}
    for i, (medium, _, _) in enumerate(FIXED):
        rows = [r["fixed"][i] for r in runs if i in r["fixed"]]
        if not rows:
            continue
        f = dict(boots=len(rows), requests=sum(t["requests"] for t in rows),
                 held=sum(t["both_held_at_request"] for t in rows),
                 intersect=sum(t["work_intersection"] for t in rows))
        for key in ("p50_ns", "p99_ns", "last_read_pre_unlock_to_grant_p99_ns",
                    "gate_to_last_measured_endpoint_p99_ns"):
            f[key] = median(t[key] for t in rows)
        for key in ("background_start_p99_ns", "background_finish_p99_ns",
                    "background_elapsed_p99_ns"):
            f[key] = [median(t[key][j] for t in rows) for j in range(medium)]
        fixed[i] = f
    for i in range(len(LOADS)):
        rows = [r["windows"][i] for r in runs if i in r["windows"]]
        if rows:
            windows[i] = window_summary(rows, i)
    for key in ("read_ops_s", "write_ops_s"):
        vals = [r["solo"][key] for r in runs if r["solo"]]
        if vals:
            rates[key] = median(vals)
    return dict(boots=len(runs), solo=rates, fixed=fixed, windows=windows)


def change(blocks, a, b, metric):
    return median(100 * (metric(block[a]) / metric(block[b]) - 1) for block in blocks)


def paired(runs, strict):
    originals = [r for r in runs if r["mode"] & 1]
    groups = [originals[j:j + 3] for j in range(0, len(originals), 3)]
    order = ["".join(r["arm"] for r in group) for group in groups]
    complete = sorted(order) == sorted("".join(p) for p in permutations("NWR"))
    if strict:
        require(complete, f"expected six balanced original blocks, got {order}")
        require(sum(r["arm"] == "R" and bool(r["mode"] & 2) for r in runs) == 12,
                "expected 12 R extended boots")
    result = {"orders": order, "balanced": complete}
    if not complete:
        return result
    groups = [{r["arm"]: r for r in group} for group in groups]
    for base in ("W", "N"):
        values = {}
        for key in ("read_ops_s", "write_ops_s"):
            values[key + "_change_pct"] = change(groups, "R", base, lambda r: r["solo"][key])
        for case, (medium, _, _) in enumerate(FIXED):
            if any(case not in x[arm]["fixed"] for x in groups for arm in ("R", base)):
                continue
            cur = {}
            for key in ("p99_ns", "gate_to_last_measured_endpoint_p99_ns"):
                cur[key + "_change_pct"] = change(
                    groups, "R", base, lambda r: r["fixed"][case][key])
            cur["background_finish_p99_change_pct"] = [
                change(groups, "R", base, lambda r: r["fixed"][case]["background_finish_p99_ns"][j])
                for j in range(medium)]
            if case == 0:
                cur["reduction_at_least_30pct"] = cur["p99_ns_change_pct"] <= -30
            values["case_" + str(case)] = cur
        result["R_vs_" + base] = values
    return result


def analyze(paths, expected, strict):
    runs = []
    for path in paths:
        try:
            runs.append(boot(path, expected))
        except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
    runs.sort(key=lambda r: r["start"])
    require(len({r["serial_sha256"] for r in runs}) == len(runs), "duplicate serial")
    require(all(a["end"] <= b["start"] for a, b in zip(runs, runs[1:])),
            "overlapping or duplicated boots")
    for key in ("qemu", "bios", "initrd", "boot", "rt_runtime_us", "rt_period_us"):
        require(len({r[key] for r in runs}) == 1, f"inconsistent {key}")
    summaries, images = {}, {}
    for arm in ("N", "W", "R"):
        rows = [r for r in runs if r["arm"] == arm]
        if rows:
            require(len({r["kernel"] for r in rows}) == 1, "changed image for arm " + arm)
            images[arm] = rows[0]["kernel"]
            summaries[arm] = arm_summary(rows)
    require(len(set(images.values())) == len(images), "one image claimed as multiple arms")
    return dict(images=images, externally_bound=bool(expected), paired=paired(runs, strict),
                summaries=summaries, runs=runs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("guest_dirs", type=Path, nargs="+")
    p.add_argument("--kernel", action="append", default=[], metavar="ARM=SHA256",
                   help="repeat for each supplied N, W or R image")
    p.add_argument("--matrix", action="store_true",
                   help="require all six balanced original blocks and 12 extended R boots")
    args = p.parse_args()
    expected = {}
    for spec in args.kernel:
        key, _, value = spec.partition("=")
        if key not in ARMS.values() or key in expected or not DIGEST.fullmatch(value):
            p.error(f"expected one ARM=SHA256 per image, got {spec}")
        expected[key] = value
    try:
        report = analyze(args.guest_dirs, expected, args.matrix)
    except (ValueError, KeyError, ZeroDivisionError, TypeError, OSError) as exc:
        p.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
