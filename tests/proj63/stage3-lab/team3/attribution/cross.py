#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AI-assisted offline comparison. Only --run can build the two absent crossings."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
T = ROOT/"repo/tests/proj63/stage3"
sys.path.insert(0, str(HERE.parent))
from cancel_check import check, host, load, serial, sha

# Bit order is claim, signal. The two historical ends are never submitted.
OLD = {"00": "cancel01", "11": "cancel02"}
NEW = {"10": "claim-only", "01": "signal-only"}
CONFIG = "a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb"
RD = "4c6ab30db716b46bac6abb164e38cfb4b70c35fbd714ae872e793cb8eff86cc6"
QEMU = "5ed3c1bb3c9b40aa56d736c03e0d4510749d17c73669219e97a92c8bd70ee66b"
BIOS = "8f27163afee12e1334fa44b108a4bcce81ec06fb3261fbaa8e2543933933f110"
FIXTURE = "90b6163cf09e26b188bd668384ebe93b82299fbcfe57bf7606e12a362e27f062"
PRE = "a4950a9fb3a4780b8e301b14f67e0a07b6d9041fc5b34face31c4194195e1623"
POST = "00ee6f9292fedd338b8732978a3b1264495ac3c165b2d3004b0d6acc14d7ca8e"
LOCKS = "6172c283c2fd69c129406fda419d020fe016181699f4182525c35327ed5854ed"
MANIFEST = ("441cae5e94dc99de05883aa7d90f30d109f63437bab1b92eba78b748eef51f3a",
            "3cbbee71fd7ee575aa820579cc085212bf9147bd89a50fb0fc691a0409ae4a4c")
SERIAL = ("535f6c290c32791bfa69bdb99d9492e2e0219ef57a5f9b3595956fb1c77fedca",
          "0263127f8491bdf3f6c701707850e3d6e4e22e48cad59bb5d556618dad272b23")
INPUTS = {
    "claim.patch": "659b7d2ad3592ea1cef6f7df7b893f9939057a5144b86cd393dd35e3e354d17b",
    "signal.patch": "9af7e0adcdab0065c421158706e3a4e179733770fcec41aaa07021bcd61c3028",
    "udf.patch": "444a9fb1574eb0f710265e39404e395eb6301903c807c4ca71eea067539baa29",
    "guest.py": "be47b44606aa6f8c4399b6971a142a0defca6a493f90dde58724ff4b2b4a9489",
    "instrument.py": "ff5bfa5d4780fb00a38375c512e45b5f0b8b5fdfbd0c08f917a3363dfe29ae95",
    "cancel.c": FIXTURE, "debug.config": CONFIG,
}


def pins(path, expected):
    check(sha(path) == expected, str(path))
    return {name: h for h, name in (line.split() for line in path.read_text().splitlines())}


def study_inputs():
    for file, h in INPUTS.items():
        check(sha(T/file) == h, file)
    check(sha(HERE.parent/"cancel_check.py") ==
          "666696b0f26d704f75b831b74fe3f3046ef269e855babf64ffede8e2bd09ab7c", "reviewer")
    pre = pins(ROOT/"prepare03/before", PRE)
    post = pins(ROOT/"prepare03/after", POST)
    lock = pins(ROOT/"candidate/lock-files.sha256", LOCKS)
    builds = [pins(ROOT/name/"files.sha256", MANIFEST[i]) for i, name in enumerate(OLD.values())]
    for i, name in enumerate(OLD.values()):
        for file in ("rwsem.c", "Makefile", ".config"):
            check(sha(ROOT/name/file) == builds[i][file], file)
        check(builds[i][".config"] == CONFIG, "config")
        check(sha(ROOT/name/"smoke/serial.log") == SERIAL[i], "archived serial")
        check([h for f, h in builds[i].items() if f.endswith("/ka3_cancel.c")] == [FIXTURE],
              "fixture")
    check(sha(ROOT/"cancel02/ka3_cancel.c") == FIXTURE, "archived fixture")
    check(sha(ROOT/"cancel02/rtmutex.c") == post["kernel/locking/rtmutex.c"], "signal")
    check(sha(ROOT/"cancel02/rwbase_rt.c") == lock["kernel/locking/rwbase_rt.c"], "rwbase")
    check(sha(ROOT/"lab/rtmutex.c.F") == pre["kernel/locking/rtmutex.c"], "F rtmutex")
    for patch, base, changed in [
        ("claim", ROOT/"cancel01/rwsem.c", ROOT/"cancel02/rwsem.c"),
        ("signal", ROOT/"lab/rtmutex.c.F", ROOT/"cancel02/rtmutex.c"),
    ]:
        # Both controlled diffs are pure single-hunk additions.
        lines = (T/(patch+".patch")).read_bytes().splitlines(keepends=True)[3:]
        check(all(x.startswith((b" ", b"+")) for x in lines), "unexpected hunk")
        old = b"".join(x[1:] for x in lines if x.startswith(b" "))
        new = b"".join(x[1:] for x in lines)
        data = base.read_bytes()
        check(data.count(old) == 1 and data.replace(old, new) == changed.read_bytes(), patch)
    check((ROOT/"cancel02/Makefile").read_bytes() == (ROOT/"cancel01/Makefile").read_bytes()
          + b"CFLAGS_ka3_late.o += -DKA_CLAIM_CHECK\n", "inactive object flags")
    check(b"obj-y += ka3_late.o" not in (ROOT/"cancel02/Makefile").read_bytes(), "late hook")
    return pre, post, lock, builds


