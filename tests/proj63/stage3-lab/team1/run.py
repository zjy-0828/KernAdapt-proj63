#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""KernAdapt #12, Codex-assisted. Run only from the controller's heavy-work queue."""
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from udfguest import boot, digest, save, QEMU, BIOS

HERE = Path(__file__).resolve().parent
S = HERE.parent
T = S / "repo/tests/proj63/stage3"
MEDIA = S / "results/stage3.udf"
LINUX = S / "candidate/linux"
LOCK = Path.home() / ".cache/kernadapt-proj63/host-heavy.lock"
ARMS = ("reader", "spin", "native", "writer")
spec = importlib.util.spec_from_file_location("check", T / "udf-check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def require(condition, what):
    if not condition:
        raise RuntimeError(what)


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def inputs():
    audit = json.loads((HERE / "audit.json").read_text())
    require(digest(MEDIA) == audit["media"] == "537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c", "disc changed")
    require(audit["fid"] == audit["unique_icb"] == 512 and not audit["missing"], "media audit")
    require(all(x.is_file() for x in (QEMU, BIOS)), "runtime")
    require({0, 2, 4, 6, 8} <= os.sched_getaffinity(0), "CPU assignment")
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "KVM")


def image(path, arm):
    require((path / "built").is_file(), path)
    run("sha256sum", "--quiet", "-c", "files.sha256", cwd=path)
    check.verify_config(path / ".config", arm)
    embedded = run("bash", LINUX / "scripts/extract-ikconfig", path / "bzImage", stdout=subprocess.PIPE)
    require(embedded.stdout == (path / ".config").read_bytes(), "embedded config")
    names = (path / "System.map").read_text()
    for symbol in ("ka12_control", "ka12_hook", "udf_reconfigure", "virtblk_probe", "virtio_pci_probe"):
        require(re.search(r" [tT] " + symbol + r"(?:\.[^ ]*)?$", names, re.M), symbol)
    return dict(kernel=digest(path / "bzImage"), config=digest(path / ".config"),
                map=digest(path / "System.map"), checkout=(path / "checkout").read_text().strip())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch", help="new dir inside team1, e.g. smoke01")
    p.add_argument("--prefix", default="u01")
    p.add_argument("--arms", nargs="+", choices=ARMS, default=ARMS)
    p.add_argument("--boots", type=int, choices=range(1, 21), default=20)
    p.add_argument("--check-only", action="store_true", help="check lab inputs without linking or starting guests")
    a = p.parse_args()
    require(all(re.fullmatch("[a-zA-Z0-9_-]{1,40}", x) for x in (a.batch, a.prefix)), "name")
    require(len(a.arms) == len(set(a.arms)), "duplicate arm")
    inputs()
    if a.check_only:
        for arm in a.arms:
            obj = S / (a.prefix + "-" + arm) / "obj/.config"
            if obj.is_file():
                check.verify_config(obj, arm)
                print(arm, "obj config ok")
        print("Preflight only, no guests")
        return
    try:
        inherited = os.path.samestat(os.fstat(9), LOCK.stat())
    except OSError:
        inherited = False
    lease = os.dup(9) if inherited else os.open(LOCK, os.O_RDONLY)
    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    builds = {arm: S / (a.prefix + "-" + arm) for arm in a.arms}
    images = {arm: image(path, arm) for arm, path in builds.items()}
    require(len({x["checkout"] for x in images.values()}) == 1, "mixed checkouts")
    require(len({x["kernel"] for x in images.values()}) == len(images), "reused image")
    dst = HERE / a.batch
    dst.mkdir()
    for src in (HERE / "run.py", HERE / "udfguest.py", HERE / "audit.json",
                T / "udf-init.c", T / "udf-check.py", T / "udf-diag.patch", T / "udf.patch"):
        shutil.copyfile(src, dst / src.name)
    run("gcc", "-static", "-pthread", "-O2", "-Wall", "-Wextra", "-Werror",
        dst / "udf-init.c", "-o", dst / "init")
    gen = next(iter(builds.values())) / "obj/usr/gen_init_cpio"
    listing = dst / "list"
    listing.write_text(f"dir /dev 755 0 0\nnod /dev/console 600 0 0 c 5 1\nfile /init {dst}/init 755 0 0\n")
    initrd = dst / "init.cpio"
    with initrd.open("xb") as target:
        run(gen, listing, stdout=target)
    stamp = str(time.time_ns())
    receipt = dict(stamp=stamp, images=images, boots=a.boots, inputs={str(x): digest(x)
                   for x in [MEDIA, gen, QEMU, BIOS, *dst.iterdir()]}, passed=[], complete=False)
    save(dst / "batch.json", receipt)
    for i in range(1, a.boots + 1):
        for arm, b in builds.items():
            key = f"{arm}-{stamp}-{i:03d}"
            out = dst / arm / key
            boot(out, b / "bzImage", initrd, 4, "udf.ka_diag=1 ka_udf_id=" + key,
                 ["KA_UDF_PASS id=" + key, "KA_GUEST_DONE"], 90, MEDIA)
            result = json.loads((out / "result.json").read_text())
            require(result["ok"] and result["exit"] == 0 and result["kernel"] == images[arm]["kernel"]
                    and result["media"] == receipt["inputs"][str(MEDIA)]
                    and result["initrd"] == receipt["inputs"][str(initrd)], key)
            report = check.verify(out / "serial.log", arm, key)
            save(out / "verified.json", report)
            receipt["passed"].append(key)
            save(dst / "batch.json", receipt)
    for arm, b in builds.items():
        with (dst / f"{arm}.jsonl").open("xb") as target:
            run(sys.executable, "-B", dst / "udf-check.py", "--arm", arm, "--boots", str(a.boots),
                "--config", b / ".config", *sorted((dst / arm).glob("*/serial.log")), stdout=target)
    receipt["complete"] = True
    save(dst / "batch.json", receipt)
    print("verified", len(receipt["passed"]), dst)


if __name__ == "__main__":
    main()
