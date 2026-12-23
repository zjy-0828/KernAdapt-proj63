"""Replay saved ARM64 boots. No network, VM or kernel build is needed."""
import argparse
import hashlib
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
FORMAL = ROOT / "formal"
JUDGE = FORMAL / "judge.py"
RUNS = {
    "formal": "run-20261223T144056Z-QAeT",
    "repeat": "demo-DxpQKHYL",
    "recording": "demo-GrIk6hRk",
}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, name = line.split(None, 1)
        name = name.removeprefix("./")
        require(name not in result and re.fullmatch("[0-9a-f]{64}", digest),
                f"Invalid manifest entry in {path.name}: {name}")
        result[name] = digest
    require(result, f"Empty manifest: {path}")
    return result


def verify_manifest(folder):
    for name, digest in manifest(folder / "SHA256SUMS").items():
        p = folder / name
        require(folder in p.resolve().parents and p.is_file() and sha(p) == digest,
                f"File missing or changed: {folder.name}/{name}")


def verify_sources():
    verify_manifest(ROOT)
    verify_manifest(FORMAL)
    require((FORMAL / "status").read_text().strip() == "0", "Formal build/run failed")
    inputs = manifest(FORMAL / "inputs.sha256")
    for name in ("LICENSE", "boot.sh", "build.sh", "init.S", "run.sh",
                 "chain_check.c", "regress.c"):
        key = "tests/proj63/latency16/" + name if name.endswith(".c") else name
        require(sha(ROOT / "sources" / name) == inputs[key], f"Source mismatch: {key}")
    for name in ("judge.py", "REVISION"):
        require(sha(FORMAL / name) == inputs[name], f"Input mismatch: {name}")


def check_boot(batch, stem, mode):
    src = ROOT / batch
    cmd = shlex.split((src / (stem + ".command")).read_text(encoding="utf-8"))
    base = "/root/ka-arm64/kit/" + RUNS[batch] + "/out/"
    require(cmd[0] == "qemu-system-aarch64", f"{stem}: wrong emulator")
    for option, value in (("-accel", "tcg"), ("-cpu", "cortex-a72"), ("-smp", "6"),
                          ("-m", "512M"), ("-kernel", base + "arch/arm64/boot/Image"),
                          ("-initrd", base + "initramfs.cpio")):
        require(cmd.count(option) == 1 and cmd[cmd.index(option) + 1:][:1] == [value],
                f"{batch}/{stem}: wrong {option}")
    flag = "p63." + mode + "=1"
    require(cmd[-2] == "-append" and cmd[-1].split()[-1] == flag,
            f"{batch}/{stem}: wrong case")
    lines = (src / (stem + ".serial")).read_text(encoding="utf-8").splitlines()
    require("Kernel command line: " + cmd[-1] in lines and
            "smp: Brought up 1 node, 6 CPUs" in lines, f"{batch}/{stem}: boot mismatch")
    if mode == "chaincheck":
        # The two phase-4 records straddle the cancellation of priority 19.
        edges = [line for line in lines if line.startswith("P63CHAIN edge ")]
        first = [(1, 79), (2, 44), (3, 19), (4, 19), (4, 44)]
        expected = [(case, phase, prio, prio) for case in (0, 1)
                    for phase, prio in first + ([(5, 79)] if case else [])]
        pattern = r"case=(\d+) phase=(\d+) donor=\d+ owner_prio=(\d+) bridge_prio=(\d+) "
        actual = [tuple(map(int, m.groups())) for line in edges
                  for m in [re.search(pattern, line)] if m]
        require(len(actual) == len(edges) and actual == expected,
                f"{batch}/{stem}: priority trace mismatch")


def judge(tmp):
    return subprocess.run([sys.executable, "-IB", str(JUDGE), str(tmp)],
                          stdout=subprocess.PIPE, text=True, encoding="utf-8")


def check_counterexample(tmp):
    log = tmp / "1-chaincheck.serial"
    original = log.read_bytes()
    require(original.count(b"x_after_a=44 ") == 1 and original.count(b"P63CHAIN PASS") == 1,
            "Unexpected handoff input")
    log.write_bytes(original.replace(b"x_after_a=44 ", b"x_after_a=79 "))
    test = judge(tmp)
    failed = [line.strip() for line in test.stdout.splitlines() if "FAIL" in line]
    require(test.returncode == 1 and failed == ["1 chaincheck FAIL handoff"]
            and test.stdout.count(" PASS") == 5, "Unexpected counterexample result")
    print("[counterexample] Rejected as expected: " + failed[0])


def replay(batch):
    src = ROOT / batch
    if batch == "recording":
        verify_manifest(src)
    for name in ("image.sha256", "lock-files.sha256", "fragment"):
        require(sha(src / name) == sha(FORMAL / name), f"{batch}: different {name}")
    require(sha(src / ".config") == manifest(FORMAL / "image.sha256")[".config"],
            f"{batch}: different config")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        for i in (1, 2, 3):
            for mode in ("check", "chaincheck"):
                stem = f"{i}-{mode}"
                check_boot(batch, stem, mode)
                for suffix in (".serial", ".exit"):
                    shutil.copyfile(src / (stem + suffix), tmp / (stem + suffix))
        result = judge(tmp)
        print(f"[{batch}]")
        print(result.stdout, end="")
        require(result.returncode == 0 and result.stdout.count(" PASS") == 6,
                f"{batch}: fixture failed")
        require((tmp / "summary.csv").read_bytes() == (src / "summary.csv").read_bytes(),
                f"{batch}: CSV differs")
        if batch == "recording":
            check_counterexample(tmp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true",
                        help="also replay the recorded run and its temporary counterexample")
    args = parser.parse_args()
    verify_sources()
    for batch in (RUNS if args.all else ("formal", "repeat")):
        replay(batch)
    print("Verified " + ("all three" if args.all else "both") + " batches. No guest was started.")


if __name__ == "__main__":
    main()
