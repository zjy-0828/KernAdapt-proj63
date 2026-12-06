#!/usr/bin/env python3
"""Cold-boot and replay opt-in thread rwlock and native rwlock checks."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mutex-vm"))
from analyze import FAULT, write_csv, write_json
from run import image, qemu_command, sha

ARGS = "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr proj63.rwlock=1"
SMP = "4,sockets=1,cores=4,threads=1"
CASES = ("writer_reader", "writer_writer", "readers_writer")
NATIVE = ("read", "write", "read_irqsave", "write_irqsave", "read_bh", "write_bh")
EVENT = re.compile(r"\bP63TL case=(\w+) role=(\w+) phase=(\w+) tid=(\d+) cpu=(\d+) base=(\d+) eff=(\d+) readers=(\d+) writers=(\d+) state=(\d+) evidence=(-?\d+)\s*$")
CONTRACT = re.compile(r"\bP63TL_NATIVE op=(\w+) held=(\d+) irq=(\d+) bh=(\d+) after=(-?\d+) restored=(\d+)\s*$")
FIELDS = ("tid", "cpu", "base", "eff", "readers", "writers", "state", "evidence")


def order(pairs):
    for pair in range(1, pairs + 1):
        for group in (("off", "on") if pair % 2 else ("on", "off")):
            yield pair, group


def verify_environment(out, manifest):
    configs = {}
    images = manifest["images"]
    if manifest["pairs"] < 1 or manifest["append"] != ARGS or manifest["smp"] != SMP:
        raise ValueError("invalid boot protocol")
    for g, img in images.items():
        path = out / (g + ".config")
        if sha(path) != img["config_sha256"]:
            raise ValueError("config checksum mismatch")
        lines = set(path.read_text().splitlines())
        must = ("PREEMPT", "PROJ63_RWSEM_PI", "PROJ63_RWLOCK_VM_TEST", "PROVE_LOCKING",
                "DEBUG_ATOMIC_SLEEP", "DEBUG_SPINLOCK", "DEBUG_RT_MUTEXES", "DETECT_HUNG_TASK_BLOCKER")
        if ("CONFIG_NR_CPUS=4" not in lines or "CONFIG_PREEMPT_RT=y" in lines or
            not all("CONFIG_" + s + "=y" in lines for s in must)):
            raise ValueError("wrong kernel configuration")
        configs[g] = lines
    if (configs["off"] - configs["on"] != {"# CONFIG_PROJ63_RWLOCK_PI is not set"} or
        configs["on"] - configs["off"] != {"CONFIG_PROJ63_RWLOCK_PI=y"}):
        raise ValueError("uncontrolled off/on configuration")
    a, b = images["off"], images["on"]
    if (a["initrd_sha256"] != b["initrd_sha256"] or a["source_id"] != b["source_id"] or
        a["kernel_sha256"] == b["kernel_sha256"]):
        raise ValueError("unexpected image identity")


def check_case(case, group, entries):
    pi = group == "on"
    writer = case != "readers_writer"
    if writer:
        phases = [("L", "acquired"), ("H", "waiting"), ("L", "with_waiter"),
                  ("L", "released"), ("H", "acquired"), ("H", "released")]
    else:
        phases = [("R1", "acquired"), ("R2", "acquired"), ("W", "waiting"), ("R1", "shared"),
                  ("R2", "shared"), ("R2", "released"), ("R1", "last"), ("R1", "released"),
                  ("W", "acquired"), ("W", "released")]
    if [(e["role"], e["phase"]) for e in entries] != phases:
        return ["missing, duplicate or disordered transitions"]
    failures, tids = [], {}
    base_cpu = {"L": (79, 1), "H": (19, 2), "R1": (79, 1), "R2": (59, 2), "W": (19, 3)}
    for e in entries:
        role, phase = e["role"], e["phase"]
        base, cpu = base_cpu[role]
        eff = 19 if phase == "with_waiter" and pi else base
        problems = []
        if (e["tid"] <= 0 or e["tid"] != tids.setdefault(role, e["tid"]) or
            (e["base"], e["cpu"], e["eff"]) != (base, cpu, eff)):
            problems.append("worker identity, CPU or effective priority")
        occupancy = (e["readers"], e["writers"])
        if occupancy not in ((0, 0), (1, 0), (2, 0), (0, 1)):
            problems.append("exclusive/shared occupancy")
        if phase == "waiting":
            native = {"writer_reader": 767, "writer_writer": 511, "readers_writer": 1280}
            if ((e["state"], e["evidence"]) != ((2, 1) if pi else (0, native[case])) or
                occupancy != ((0, 1) if writer else (2, 0))):
                problems.append("matching inactive rwsem waiter or native qrwlock slow path")
        elif phase == "acquired":
            r = 2 if role == "R2" else 1
            writes = role in ("W", "L") or (case == "writer_writer" and role == "H")
            if occupancy != ((0, 1) if writes else (r, 0)) or e["evidence"] != int(not pi):
                problems.append("in-lock occupancy or preempt depth")
        elif phase in ("with_waiter", "shared", "last"):
            expected = (0, 1) if writer else (2 if phase == "shared" else 1, 0)
            if occupancy != expected or e["evidence"] != 1:
                problems.append("holder identity or occupancy")
        elif e["evidence"] != 0:
            problems.append("post-unlock preemption depth")
        if problems:
            failures.append(f"{role}/{phase}: " + ", ".join(problems))
    if len(tids) != len(set(tids.values())):
        failures.append("distinct actors share a TID")
    return failures


def replay(out):
    m = json.loads((out / "run.json").read_text())
    verify_environment(out, m)
    rows, events, natives, pulse_rows = [], [], [], []
    for idx, (pair, g) in enumerate(order(m["pairs"]), 1):
        stem = f"{pair:02d}-{g}"
        raw = out / (stem + ".serial.txt")
        meta = json.loads((out / (stem + ".json")).read_text())
        serial = raw.read_text(errors="replace")
        errors = []
        if ((meta["index"], meta["pair"], meta["group"], meta["status"], meta["returncode"]) !=
            (idx, pair, g, "exited", 0) or sha(raw) != meta["serial_sha256"]):
            errors.append("boot identity, exit or serial checksum")
        cmd = meta["command"]
        for flag, value in (("-kernel", m["images"][g]["kernel"]), ("-initrd", m["images"][g]["initrd"]),
                            ("-append", ARGS), ("-smp", SMP), ("-accel", "tcg")):
            if cmd.count(flag) != 1 or cmd[cmd.index(flag)+1:cmd.index(flag)+2] != [value]:
                errors.append(flag)
        if (FAULT.search(serial) or re.search(r"soft lockup|rcu: .*detected stalls|sleeping function called", serial, re.I) or
            serial.count("P63_GUEST release=6.18.0 online=0-3 rt_runtime_us=-1 rt_period_us=1000000") != 1 or
            re.findall(r"\bP63TL_BEGIN pi=(\d+) control=(\d+)", serial) != [(str(int(g == "on")), "0")] or
            serial.count("P63_POWEROFF") != 1 or serial.count("reboot: Power down") != 1):
            errors.append("guest protocol, diagnostic or shutdown")
        verdicts = re.findall(r"\bP63TL_END case=(\w+) violations=(\d+)", serial)
        if [name for name, _ in verdicts] != list(CASES):
            errors.append("guest case list")
        boot, contracts = [], []
        for line in serial.splitlines():
            event, contract = EVENT.search(line), CONTRACT.search(line)
            if event:
                case, role, phase = event.groups()[:3]
                boot.append(dict(pair=pair, group=g, seq=len(boot)+1, case=case, role=role, phase=phase,
                                 **dict(zip(FIELDS, map(int, event.groups()[3:])))))
            if contract:
                name, *values = contract.groups()
                contracts.append(dict(pair=pair, group=g, op=name,
                                      **dict(zip(("held", "irq", "bh", "after", "restored"), map(int, values)))))
        if (serial.count("P63TL case=") != len(boot) or any(e["case"] not in CASES for e in boot) or
            serial.count("P63TL_NATIVE op=") != len(contracts) or [v["op"] for v in contracts] != list(NATIVE)):
            errors.append("malformed, missing or duplicate record")
        pulses = re.findall(r"\bP63TL_PULSE case=(\w+) active=(\d+) owner_on_cpu=(\d+) done=(\d+) cpu=(\d+) base=(\d+)\s*$",
                            serial, re.M)
        if [pulse[0] for pulse in pulses] != list(CASES[:2]) or serial.count("P63TL_PULSE case=") != len(pulses):
            errors.append("missing, malformed or duplicate preemptor record")
        for name, active, owner_on_cpu, done, cpu, base in pulses:
            pulse_rows.append(dict(pair=pair, group=g, case=name, active=active, owner_on_cpu=owner_on_cpu,
                                   done=done, cpu=cpu, base=base))
        events.extend(boot)
        natives.extend(contracts)
        for case in CASES:
            issues = errors + check_case(case, g, [e for e in boot if e["case"] == case])
            if case in CASES[:2] and (case, str(int(g == "on")), str(int(g == "off")), "1", "1", "9") not in pulses:
                issues.append("FIFO90 CPU1 control or owner preemption")
            if dict(verdicts).get(case) != "0":
                issues.append("guest occupancy or bounded gate")
            rows.append(dict(pair=pair, group=g, case=case, valid=int(not issues), errors=" | ".join(issues)))
        by_op = {c["op"]: c for c in contracts}
        for name in NATIVE:
            issues = errors.copy()
            c = by_op.get(name, {})
            bh, irq = name.endswith("_bh"), name.endswith("_irqsave")
            if (c.get("held"), c.get("irq"), c.get("bh"), c.get("after"), c.get("restored")) != (
                    513 if bh else 1, int(irq), int(bh), 0, 1):
                issues.append("IRQ/BH/preemption contract")
            rows.append(dict(pair=pair, group=g, case="native_" + name, valid=int(not issues), errors=" | ".join(issues)))
    write_csv(out / "summary.csv", rows)
    if events:
        write_csv(out / "events.csv", events)
    if pulse_rows:
        write_csv(out / "pulse.csv", pulse_rows)
    if natives:
        write_csv(out / "native.csv", natives)
    failed = [r for r in rows if not r["valid"]]
    bad_boots = {(r["pair"], r["group"]) for r in failed}
    n = m["pairs"] * 2
    print(f"{n-len(bad_boots)}/{n} boots; {len(rows)-len(failed)}/{len(rows)} checks")
    for row in failed[:8]:
        print(row)
    return int(bool(failed))


def now():
    return datetime.now(timezone.utc).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=10)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    out = args.out.resolve()
    if args.replay:
        return replay(out)
    if args.lab is None or args.pairs < 1:
        p.error("supply --lab and positive --pairs")
    lab = args.lab.resolve()
    cmd, env, version = qemu_command(lab, "tcg")
    cmd[cmd.index("-smp")+1] = SMP
    out.mkdir(parents=True, exist_ok=False)
    images = {g: image(lab, g, out) for g in ("off", "on")}
    m = dict(pairs=args.pairs, images=images, append=ARGS, smp=SMP, qemu=version,
             watchdog_seconds=45, started_utc=now())
    verify_environment(out, m)
    write_json(out / "run.json", m)
    for idx, (pair, g) in enumerate(order(args.pairs), 1):
        stem = f"{pair:02d}-{g}"
        raw = out / (stem + ".serial.txt")
        command = [*cmd, "-kernel", images[g]["kernel"], "-initrd", images[g]["initrd"], "-append", ARGS]
        meta = dict(index=idx, pair=pair, group=g, command=command, started_utc=now(), status="running")
        write_json(out / (stem + ".json"), meta)
        print(f"boot {stem}", flush=True)
        start = time.monotonic()
        with raw.open("wb") as stream:
            try:
                proc = subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, timeout=m["watchdog_seconds"])
                meta.update(status="exited", returncode=proc.returncode)
            except subprocess.TimeoutExpired:
                meta.update(status="watchdog", returncode=None)
            except OSError as exc:
                meta.update(status="launch_failed", returncode=None, error=str(exc))
        meta.update(elapsed_s=round(time.monotonic()-start, 3), serial_sha256=sha(raw))
        write_json(out / (stem + ".json"), meta)
    return replay(out)


if __name__ == "__main__":
    sys.exit(main())
