#!/usr/bin/env python3
"""Boot or replay R3 + selected reader PI; check original and added cases."""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rwlock-vm"))
import measurement as rw

APPEND = rw.ARGS + " proj63.tryanon=1"
NEEDED = ("PROJ63_RWSEM_PI", "PROJ63_RWSEM_READER_PI", "PROJ63_RWLOCK_PI",
          "PROJ63_RWLOCK_VM_TEST", "PROVE_LOCKING", "DEBUG_RWSEMS", "DEBUG_RT_MUTEXES")
TRY = re.compile(r"P63RA_TRY reader=(\d+) writer=(\d+) base=89 waiting=89 after=89 slots=0 killable=1 rc=-4 write_after=1")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(out, expected_boots):
    m = json.loads((out / "run.json").read_text())
    require(expected_boots > 0 and m.get("boots") == expected_boots, "unexpected boot count")
    require(m.get("fixture_sha256") == rw.sha(HERE / "fixture.c"), "fixture revision")
    expected = {".config": m["config_sha256"], "arch/x86/boot/bzImage": m["kernel_sha256"],
                "initramfs.cpio": m["initrd_sha256"]}
    saved = {}
    for line in (out / "image.sha256").read_text().splitlines():
        digest, name = line.split()
        require(name not in saved and re.fullmatch("[0-9a-f]{64}", digest), "invalid image record")
        saved[name] = digest
    require(saved == expected, "image metadata mismatch")
    config = (out / "kernel.config").read_text().splitlines()
    require(rw.sha(out / "kernel.config") == m["config_sha256"] and
            all(f"CONFIG_{key}=y" in config for key in NEEDED), "combined .config")
    rows = []
    serials = set()
    for boot in range(1, m["boots"] + 1):
        raw = out / f"{boot:02}.serial.txt"
        meta = json.loads((out / f"{boot:02}.json").read_text())
        require(meta["boot"] == boot and meta["status"] == "exited" and
                meta["returncode"] == 0 and rw.sha(raw) == meta["serial_sha256"], "boot integrity")
        require(meta["serial_sha256"] not in serials, "duplicate boot capture")
        serials.add(meta["serial_sha256"])
        for key, value in (("-append", APPEND), ("-smp", rw.SMP), ("-kernel", m["kernel"]),
                            ("-initrd", m["initrd"]), ("-accel", "tcg")):
            cmd = meta["command"]
            require(cmd.count(key) == 1 and cmd[cmd.index(key) + 1] == value, key)
        text = raw.read_text()
        require(not rw.FAULT.search(text) and not re.search("soft lockup|detected stalls|sleeping function called", text, re.I),
                "guest fault")
        for marker in ("P63TL_BEGIN pi=1 control=0", "P63_POWEROFF", "reboot: Power down",
                       "P63RA_DISTINCT_NESTED tracked=2 separate=1 clean=1",
                       "P63_GUEST release=6.18.0 online=0-3 rt_runtime_us=-1 rt_period_us=1000000"):
            require(text.count(marker) == 1, marker)
        attempts = TRY.findall(text)
        require(len(attempts) == 1 and len(set(attempts[0])) == 2, "anonymous reader/writer")
        events = []
        for line in text.splitlines():
            match = rw.EVENT.search(line)
            if match:
                case, role, phase, *values = match.groups()
                events.append(dict(case=case, role=role, phase=phase, **dict(zip(rw.FIELDS, map(int, values)))))
        for case in rw.CASES:
            errors = rw.check_case(case, "on", [e for e in events if e["case"] == case])
            require(not errors and text.count(f"P63TL_END case={case} violations=0") == 1, (case, errors))
        contracts = {}
        for line in text.splitlines():
            match = rw.CONTRACT.search(line)
            if match:
                op, *values = match.groups()
                require(op not in contracts, op)
                contracts[op] = tuple(map(int, values))
        require(set(contracts) == set(rw.NATIVE), "native checks")
        for op, value in contracts.items():
            bh = op.endswith("_bh")
            require(value == (513 if bh else 1, int(op.endswith("_irqsave")), int(bh), 0, 1), op)
        for case in rw.CASES[:2]:
            require(text.count(f"P63TL_PULSE case={case} active=1 owner_on_cpu=0 done=1 cpu=1 base=9") == 1, case)
        rows.append(dict(boot=boot, try_reader_tid=attempts[0][0], writer_tid=attempts[0][1],
                         effective_waiting=89, effective_after_cancel=89, writer_rc=-4, tracked_try_slots=0,
                         different_sem_nesting=1, r3_cases=len(rw.CASES), native_cases=len(contracts)))
    rw.write_csv(out / "summary.csv", rows)
    print(f"{len(rows)} clean boots, {len(rows)*11} checks")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path)
    parser.add_argument("--qemu-lab", type=Path)
    parser.add_argument("--boots", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replay", action="store_true")
    a = parser.parse_args()
    out = a.out.resolve()
    if a.replay:
        return check(out, a.boots)
    require(a.lab and a.qemu_lab and a.boots > 0, "supply labs and positive boot count")
    build = a.lab.resolve() / "build"
    subprocess.run(["sha256sum", "-c", "image.sha256"], cwd=build, check=True)
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(build / ".config", out / "kernel.config")
    shutil.copyfile(build / "image.sha256", out / "image.sha256")
    kernel = build / "arch/x86/boot/bzImage"
    initrd = build / "initramfs.cpio"
    args, env, version = rw.qemu_command(a.qemu_lab.resolve(), "tcg")
    args[args.index("-smp") + 1] = rw.SMP
    manifest = dict(boots=a.boots, kernel=str(kernel), kernel_sha256=rw.sha(kernel),
                    initrd=str(initrd), initrd_sha256=rw.sha(initrd), qemu=version,
                    config_sha256=rw.sha(out / "kernel.config"), fixture_sha256=rw.sha(HERE / "fixture.c"))
    rw.write_json(out / "run.json", manifest)
    for boot in range(1, a.boots + 1):
        cmd = [*args, "-kernel", str(kernel), "-initrd", str(initrd), "-append", APPEND]
        raw = out / f"{boot:02}.serial.txt"
        meta = dict(boot=boot, command=cmd, started_utc=datetime.now(timezone.utc).isoformat())
        with raw.open("xb") as fd:
            try:
                r = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=fd,
                                   stderr=subprocess.STDOUT, timeout=45)
                meta.update(status="exited", returncode=r.returncode)
            except subprocess.TimeoutExpired:
                meta.update(status="watchdog", returncode=None)
        meta["serial_sha256"] = rw.sha(raw)
        rw.write_json(out / f"{boot:02}.json", meta)
    check(out, a.boots)


if __name__ == "__main__":
    main()
