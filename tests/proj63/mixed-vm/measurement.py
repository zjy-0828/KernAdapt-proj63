#!/usr/bin/env python3
"""Boot and replay ordinary mutex/rwsem mixed PI chains across a mask of builds."""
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

ARMS = ("00", "11", "01", "10")
CASES = ("mutex_rwsem", "rwsem_mutex", "cancel")
BASE = {"L2": 89, "L1": 59, "H": 19}
BITS = ("PROJ63_MUTEX_PI", "PROJ63_RWSEM_PI")
ARGS = "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr proj63.mixed=1"
SMP = "2,sockets=1,cores=2,threads=1"
PHASES = ("base", "middle", "chain", "transfer", "outer_only", "released", "idle")
TIMED_OUT = re.compile(r"soft lockup|rcu: .*detected stalls|sleeping function called", re.I)
MARK = re.compile(r"\b(P63M(?:_BEGIN|_ACT|_END)?)\s+(.*?)\s*$")
HEX_KEYS = {"d1", "d2", "bl1", "blh"}


def boot_order(pairs, arms):
    # Rotate the first arm across rounds. The two-arm protocol reverses every round.
    for pair in range(1, pairs + 1):
        i = (pair - 1) % len(arms)
        for group in arms[i:] + arms[:i]:
            yield pair, group


def environment(out, m):
    arms = m["arms"]
    if (not arms or len(arms) != len(set(arms)) or set(arms) - set(ARMS) or
        m["pairs"] < 1 or m["append"] != ARGS or m["smp"] != SMP or set(m["images"]) != set(arms)):
        raise ValueError("wrong run protocol")
    reference, source, initrd = None, set(), set()
    kernels = set()
    for arm in arms:
        img = m["images"][arm]
        path = out / (arm + ".config")
        if sha(path) != img["config_sha256"]:
            raise ValueError(f"{arm} configuration checksum")
        normalized = set(path.read_text().splitlines())
        for bit, char in zip(BITS, arm):
            on, off = f"CONFIG_{bit}=y", f"# CONFIG_{bit} is not set"
            wanted, other = (on, off) if char == "1" else (off, on)
            if wanted not in normalized or other in normalized:
                raise ValueError(f"{arm} disagrees with {bit}")
            normalized.remove(wanted)
        must = ("SMP", "PREEMPT", "RT_MUTEXES", "PROVE_LOCKING", "DEBUG_RT_MUTEXES",
                "DETECT_HUNG_TASK_BLOCKER", "DEBUG_RWSEMS", "DEBUG_MUTEXES", "PROJ63_MIXED_VM_TEST")
        if ("CONFIG_NR_CPUS=2" not in normalized or any(f"CONFIG_{cfg}=y" in normalized for cfg in
            ("PREEMPT_RT", "SCHED_PROXY_EXEC", "PROJ63_MUTEX_VM_TEST", "PROJ63_RWSEM_VM_TEST")) or
            not all(f"CONFIG_{x}=y" in normalized for x in must)):
            raise ValueError(f"{arm} missing fixed configuration")
        if reference is not None and reference != normalized:
            raise ValueError(f"{arm} unexpected configuration difference")
        reference = normalized
        for key in ("config_sha256", "kernel_sha256", "initrd_sha256", "source_id"):
            if not re.fullmatch("[0-9a-f]{64}", img[key]):
                raise ValueError(f"{arm} invalid {key}")
        kernels.add(img["kernel_sha256"])
        source.add(img["source_id"])
        initrd.add(img["initrd_sha256"])
    if len(source) != 1 or len(initrd) != 1 or len(kernels) != len(arms):
        raise ValueError("unexpected kernel, initramfs or source identity")


