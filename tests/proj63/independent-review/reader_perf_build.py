#!/usr/bin/env python3
"""Compare the actual native/off/on inputs and products of two separate builds."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tarfile

ARMS = ("native", "off", "on")
UPSTREAM_TAR_SHA = "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b"
KERNEL_FILES = ("include/linux/rwsem.h", "kernel/locking/rwsem.c",
                "kernel/locking/rwbase_rt.c", "kernel/sys.c")
PRODUCTS = (".config", "arch/x86/boot/bzImage", "initramfs.cpio")


def digest(path):
    result = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def expect(ok, message):
    if not ok:
        raise ValueError(message)


def upstream(archive):
    expect(digest(archive) == UPSTREAM_TAR_SHA, "unexpected upstream archive")
    wanted = {"linux-6.18/" + name: name for name in KERNEL_FILES}
    result = {}
    with tarfile.open(archive, mode="r|xz") as stream:
        for member in stream:
            if member.name in wanted:
                name = wanted[member.name]
                result[name] = sha256(stream.extractfile(member).read()).hexdigest()
                if len(result) == len(wanted):
                    break
    expect(set(result) == set(KERNEL_FILES), "incomplete upstream tree")
    return result


def inputs(lab, arm):
    b = lab / ("build-" + arm)
    src = (b / "source").resolve(strict=True)
    lock_dir = src / "kernel/locking"
    fixture, = [p for p in lock_dir.glob("*reader*perf*.c") if p.is_file()]
    obj = b / "kernel/locking" / (fixture.stem + ".o")
    undefined = subprocess.check_output(["nm", "-u", obj], text=True)
    functions = {line.split()[-1] for line in undefined.splitlines() if line.strip()}
    ordinary = {"down_read", "up_read", "down_write", "up_write"}
    expect(ordinary <= functions, f"{arm}: missing ordinary lock call in benchmark object")
    expect(not any("proj63_group" in f or "proj63_thread_rwlock" in f for f in functions),
           f"{arm}: measured object refers to a different lock API")
    result = {name: digest(src/name) for name in KERNEL_FILES}
    result.update({name: digest(b/name) for name in PRODUCTS})
    result["compiled fixture source"] = digest(fixture)
    result["compiled fixture object"] = digest(obj)
    return result


def main(args):
    official = args.formal.resolve()
    recheck = args.independent.resolve()
    expect(official != recheck, "use two builds")
    stock = upstream(args.archive)
    all_arms = {}
    for arm in ARMS:
        first = inputs(official, arm)
        second = inputs(recheck, arm)
        for name, value in first.items():
            print(f"{arm}\t{name}\t{value}\t{second[name]}")
        expect(first == second, f"{arm}: sources or products differ between builds")
        if arm == "native":
            expect(all(first[name] == h for name,h in stock.items()), "upstream native lock sources")
        all_arms[arm] = first
    expect(all(all_arms["off"][n] == all_arms["on"][n] for n in KERNEL_FILES),
           "different patched sources")
    for name in ("compiled fixture source", "initramfs.cpio"):
        expect(len({all_arms[a][name] for a in ARMS}) == 1, f"different {name} across arms")
    expect(len({all_arms[a]["arch/x86/boot/bzImage"] for a in ARMS}) == 3, "aliased kernels")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "formal", "independent"):
        p.add_argument("--" + name, type=Path, required=True)
    main(p.parse_args())
