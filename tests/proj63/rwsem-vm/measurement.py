#!/usr/bin/env python3
"""Alternate cold boots of the native API with the rwsem PI configuration off/on."""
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

CASES = ("writer_reader", "writer_writer", "cancel", "readers", "downgrade", "nonowner")
ARGS = "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr proj63.rwsem=1"
RECORD = re.compile(r"\bP63RW case=(\w+) event=(\w+) role=(\w+) tid=(\d+) cpu=(\d+) base=(\d+) eff=(\d+) readers=(-?\d+) writers=(-?\d+) value=(-?\d+)(?=\s|$)")


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def sequence(pairs):
    for pair in range(1, pairs + 1):
        for group in (("off", "on") if pair % 2 else ("on", "off")):
            yield pair, group


def environment(out, manifest):
    imgs = manifest["images"]
    if imgs["off"]["source_id"] != imgs["on"]["source_id"] or imgs["off"]["initrd_sha256"] != imgs["on"]["initrd_sha256"]:
        raise ValueError("source identity or initrd mismatch")
    if imgs["off"]["kernel_sha256"] == imgs["on"]["kernel_sha256"]:
        raise ValueError("expected two different kernels")
    configs = {}
    for group in ("off", "on"):
        path = out / f"{group}.config"
        if sha(path) != imgs[group]["config_sha256"]:
            raise ValueError(f"wrong {group} config SHA-256")
        lines = set(path.read_text().splitlines())
        required = ("PREEMPT", "SMP", "PROVE_LOCKING", "DEBUG_RT_MUTEXES", "DEBUG_RWSEMS",
                    "DETECT_HUNG_TASK_BLOCKER", "PROJ63_RWSEM_VM_TEST")
        if not all(f"CONFIG_{cfg}=y" in lines for cfg in required) or "CONFIG_PREEMPT_RT=y" in lines:
            raise ValueError("wrong kernel or diagnostics")
        configs[group] = lines
    if (configs["off"] - configs["on"] != {"# CONFIG_PROJ63_RWSEM_PI is not set"} or
        configs["on"] - configs["off"] != {"CONFIG_PROJ63_RWSEM_PI=y"}):
        raise ValueError("additional configuration changes")


def check_case(case, group, events):
    fail = []
    by_key = {(e["role"], e["event"]): e for e in events}
    pi = group == "on"
    tids = {}
    base_prio = {"L": 79, "H": 19, "M": 39, "R1": 79, "R2": 59, "W": 39 if case == "downgrade" else 19}
    if len(events) != len(by_key):
        fail.append("duplicate event")
    for e in events:
        role = e["role"]
        if (e["cpu"] != 1 or e["base"] != base_prio.get(role) or e["tid"] <= 0 or
            tids.setdefault(role, e["tid"]) != e["tid"] or
            (e["writers"] and e["readers"]) or e["writers"] not in (0, 1) or e["readers"] < 0):
            fail.append(f"identity/priority/exclusion at {role}/{e['event']}")
    if len(set(tids.values())) != len(tids):
        fail.append("workers share a TID")

    def ev(role, name, **expected):
        record = by_key[role, name]
        for field, value in expected.items():
            if record[field] != value:
                fail.append(f"{role}/{name} {field}={record[field]} expected {value}")
        return record["seq"]

    def ordered(*indices):
        if any(a >= b for a, b in zip(indices, indices[1:])):
            fail.append("unexpected event order")

    def owner(name, urgency):
        return ev("L", name, readers=0, writers=1, value=1, eff=urgency if pi else 79)

    def queued(role, state):
        attempted = ev(role, "attempt")
        sleeping = ev(role, "blocked", value=state)
        ordered(attempted, sleeping)
        return sleeping

    def get(role, write, readers=1):
        return ev(role, "entered", readers=0 if write else readers, writers=int(write))

    try:
        if case in ("writer_reader", "writer_writer"):
            write = case == "writer_writer"
            ordered(get("L", True), ev("L", "try_mask", value=0), queued("H", 2),
                    owner("with_high", 19), ev("L", "leaving"), get("H", write), ev("H", "leaving"))
            ev("L", "released", eff=79)
            ev("H", "released", eff=19)
        elif case == "cancel":
            ordered(get("L", True), queued("M", 258), owner("with_mid", 39), queued("H", 1),
                    owner("with_high", 19), ev("H", "interrupted", value=-4),
                    owner("after_high_cancel", 39), ev("M", "interrupted", value=-4),
                    owner("after_mid_cancel", 79), ev("L", "released", eff=79))
            if any((role, "entered") in by_key for role in ("H", "M")):
                fail.append("cancelled waiter acquired")
        elif case == "readers":
            ordered(get("R1", False), get("R2", False, 2), queued("W", 2),
                    ev("R1", "with_writer", readers=2, writers=0, eff=79),
                    ev("R2", "with_writer", readers=2, writers=0, eff=59),
                    ev("R2", "leaving"), ev("R1", "last_reader", readers=1, writers=0, eff=79),
                    ev("R1", "leaving"), get("W", True), ev("W", "released", eff=19))
        elif case == "downgrade":
            ordered(get("L", True), queued("H", 2), owner("with_high", 19), get("H", False, 2))
            ordered(ev("L", "downgraded", eff=79, writers=0), queued("W", 2),
                    ev("L", "shared", readers=2, writers=0, eff=79),
                    ev("H", "shared", readers=2, writers=0, eff=19),
                    ev("H", "leaving"), ev("L", "leaving"), get("W", True))
        elif case == "nonowner":
            ordered(get("R1", False), queued("W", 2), ev("R2", "attempt"), get("W", True),
                    ev("W", "released", eff=19))
            ev("R2", "nonowner_put")
    except KeyError as exc:
        fail.append(f"missing field/event {exc}")
    return fail