def decode(serial):
    records, errors = [], []
    for lineno, line in enumerate(serial.splitlines(), 1):
        if "P63M" not in line:
            continue
        match = MARK.search(line)
        if not match:
            errors.append(f"malformed record on line {lineno}")
            continue
        kind, pairs = match.groups()
        row = {"kind": kind, "line": lineno}
        try:
            for field in pairs.split():
                key, value = field.split("=", 1)
                if key in row or not key or not value:
                    raise ValueError
                if key in ("case", "phase", "role", "event"):
                    row[key] = value
                else:
                    row[key] = int(value, 16 if key in HEX_KEYS else 10)
        except ValueError:
            errors.append(f"invalid or duplicate field on line {lineno}")
            continue
        records.append(row)
    return records, errors


def expected_snapshot(case, phase, arm, start):
    rev = case == "rwsem_mutex"
    outer, inner = (int(arm[1]), int(arm[0])) if rev else map(int, arm)
    t1, t2, th = start["t1"], start["t2"], start["th"]
    l1_wait = phase in ("middle", "chain", "cancelled")
    h_wait = phase == "chain" or (phase in ("transfer", "outer_only") and case != "cancel")
    e1 = 19 if outer and h_wait else 59
    e2 = e1 if inner and l1_wait else 89
    o1 = t1 if phase not in ("released", "idle") else 0
    if phase == "released" and case == "mutex_rwsem":
        o1 = th
    o2 = t2 if phase in ("base", "middle", "chain", "cancelled") else t1 if phase == "transfer" else 0
    return dict(cpu=0, b2=89, e2=e2, b1=59, e1=e1, bh=19, eh=19,
                bl1=(start["d2"] | (0 if rev else 3)) if l1_wait else 0,
                blh=(start["d1"] | (2 if rev else 0)) if h_wait else 0,
                o2=o2, o1=o1, hread=int(rev and phase == "released"))


def check_actions(case, actions, start, arm, snaps):
    cancel, rev = case == "cancel", case == "rwsem_mutex"
    outer, inner = (int(arm[1]), int(arm[0])) if rev else map(int, arm)
    h_events = ["wait_d1", "cancel_eintr", "done"] if cancel else [
        "wait_d1", "enter_d1", "leave_d1", "drop_d1", "done"]
    events = {
        "L2": ["enter_d2", "leave_d2", "drop_d2", "done"],
        "L1": ["enter_d1", "wait_d2", "enter_d2", "leave_d2", "drop_d2", "leave_d1", "drop_d1", "done"],
        "H": h_events,
    }
    if [a.get("seq") for a in actions] != list(range(1, len(actions)+1)):
        return ["invalid actor event sequence"]
    if any(a.get("role") not in BASE for a in actions):
        return ["unknown actor"]
    for role, names in events.items():
        if [a.get("event") for a in actions if a["role"] == role] != names:
            return [f"{role}: missing, repeated or out-of-order public API event"]
    by_key = {(a["role"], a["event"]): a for a in actions}
    errors = []
    after = 19 if not cancel and outer else 59
    for a in actions:
        role, event = a["role"], a["event"]
        want = BASE[role]
        if role == "L2" and event == "leave_d2" and inner:
            want = after
        if role == "L1" and event in ("enter_d2", "leave_d2", "drop_d2", "leave_d1"):
            want = after
        tid = start[{"L1": "t1", "L2": "t2", "H": "th"}[role]]
        rc = -4 if event == "cancel_eintr" else 0
        if (a.get("tid"), a.get("cpu"), a.get("base"), a.get("eff"), a.get("rc")) != (
                tid, 1, BASE[role], want, rc):
            errors.append(f"{role}/{event}: wrong TID, CPU, base, effective priority or rc")
    positions = {r["phase"]: r["line"] for r in snaps if r.get("phase")}
    positions.update({f"{role}:{event}": r["line"] for (role, event), r in by_key.items()})

    def ordered(*names):
        positions_known = all(name in positions for name in names)
        if not positions_known or any(positions[a] >= positions[b] for a, b in zip(names, names[1:])):
            errors.append("order " + " < ".join(names))

    ordered("L1:enter_d1", "base", "L1:wait_d2", "middle", "H:wait_d1", "chain")
    ordered("L2:enter_d2", "base")
    pre_release = "chain"
    if cancel:
        ordered("chain", "H:cancel_eintr", "cancelled")
        pre_release = "cancelled"
    ordered(pre_release, "L2:leave_d2", "L1:enter_d2", "transfer")
    ordered("L2:leave_d2", "L2:drop_d2", "transfer")
    ordered("transfer", "L1:leave_d2", "L1:drop_d2", "outer_only", "L1:leave_d1", "L1:drop_d1", "released")
    if not cancel:
        ordered("L1:leave_d1", "H:enter_d1", "released", "H:leave_d1", "H:drop_d1", "idle")
    ordered("idle", "H:done", "L1:done", "L2:done")
    return errors

