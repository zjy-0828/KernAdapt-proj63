"""Read only the three historical TCG batches from the pinned local Git object."""
import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

CLOUD = "5583e45682ce8bcb70b898e96ed3e6395a9945e0"
BASE = "ab926dd696698c0a1a59f84f97df3d32ce4560d8"
PREFIX = "evidence/proj63/2026-12-15-"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def batch(reference, folder, count, manifest="SHA256SUMS"):
    def read(name):
        cmd = ["git", "--no-replace-objects", "-C", str(reference), "cat-file", "blob",
               f"{CLOUD}:{PREFIX}{folder}/{name}"]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
                                env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL=""))
        require(result.returncode == 0,
                f"need local object {CLOUD}:{folder}/{name} via DOT_REFERENCE")
        return result.stdout

    files = {}
    for line in read(manifest).decode().splitlines():
        digest, name = line.split("  ", 1)
        name = name.removeprefix("./")
        require(not Path(name).is_absolute() and ".." not in Path(name).parts and
                name not in files, "manifest path")
        files[name] = read(name)
        require(sha(files[name]) == digest, f"{folder}/{name} hash")
    require(len(files) == count, folder + " manifest count")
    return files


def guest(raw, nonce):
    serial = raw.decode("ascii").replace("\r", "")
    require(nonce in serial and serial.strip().endswith("reboot: Power down"), "boot identity/exit")
    require(not re.search(r"BUG:|WARNING:|Oops:|Kernel panic|scheduling while atomic|soft lockup",
                          serial, re.I), "guest diagnostic")
    return serial


def reader(serial):
    require("P63_CLOUD_C_RC=0" in serial and "P63TR_DONE cases=2 raw=1 legacy=1" in serial,
            "reader terminal")
    for n in (2, 3):
        require(f"P63TR_CASE n={n} exclusive=1 drained=1 restored={n} reacquire=1" in serial,
                "reader exclusion")
        matches = re.findall(rf"P63TR_ACTOR n={n} first=(\d) index=(\d) tid=(\d+) "
                             r"base=120 eff=(\d+) released=(\d) class=\d+", serial)
        tids = [row[2] for row in matches[:n]]
        require(len(set(tids)) == n, "reader task identity")
        expected = [(str(first), str(i), tids[i], "19" if i == first < 2 else "120",
                     str(int(i < first))) for first in range(n) for i in range(n)]
        require(matches == expected, "reader donation or anonymous reader")
        for index, tid in enumerate(tids):
            require(f"P63TR_READER_DONE n={n} index={index} tid={tid} before=120 after=120 final=120"
                    in serial, "reader recovery")


def readers(first, debug):
    plan = json.loads(first["plan.json"])
    build = json.loads(first["build-result.json"])
    require(plan["commit"] == BASE and plan["base"]["nonce"] != plan["candidate"]["nonce"],
            "08 scope")
    ids = set()
    for arm in ("base", "candidate", "boot"):
        files = debug if arm == "boot" else first
        raw = files[arm + "/reader.serial"]
        exit_log = json.loads(files[arm + "/host-exit.json"])
        if arm == "boot":
            facts = json.loads(debug["boot/reader09-receipt.json"])
            objects = json.loads(debug["build/build-result.json"])["artifacts"]
            require(facts["base_config_sha256"] == plan["config_sha256"] and
                    debug["build/config.diff"].strip() == b"DEBUG_ATOMIC_SLEEP n -> y" and
                    facts["build_result_sha256"] == sha(debug["build/build-result.json"]) and
                    facts["bzimage_sha256"] == objects["arch/x86/boot/bzImage"] and
                    facts["diagnostic_config_sha256"] == objects[".config"] and
                    facts["serial_sha256"] == sha(raw), "09 binding")
            cmd = facts["actual_command"]
        else:
            facts = json.loads(first[arm + "/reader.json"])
            objects = build[arm]["artifacts"]
            require(facts["kernel"] == plan[arm]["bzimage_sha256"] == objects["arch/x86/boot/bzImage"]
                    and facts["config"] == plan["config_sha256"] == objects[".config"]
                    and facts["nonce"] == plan[arm]["nonce"] and facts["serial"] == sha(raw),
                    "08 binding")
            cmd = facts["command"]
        require(exit_log["exit"] == facts["exit"] == 0 and exit_log["status"] == "exited" and
                "tcg,thread=single" in cmd, "reader host exit or backend")
        ids.add(facts["nonce"])
        reader(guest(raw, "proj63.audit=" + facts["nonce"]))
    require(len(ids) == 3, "reused reader boot")


def ww(files):
    cfg = [files[f"M{i}/config.txt"] for i in (0, 1)]
    off = b"# CONFIG_PROJ63_MUTEX_PI is not set\n"
    require(cfg[0].count(off) == 1 and cfg[0].replace(off, b"CONFIG_PROJ63_MUTEX_PI=y\n") == cfg[1],
            "14 config diff")
    tokens = set()
    for i in (0, 1):
        arm = f"M{i}/"
        record = files[arm + "admitted-build-original-receipt"]
        journal = [json.loads(row) for row in record.splitlines()]
        approval = json.loads(files[arm + "admitted-build.json"])
        review = json.loads(files[arm + "independent-build-check.json"])
        intent = json.loads(files[arm + "intent.json"])
        receipt = json.loads(files[arm + "receipt.json"])
        require([e for e in journal if e["event"] == "make_exit"] == [review["make_exit"]] and
                review["make_exit"]["rc"] == approval["make_rc"] == 0 and
                sha(record) == approval["build_receipt_sha256"] == review["original_journal_sha256"],
                arm + "build receipt")
        if i == 0:
            require(journal[-1]["event"] == "hold" and "symbol missing" in journal[-1]["reason"],
                    "missing historical M0 hold")
        images = approval["artifact_sha256"]
        kernel = intent["argv"][intent["argv"].index("-kernel") + 1]
        require(images == review["artifact_sha256"] and sha(cfg[i]) == images[".config"] and
                approval["candidate"] == intent["candidate"] == BASE and
                intent["input_sha256"][kernel] == images["bzImage"], arm + "build/guest binding")
        raw = files[arm + "serial.raw"]
        token = receipt["guest_cmdline_token"]
        require(intent["guest_cmdline_token"] == token and receipt["runtime"]["rc"] == 0 and
                not files[arm + "qemu.stderr"] and receipt["raw"]["serial.raw"]["sha256"] == sha(raw)
                and receipt["contention_cases"] == 0 and receipt["performance"] is False,
                arm + "runtime scope")
        tokens.add(token)
        s = guest(raw, "p63ww=" + token)
        rows = re.findall(rf"P63WW1 CASE token={token} id=(\d+) attempt=1000 completed=1000 "
                          r"unlock=1000$", s, re.M)
        require(rows == list("012345") and "P63_OPT_PID=1 RC=0" in s and
                f"P63WW1 END token={token} arm={i} pid=1 status=PASS dbg=1" in s, arm + "counters")
    require(len(tokens) == 2, "reused WW boot")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path("."))
    ref = parser.parse_args().reference
    readers(batch(ref, "reader08-ordinary", 31), batch(ref, "reader09-ordinary-debug", 19))
    print("OFFLINE TCG | #08 base/candidate + #09 debug | 3 boots, 2 reader cases each")
    ww(batch(ref, "ww14-uncontended", 26, "OUTER-SHA256SUMS"))
    print("OFFLINE TCG | #14 M0 and M1 | build rc=0, M0 symbol HOLD retained, later review recorded")
    print("2 boots x 6 uncontended cases x 1000 | receipts and serials only, no image or new run")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"REJECT: {exc}")
