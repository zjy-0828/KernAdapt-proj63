#!/usr/bin/env python3
"""Boot one isolated QEMU per sample, retaining every attempt and its command."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from analyze import analyze, write_json


def sha(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def image(lab, variant, out):
    build = lab / f"build-{variant}"
    config = build / ".config"
    kernel = build / "arch/x86/boot/bzImage"
    initrd = build / "initramfs.cpio"
    subprocess.run(["sha256sum", "-c", "image.sha256"], cwd=build, check=True)
    shutil.copyfile(config, out / f"{variant}.config")
    return dict(kernel=str(kernel), initrd=str(initrd), kernel_sha256=sha(kernel),
                initrd_sha256=sha(initrd), config_sha256=sha(config),
                source_id=(build / "proj63-source").read_text().strip())


def qemu_command(lab, accel):
    env = os.environ.copy()
    qemu = shutil.which("qemu-system-x86_64")
    firmware = []
    if not qemu:
        prefix = lab / "qemu/usr"
        qemu = str(prefix / "bin/qemu-system-x86_64")
        lib = str(prefix / "lib/x86_64-linux-gnu")
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [lib, env.get("LD_LIBRARY_PATH")]))
        env["QEMU_MODULE_DIR"] = str(prefix / "lib/x86_64-linux-gnu/qemu")
        firmware = ["-L", str(prefix / "share/qemu"),
                    "-bios", str(prefix / "share/seabios/bios-256k.bin")]
    version = subprocess.check_output([qemu, "--version"], env=env, text=True).splitlines()[0]
    args = [qemu, *firmware, "-machine", "pc", "-accel", accel,
            "-cpu", "max" if accel == "tcg" else "host", "-smp", "2,sockets=1,cores=2,threads=1",
            "-m", "384M", "-nodefaults", "-no-user-config", "-nic", "none",
            "-display", "none", "-monitor", "none", "-serial", "stdio", "-no-reboot"]
    return args, env, version


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="new directory for this run")
    p.add_argument("--pairs", type=int, default=5)
    p.add_argument("--timeout", type=int, default=60, help="host watchdog seconds per boot")
    p.add_argument("--accel", choices=["tcg", "kvm"], default="tcg")
    p.add_argument("--team", action="store_true",
                   help="compare patched ordinary mutex builds, reversing the order in even pairs")
    p.add_argument("--chain", action="store_true", help="also require two-lock handoff and cancellation")
    args = p.parse_args()
    if args.chain and not args.team:
        p.error("--chain requires --team")
    if min(args.pairs, args.timeout) < 1:
        p.error("pairs and timeout must be positive")
    lab, out = args.lab.resolve(), args.out.resolve()
    groups = [("baseline", "native"), ("baseline", "rtmutex")]
    if args.team:
        groups = [("off", "native"), ("on", "native")]
    common, env, version = qemu_command(lab, args.accel)
    out.mkdir(parents=True, exist_ok=False)
    images = {variant: image(lab, variant, out) for variant in dict.fromkeys(v for v, _ in groups)}
    if args.team:
        off = (out / "off.config").read_text().splitlines()
        on = (out / "on.config").read_text().splitlines()
        if (set(off) - set(on) != {"# CONFIG_PROJ63_MUTEX_PI is not set"} or
            set(on) - set(off) != {"CONFIG_PROJ63_MUTEX_PI=y"} or
            images["off"]["source_id"] != images["on"]["source_id"] or
            images["off"]["initrd_sha256"] != images["on"]["initrd_sha256"]):
            raise SystemExit("off/on must use the same sources, initrd and config except CONFIG_PROJ63_MUTEX_PI")
    manifest = dict(groups=groups, images=images, pairs=args.pairs, qemu=version, accel=args.accel,
                    chain_protocol=int(args.chain), pair_order="alternating" if args.team else "fixed",
                    watchdog_seconds=args.timeout, utc_start=datetime.now(timezone.utc).isoformat())
    write_json(out / "run.json", manifest)
    for pair in range(1, args.pairs + 1):
        pair_groups = reversed(groups) if args.team and pair % 2 == 0 else groups
        for variant, mode in pair_groups:
            group = mode if variant == "baseline" else variant
            stem = f"{pair:02d}-{group}"
            paths = images[variant]
            cmdline = (f"console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic "
                       f"nokaslr proj63.lock={mode}")
            if args.chain:
                cmdline += " proj63.chain=1"
            cmd = [*common, "-kernel", paths["kernel"], "-initrd", paths["initrd"], "-append", cmdline]
            meta = dict(pair=pair, group=group, variant=variant, mode=mode, command=cmd,
                        start_utc=datetime.now(timezone.utc).isoformat(), status="running")
            metadata = out / f"{stem}.json"
            write_json(metadata, meta)
            print(f"boot {stem}", flush=True)
            start = time.monotonic()
            with (out / f"{stem}.serial.txt").open("wb") as serial:
                try:
                    proc = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=serial,
                                          stderr=subprocess.STDOUT, timeout=args.timeout)
                    meta.update(status="exited", returncode=proc.returncode)
                except subprocess.TimeoutExpired:
                    meta.update(status="watchdog", returncode=None)
                except OSError as exc:
                    meta.update(status="launch_failed", error=str(exc), returncode=None)
            meta["elapsed_s"] = round(time.monotonic() - start, 3)
            meta["serial_sha256"] = sha(out / f"{stem}.serial.txt")
            write_json(metadata, meta)
    return analyze(out)


if __name__ == "__main__":
    sys.exit(main())