def analyze(out):
    manifest = json.loads((out / "run.json").read_text())
    environment(out, manifest)
    if manifest["pairs"] < 1 or manifest["append"] != ARGS:
        raise ValueError("incorrect run settings")
    rows, samples = [], []
    for idx, (pair, group) in enumerate(sequence(manifest["pairs"]), start=1):
        stem = f"{pair:02d}-{group}"
        raw = out / f"{stem}.serial.txt"
        text = raw.read_text(errors="replace") if raw.is_file() else ""
        meta_path = out / f"{stem}.json"
        meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
        errors = []
        if (not raw.is_file() or sha(raw) != meta.get("serial_sha256") or
            (meta.get("index"), meta.get("pair"), meta.get("group"), meta.get("status"), meta.get("returncode"))
            != (idx, pair, group, "exited", 0)):
            errors.append("wrong identity, checksum or QEMU status")
        cmd = meta.get("command", [])
        img = manifest["images"][group]
        if any(flag not in cmd or cmd[cmd.index(flag)+1:cmd.index(flag)+2] != [value] for flag, value in
               (("-kernel", img["kernel"]), ("-initrd", img["initrd"]), ("-append", ARGS), ("-accel", "tcg"))):
            errors.append("incorrect QEMU command")
        if FAULT.search(text) or re.search(r"soft lockup|rcu: .*detected stalls", text, re.I):
            errors.append("kernel warning, panic or stall")
        if re.findall(r"\bP63RW_BEGIN pi=(\d+)", text) != [str(int(group == "on"))]:
            errors.append("missing/wrong guest PI state")
        if not re.search(r"P63_GUEST release=6\.18\.0 online=0-1 sched_ext=absent", text) or text.count("reboot: Power down") != 1:
            errors.append("guest version/CPU set/shutdown missing")
        ends = re.findall(r"\bP63RW_END case=(\w+) violations=(\d+)", text)
        if [case for case, _ in ends] != list(CASES):
            errors.append("missing or reordered case verdicts")
        events = []
        for seq, m in enumerate(RECORD.finditer(text), 1):
            case, name, role, *numbers = m.groups()
            events.append(dict(pair=pair, group=group, case=case, event=name, role=role, seq=seq,
                               **dict(zip(("tid","cpu","base","eff","readers","writers","value"), map(int,numbers)))))
        if text.count("P63RW case=") != len(events) or any(e["case"] not in CASES for e in events):
            errors.append("unknown or malformed event")
        samples.extend(events)
        for case in CASES:
            issues = errors + check_case(case, group, [e for e in events if e["case"] == case])
            if dict(ends).get(case) != "0":
                issues.append("in-guest exclusion/diagnostic checks failed")
            rows.append(dict(pair=pair, group=group, case=case, valid=int(not issues), errors=" | ".join(issues)))
    write_csv(out / "summary.csv", rows)
    if samples:
        write_csv(out / "events.csv", samples)
    passed = sum(row["valid"] for row in rows)
    boots = { (r["pair"],r["group"]) for r in rows if not r["valid"] }
    print(f"{2*manifest['pairs']-len(boots)}/{2*manifest['pairs']} boots; {passed}/{len(rows)} scenarios", flush=True)
    for row in [r for r in rows if not r["valid"]][:8]:
        print(row)
    return int(passed < len(rows))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=20)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    out = args.out.resolve()
    if args.replay:
        return analyze(out)
    if args.lab is None or args.pairs < 1:
        p.error("supply a lab and a positive pair count")
    lab = args.lab.resolve()
    common, env, qemu = qemu_command(lab, "tcg")
    out.mkdir(parents=True, exist_ok=False)
    images = {g: image(lab,g,out) for g in ("off","on")}
    manifest = dict(pairs=args.pairs, images=images, qemu=qemu, append=ARGS, started_utc=utcnow(), watchdog_seconds=40)
    environment(out, manifest)
    write_json(out/"run.json", manifest)
    for idx,(pair,g) in enumerate(sequence(args.pairs), start=1):
        stem = f"{pair:02d}-{g}"
        raw = out / f"{stem}.serial.txt"
        cmd = [*common, "-kernel", images[g]["kernel"], "-initrd", images[g]["initrd"], "-append", ARGS]
        meta = dict(index=idx, pair=pair, group=g, command=cmd, status="running", start_utc=utcnow())
        write_json(out / f"{stem}.json", meta)
        print(f"boot {stem}", flush=True)
        start = time.monotonic()
        with raw.open("wb") as serial:
            try:
                result = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=serial, stderr=subprocess.STDOUT, timeout=40)
                meta.update(status="exited", returncode=result.returncode)
            except subprocess.TimeoutExpired:
                meta.update(status="watchdog", returncode=None)
            except OSError as exc:
                meta.update(status="launch_failed", returncode=None, error=str(exc))
        meta.update(elapsed_s=round(time.monotonic()-start,3), serial_sha256=sha(raw))
        write_json(out / f"{stem}.json", meta)
    return analyze(out)


if __name__ == "__main__":
    sys.exit(main())
