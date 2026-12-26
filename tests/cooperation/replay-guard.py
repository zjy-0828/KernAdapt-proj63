"""Replay experimental registered-reader guard tests, separate from base C."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOG = ROOT / "evidence/log"
V1 = LOG / "cooperation-cancel-prototype"
V2 = LOG / "cooperation-cancel-v2"
MODES = {1: "runnable", 2: "sleeping"}


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(value, key):
    if not value:
        raise ValueError(key)


def run(script, serial, *args):
    return subprocess.check_output(
        [sys.executable, "-B", str(HERE / script), str(serial), *args], text=True)


def main():
    build = read(V2 / "build.json")
    require(sha(V2 / "kernel.config") == build["config"], "config")
    for path, digest in build["inputs"].items():
        require(sha(ROOT / path) == digest, path)
    guests = {}
    unique = set()
    for folder, prefix, kernel in (
            (V1, "proto", "1a6de51c7bb21888c0e1c559c5c8d591458b213236e7447632e469bff4177091"),
            (V2, "live", build["image"])):
        for mode, holder in MODES.items():
            for boot in (1, 2):
                key = f"{prefix}-{mode}-{boot}"
                host = read(folder / (key + ".host.json"))
                serial = folder / (key + ".serial")
                digest = sha(serial)
                require(host["case"] == mode and host["qemu_rc"] == 0, key)
                require(host["kernel_sha256"] == kernel and host["serial_sha256"] == digest, key)
                require(digest not in unique, "duplicated boot " + key)
                unique.add(digest)
                require(guests.setdefault(mode, host["guest_sha256"]) == host["guest_sha256"], key)
                text = serial.read_text()
                require(re.findall(r"P63CDBG holder_mode=(\w+)", text) == [holder], key)
                audit = json.loads(run("validate-cancel-online.py", serial))
                require(audit == read(folder / (key + ".audit.json")), "audit " + key)
                # A queued writer went off CPU before the signal. Never infer
                # cancellation from the marker or the QEMU exit code alone.
                off = re.findall(r"P63CDBG phase=before_signal writer=(\d+) state=258 onrq=0 oncpu=0 ", text)
                require(off == [audit["writer"]], key)
                run("cancel/audit.py", serial, "--ext", "1")
    require(len(set(guests.values())) == 2, "trigger alias")
    for i in (1, 2, 3):
        name = f"plain-{i}"
        serial = V2 / (name + ".serial")
        require(sha(serial) == build["outputs"][name]["serial"], name)
        if i != 3:
            require(re.findall(r"P63CDBG holder_mode=(\w+)", serial.read_text()) == [MODES[i]], name)
        replay = run("cancel/audit-grant.py" if i == 3 else "cancel/audit.py", serial)
        require(replay == (V2 / (name + ".log")).read_text(), name)
        # Repeat runs recorded both the runner status and the artifact digests.
        serial = V2 / f"confirm-{i}.serial"
        receipt = (V2 / f"confirm-{i}.receipt").read_text().splitlines()
        require(len(receipt) == 4 and receipt[0] == f"mode={i} runner_rc=0", name)
        require([line.split()[0] for line in receipt[1:]] == [
            build["image"], build["outputs"][name]["initramfs"], sha(serial)], name)
        replay = run("cancel/audit-grant.py" if i == 3 else "cancel/audit.py", serial)
        require(replay == (V2 / f"confirm-{i}.log").read_text(), "confirmation " + name)
    require(build["config"] == read(ROOT / "kernel/locking/rwlock/validated-build.json")
            ["profiles"]["C"]["config_sha256"], "C-derived config drift")
    for boot in (2, 3):
        key = f"grant-{boot}"
        host = read(V2 / (key + ".host.json"))
        serial = V2 / (key + ".serial")
        require(host["case"] == 3 and host["qemu_rc"] == 0 and
                host["kernel_sha256"] == build["image"] and
                host["serial_sha256"] == sha(serial) and sha(serial) not in unique and
                host["guest_sha256"] == "a437ba8548b52591046a31b66a3d1f520e7a730ff88e26d99a67d0e50786612f",
                "grant receipt " + key)
        unique.add(sha(serial))
        require(json.loads(run("validate-grant-online.py", serial)) ==
                read(V2 / (key + ".audit.json")), key)
    bad = LOG / "negative/proto-v1-grant-unsupported.serial"
    result = subprocess.run([sys.executable, "-B", str(HERE / "cancel/audit-grant.py"), str(bad)],
                            capture_output=True)
    require(result.returncode != 0 and "Invalid argument" in bad.read_text(), "unsupported trigger")
    print("Registered guards only: prototype v1 online 4/4; v2 online 4/4, plain 3/3 twice, online grants 2/2; rejected unsupported v1 trigger")


if __name__ == "__main__":
    main()