def expected(code, inputs):
    pre, post, lock, builds = inputs
    c, s = map(int, code)
    return {"rwsem.c": builds[c]["rwsem.c"], "rtmutex.c": (pre, post)[s]["kernel/locking/rtmutex.c"],
            "rwbase_rt.c": lock["kernel/locking/rwbase_rt.c"], "Makefile": builds[c]["Makefile"],
            "ka3_cancel.c": FIXTURE, ".config": CONFIG, "embedded.config": CONFIG}


def compile_arm(path, code, inputs, jobs):
    check(code in NEW, "refusing an existing arm")
    path.mkdir(exist_ok=False)
    lab, receipt, obj = path/"lab", path/"prepare", path/"obj"
    tree, locks = lab/"linux", lab/"linux/kernel/locking"
    env = dict(os.environ, KA_LAB=str(lab), KA_RUN=str(receipt),
               PYTHONDONTWRITEBYTECODE="1", LC_ALL="C")
    for name in ("KA_OBJ", "KCONFIG_CONFIG", "KA_UDF", "KA_LEGACY", "KA_UDF_DIAG"):
        env.pop(name, None)

    def call(command, *, cwd=path, output=None, stdin=None):
        args = list(map(str, command))
        before = time.time_ns()
        with (path/"build.log").open("ab") as log:
            p = subprocess.run(args, cwd=cwd, env=env, stdout=output or log, stderr=log, input=stdin)
        with (path/"build.jsonl").open("a") as record:
            print(json.dumps(dict(cmd=args, begin=before, end=time.time_ns(), exit=p.returncode)),
                  file=record)
        p.check_returncode()

    check(sha(T/"stage.sh") == "323cf57e8c4c77471767338d2d1f5c13fcfeadf3f5d31bc4a339df766bb0c6fb"
          and sha(T.parent/"kernadapt-cooperation/prepare.sh") ==
          "ec0b0ed9850bc865c2afa7dc83e3398583344343c64e58c653f2a4e706c84e80", "prepare scripts")
    # Reconstruct privately. Never touch the candidate, old build object dirs or boot evidence.
    call(["bash", T/"stage.sh", "prepare"], cwd=ROOT/"repo")
    check(sha(receipt/"before") == PRE and sha(receipt/"after") == POST and
          sha(lab/"lock-files.sha256") == LOCKS, "fresh candidate identity")
    # Match the original diagnostic trees (no UDF change). Drop exactly one lock change.
    for patch in ("udf", "signal" if code == "10" else "claim"):
        call(["patch", "--no-backup-if-mismatch", "-p1", "--batch", "--fuzz=0",
              "--reverse", "--force"], cwd=tree, stdin=(T/(patch+".patch")).read_bytes())
    pre, post, lock, builds = inputs
    c, s = map(int, code)
    for file, h in {**lock, **pre}.items():
        enabled = (file == "kernel/locking/rwsem.c" and c) or (file == "kernel/locking/rtmutex.c" and s)
        check(sha(tree/file) == (post[file] if enabled else h), file)
    # instrument.py restores F's rwsem.c and reapplies claim iff requested.
    # Seed that backup with the manifest-verified preimage rather than a modified file.
    check(sha(ROOT/"lab/rwsem.c.F") == pre["kernel/locking/rwsem.c"], "F rwsem")
    shutil.copyfile(ROOT/"lab/rwsem.c.F", lab/"rwsem.c.F")
    call([sys.executable, "-IB", T/"instrument.py", lab, "candidate" if c else "baseline", "cancel"])
    files = expected(code, inputs)
    for f in ("Makefile", "rwsem.c", "rtmutex.c", "rwbase_rt.c", "ka3_cancel.c"):
        check(sha(locks/f) == files[f], f)
        shutil.copyfile(locks/f, path/f)
    obj.mkdir()
    shutil.copyfile(T/"debug.config", obj/".config")
    make = ["make", "-C", tree, f"O={obj}"]
    call(make + ["olddefconfig"])
    check(sha(obj/".config") == CONFIG, "config before build")
    call(make + [f"-j{jobs}", "bzImage"])
    for name in ("arch/x86/boot/bzImage", ".config", "System.map"):
        shutil.copyfile(obj/name, path/Path(name).name)
    with (path/"embedded.config").open("xb") as out:
        call(["bash", tree/"scripts/extract-ikconfig", path/"bzImage"], output=out)
    for f, h in files.items():
        check(sha(path/f) == h, f)
        if f.endswith(".c") or f == "Makefile":
            check(sha(locks/f) == h, f)
    with (path/"built.json").open("x") as target:
        print(json.dumps(dict(code=code, files=files, kernel=sha(path/"bzImage"),
                              symbols=sha(path/"System.map"), calls=sha(path/"build.jsonl")),
                         indent=2), file=target)