def check_case(case, arm, records):
    errors = []
    if (not records or records[0]["kind"] != "P63M_BEGIN" or records[-1]["kind"] != "P63M_END" or
        sum(r["kind"] == "P63M_BEGIN" for r in records) != 1 or
        sum(r["kind"] == "P63M_END" for r in records) != 1):
        return ["case boundaries"]
    start = records[0]
    if any(k not in start for k in ("m", "r", "cpu", "t1", "t2", "th", "d1", "d2")):
        return ["incomplete case header"]
    if (start["m"], start["r"], start["cpu"]) != (int(arm[0]), int(arm[1]), 0):
        errors.append("guest configuration or control CPU")
    if (len({start["t1"], start["t2"], start["th"]}) != 3 or min(start["t1"], start["t2"], start["th"]) <= 0 or
        start["d1"] == start["d2"] or any(not start[k] or start[k] & 3 for k in ("d1", "d2"))):
        errors.append("invalid owner or lock identities")
    phases = list(PHASES)
    if case == "cancel":
        phases.insert(3, "cancelled")
    snaps = [r for r in records if r["kind"] == "P63M"]
    if [r.get("phase") for r in snaps] != phases:
        errors.append("missing, duplicate or disordered phases")
    for row in snaps:
        phase = row.get("phase")
        if phase not in phases:
            continue
        for k, expected in expected_snapshot(case, phase, arm, start).items():
            if row.get(k) != expected:
                errors.append(f"{phase}/{k}={row.get(k)}, expected {expected}")
    errors.extend(check_actions(case, [r for r in records if r["kind"] == "P63M_ACT"], start, arm, snaps))
    if records[-1].get("violations") != 0:
        errors.append("guest violations")
    return errors


