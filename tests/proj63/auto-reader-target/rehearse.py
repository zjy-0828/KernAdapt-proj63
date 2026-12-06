#!/usr/bin/env python3
"""Run capture.sh inside each target kernel in a disposable x86_64 QEMU guest."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mutex-vm"))
from run import qemu_command

INIT = """#!/bin/busybox sh
set -eu
/bin/busybox --install -s /bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
arm=$(uname -r)
sh /capture /manifest "${arm##*-}" /record
tar -czf /record.tgz -C /record .
echo 0 > /proc/sys/kernel/printk
echo P63_CAPTURE_BEGIN
od -An -v -tx1 /record.tgz
echo P63_CAPTURE_END
poweroff -f
"""
FIELDS = {"arch", "arm", "boot-id", "finished-utc", "kernel.config",
          "kernel.log", "kernel.notes", "online", "release", "trigger"}


def main(args):
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    captured = out / "captured"
    captured.mkdir()
    lab = args.build.resolve()
    init = out / "init"
    init.write_text(INIT)
    manifest = lab / "manifest.tsv"
    initlist = out / "initramfs.list"
    recipe = (HERE.parent / "compat-fair-vm/initramfs.list").read_text()
    initlist.write_text(recipe.replace("placeholder", str(init))
                        + f"file /capture {HERE / 'capture.sh'} 0755 0 0\n"
                        + f"file /manifest {manifest} 0444 0 0\n")
    ramdisk = out / "initramfs.cpio"
    with ramdisk.open("xb") as target:
        subprocess.run([lab / "build-native/usr/gen_init_cpio", "-t", "0", initlist],
                       check=True, stdout=target)
    cmd, env, version = qemu_command(args.qemu_lab.resolve(), "tcg")
    cmd[cmd.index("-smp") + 1] = "4,sockets=1,cores=4,threads=1"
    append = ("console=ttyS0,115200 rdinit=/init loglevel=7 panic=1 oops=panic nokaslr "
              "proj63.auto_readers=1 proj63.reader_edges=1")
    for arm in ("native", "off", "on"):
        image = lab / ("build-" + arm) / "arch/x86/boot/bzImage"
        launch = [*cmd, "-kernel", str(image), "-initrd", str(ramdisk), "-append", append]
        log = out / f"{arm}.serial.txt"
        (out / f"{arm}.command.json").write_text(json.dumps(
            dict(version=version, command=launch, image_sha256=hashlib.sha256(image.read_bytes()).hexdigest()),
            indent=2) + "\n")
        with log.open("xb") as serial:
            subprocess.run(launch, env=env, stdin=subprocess.DEVNULL, stdout=serial,
                           stderr=subprocess.STDOUT, timeout=120, check=True)
        rows = log.read_bytes().replace(b"\r", b"").splitlines()
        first = rows.index(b"P63_CAPTURE_BEGIN")
        last = rows.index(b"P63_CAPTURE_END", first + 1)
        payload = bytes.fromhex(b" ".join(rows[first + 1:last]).decode("ascii"))
        folder = captured / arm
        folder.mkdir()
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            for member in archive:
                name = member.name.removeprefix("./")
                if member.isdir() and name in (".", ""):
                    continue
                if name not in FIELDS or not member.isfile():
                    raise ValueError(f"Unexpected guest member {name}")
                with (folder / name).open("xb") as out_file:
                    out_file.write(archive.extractfile(member).read())
        if {p.name for p in folder.iterdir()} != FIELDS:
            raise ValueError(f"{arm} incomplete capture")
    subprocess.run([sys.executable, HERE / "target.py", "verify", "--manifest", manifest,
                    "--runs", captured, "--edges"], check=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("build", "qemu-lab", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    main(p.parse_args())