def inspect(path, kernel):
    guest = path/"smoke"
    identity, end, cmdline = host(guest, 4, "smoke", kernel, RD)
    check(identity["qemu"] == QEMU and identity["bios"] == BIOS, "runtime")
    rows, _, _ = serial((guest/"serial.log").read_text(), "smoke", 4, cmdline)
    ordered = [r for r in rows if r.group == "ordered"]
    check(len(ordered) == 8, "incomplete ordered block")
    cases = {f"run{r.run}-slot{r.slot}": dict(response_ns=r.response, w_cpu=r.w_cpu,
                                              within100ms=r.response <= 100_000_000)
             for r in ordered if r.event == "signal"}
    return dict(kernel=kernel, serial=sha(guest/"serial.log"), start=identity["start"], end=end,
                host=identity["boot"], signals=cases, grants=4, reacquired=8)


def cross(path, code, inputs, args):
    if args.run and not path.exists():
        compile_arm(path, code, inputs, args.jobs)
    done = load(path/"built.json")
    check(done["code"] == code and done["files"] == expected(code, inputs), "crossed arm")
    for f, h in done["files"].items():
        check(sha(path/f) == h, f)
    check(sha(path/"bzImage") == done["kernel"] and sha(path/"System.map") == done["symbols"]
          and sha(path/"build.jsonl") == done["calls"], "build identities")
    calls = [json.loads(x) for x in (path/"build.jsonl").read_text().splitlines()]
    check(len(calls) == 7 and all(x["exit"] == 0 for x in calls), "build calls")
    if args.run and not (path/"smoke").exists():
        from guest import boot
        with contextlib.redirect_stdout(sys.stderr):
            boot(path/"smoke", path/"bzImage", ROOT/"busy.cpio", 4, "ka_cancel=smoke",
                 ["KA_CANCEL END mode=smoke"], 120)
    return inspect(path, done["kernel"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--batch", help="private child directory under attribution")
    parser.add_argument("--arm", choices=tuple(NEW), action="append")
    parser.add_argument("--jobs", type=int, default=16)
    args = parser.parse_args()
    if args.run or args.arm:
        check(args.batch, "specify --batch for new cells")
    inputs = study_inputs()
    results = {code: inspect(ROOT/name, inputs[3][int(code[0])]["bzImage"])
               for code, name in OLD.items()}
    errors = {}
    if args.run:
        check(os.path.samefile("/proc/self/fd/9", Path.home()/".cache/kernadapt-proj63/host-heavy.lock"),
              "scheduler lease")
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        sys.path.insert(0, str(T))
        from guest import BIOS as bios, QEMU as qemu
        check(sha(bios) == BIOS and sha(qemu) == QEMU and sha(ROOT/"busy.cpio") == RD, "runtime")
        check(args.jobs > 0, "build jobs")
        for code, folder in OLD.items():
            check(sha(ROOT/folder/"bzImage") == results[code]["kernel"], "archived kernel")
    if args.batch:
        lab = HERE/args.batch
        check(lab.resolve().parent == HERE and not lab.is_symlink(), "private batch path")
        if args.run:
            lab.mkdir(exist_ok=True)
        arms = args.arm or list(NEW)
        check(len(set(arms)) == len(arms), "duplicate arm")
        for code in arms:
            folder = lab/NEW[code]
            try:
                check(not folder.is_symlink(), "arm path")
                results[code] = cross(folder, code, inputs, args)
            except Exception as exc:
                # Keep failed builds, incomplete rows, panic and actual process status.
                err = dict(path=str(folder), reason=repr(exc))
                for name in ("build.jsonl", "smoke/serial.log", "smoke/result.json", "smoke/qmp.jsonl"):
                    if (folder/name).is_file():
                        err[name] = sha(folder/name)
                errors[code] = err
    for field in ("kernel", "serial", "start"):
        check(len({x[field] for x in results.values()}) == len(results), "reuse "+field)
    pairs = {}
    for a, b, change in [("00", "10", "claim"), ("01", "11", "claim"),
                         ("00", "01", "signal"), ("10", "11", "signal")]:
        if a not in results or b not in results:
            continue
        pairs[f"{a}->{b}"] = dict(change=change, delta_ns={
            k: results[b]["signals"][k]["response_ns"]-v["response_ns"]
            for k, v in results[a]["signals"].items()})
    print(json.dumps(dict(bit_order=["claim", "signal"], cells=results, errors=errors,
                          missing=sorted(set(NEW)-set(results)), descriptive_pairs=pairs,
                          note="one ordered observation per run/slot, not a timing distribution"),
                     indent=2, sort_keys=True))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())