def analyze(out):
    manifest = json.loads((out / "run.json").read_text())
    environment(out, manifest)
    rows, snapshots, actions = [], [], []
    for idx, (pair, arm) in enumerate(boot_order(manifest["pairs"], manifest["arms"]), 1):
        stem = f"{pair:02d}-{arm}"
        raw, metapath = out / (stem + ".serial.txt"), out / (stem + ".json")
        serial = raw.read_text(errors="replace") if raw.is_file() else ""
        meta = json.loads(metapath.read_text()) if metapath.is_file() else {}
        data, errors = decode(serial)
        if (not raw.is_file() or sha(raw) != meta.get("serial_sha256") or
            (meta.get("index"), meta.get("pair"), meta.get("arm"), meta.get("status"), meta.get("returncode"))
                != (idx, pair, arm, "exited", 0)):
            errors.append("boot identity, exit or serial checksum")
        cmd = meta.get("command", [])
        img = manifest["images"][arm]
        for flag, val in (("-append", ARGS), ("-smp", SMP), ("-accel", "tcg"), ("-kernel", img["kernel"]),
                          ("-initrd", img["initrd"])):
            if cmd.count(flag) != 1 or cmd[cmd.index(flag)+1:cmd.index(flag)+2] != [val]:
                errors.append("wrong command " + flag)
        if (FAULT.search(serial) or TIMED_OUT.search(serial) or
            serial.count("P63_GUEST release=6.18.0 online=0-1 sched_ext=absent") != 1 or
            serial.count("P63_POWEROFF") != 1 or serial.count("reboot: Power down") != 1):
            errors.append("guest version, diagnostics, topology or shutdown")
        starts = [r.get("case") for r in data if r["kind"] == "P63M_BEGIN"]
        if starts != list(CASES) or any(r.get("case") not in CASES for r in data):
            errors.append("wrong case list")
        case_blocks = [r.get("case") for i, r in enumerate(data) if not i or r.get("case") != data[i-1].get("case")]
        if case_blocks != list(CASES):
            errors.append("interleaved case records")
        for case in CASES:
            rec = [r for r in data if r.get("case") == case]
            issues = errors + check_case(case, arm, rec)
            rows.append(dict(pair=pair, arm=arm, case=case, valid=int(not issues), errors=" | ".join(issues)))
            head = next((r for r in rec if r["kind"] == "P63M_BEGIN"), {})
            ids = {k: head.get(k) for k in ("d1", "d2", "t2", "t1", "th")}
            for r in rec:
                if r["kind"] == "P63M":
                    snapshots.append(dict(pair=pair, arm=arm, **ids, **r))
                if r["kind"] == "P63M_ACT":
                    actions.append(dict(pair=pair, arm=arm, **r))
    write_csv(out / "summary.csv", rows)
    if snapshots:
        write_csv(out / "snapshots.csv", snapshots)
    if actions:
        write_csv(out / "actions.csv", actions)
    failed = [r for r in rows if not r["valid"]]
    n = len(manifest["arms"]) * manifest["pairs"]
    bad_boots = {(r["pair"], r["arm"]) for r in failed}
    print(f"{n-len(bad_boots)}/{n} boots; {len(rows)-len(failed)}/{len(rows)} scenarios", flush=True)
    for row in failed[:6]:
        print(row)
    return int(bool(failed))


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--pairs", type=int, default=10, help="number of boots per selected arm")
    p.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    out = args.out.resolve()
    if args.replay:
        return analyze(out)
    if args.lab is None or args.pairs < 1 or len(set(args.arms)) != len(args.arms):
        p.error("supply --lab, a positive pair count and unique arms")
    lab = args.lab.resolve()
    cmd, env, version = qemu_command(lab, "tcg")
    out.mkdir(parents=True, exist_ok=False)
    imgs = {arm: image(lab, arm, out) for arm in args.arms}
    manifest = dict(arms=args.arms, pairs=args.pairs, images=imgs, append=ARGS, smp=SMP,
                    qemu=version, watchdog_seconds=60, started_utc=utcnow())
    environment(out, manifest)
    write_json(out / "run.json", manifest)
    for index, (pair, arm) in enumerate(boot_order(args.pairs, args.arms), 1):
        stem = f"{pair:02d}-{arm}"
        raw, metadata = out / (stem + ".serial.txt"), out / (stem + ".json")
        command = [*cmd, "-kernel", imgs[arm]["kernel"], "-initrd", imgs[arm]["initrd"], "-append", ARGS]
        meta = dict(index=index, arm=arm, pair=pair, command=command, started_utc=utcnow(), status="running")
        write_json(metadata, meta)
        print("boot " + stem, flush=True)
        start = time.monotonic()
        try:
            with raw.open("xb") as log:
                result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                        env=env, timeout=manifest["watchdog_seconds"])
            meta.update(returncode=result.returncode, status="exited")
        except subprocess.TimeoutExpired:
            meta.update(returncode=None, status="watchdog")
        except OSError as exc:
            meta.update(returncode=None, status="launch_failed", error=str(exc))
        meta.update(elapsed_s=round(time.monotonic()-start, 3), serial_sha256=sha(raw) if raw.is_file() else None)
        write_json(metadata, meta)
    return analyze(out)


if __name__ == "__main__":
    sys.exit(main())
