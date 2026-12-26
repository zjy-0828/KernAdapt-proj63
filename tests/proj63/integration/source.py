"""Check the five frozen P0 patches. Only the optional --linux/--tree modes run GNU patch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[3]
KIT = ROOT / "kernel/patches/p0-1215"
BASE = "2b35893a962987959c99762af96886c0fe455393"
ORIGINAL_MANIFEST = "6966ba6988d88921a106f2bf2264cd02196e39a2f84f2917f02ea81af4b466fb"
MANIFEST = "43a2a8f7742bdeba18decdb0b6b2bff587f9413b66f9bc68bef2e00f59fde570"
LINUX = "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b"


def expect(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_file(path, digest):
    expect(path.is_file() and not path.is_symlink(), f"missing/linked file: {path}")
    buf = path.read_bytes()
    expect(sha(buf) == digest, f"SHA-256 mismatch: {path}")
    return buf


def index(raw):
    pins = {}
    for line in raw.decode().splitlines():
        h, name = line.split("  ", 1)
        expect(re.fullmatch("[a-f0-9]{64}", h) and name not in pins
               and not Path(name).is_absolute() and ".." not in Path(name).parts, line)
        pins[name] = h
    return pins


def audit(root=ROOT, kit=KIT):
    data = read_file(kit / "SHA256SUMS", MANIFEST)
    # Only the scope note changed. Recreate the original manifest in memory
    # and require the exact digest used for the five-patch experiment.
    current = b"7f3717488f55c44ab70be644972c4f5c4bcb734770a2c765122f7ba2ffca622f  README.md"
    original = b"5fbb19cd634afd897e9ce3882e7a6eaf35634d6aa4a31239a9eb79cf19e98584  README.md"
    expect(data.count(current) == 1 and sha(data.replace(current, original)) == ORIGINAL_MANIFEST,
           "P0 inputs diverge from the tested kit")
    pins = index(data)
    for name, digest in pins.items():
        read_file(kit / name, digest)
    series = index((kit / "patches.sha256").read_bytes())
    expect(len(series) == 5, "expected five patches")
    patches = {}
    for i, (name, h) in enumerate(series.items()):
        parent = root / "kernel/patches/proj63" if i < 2 else kit
        patches[name] = read_file(parent / name, h)
    v5 = (root / "kernel/locking/rwlock/linux-6.18-v5.patch").read_bytes()
    chunks = re.split(rb"(?m)(?=^diff -urN )", v5)
    cleaned = b"".join(x for x in chunks if b".orig" not in x.split(b"\n", 1)[0])
    expect(cleaned == patches["linux-6.18-v5-clean.patch"], "unexpected V5 changes")
    pre, post = [index((kit / (s + "image.sha256")).read_bytes()) for s in ("pre", "post")]
    expect(len(pre) == 17 and len(post) == 28 and pre.keys() <= post.keys(), "source inventory")
    for lock in ("rwsem", "rwlock"):
        target = f"kernel/locking/proj63_{lock}_fixture.c"
        read_file(root / "tests/proj63" / (lock + "-vm") / "fixture.c", post[target])
    return patches, pre, post


def inputs(archive, tree, pre):
    if tree:
        return {name: read_file(tree / name, pin) for name, pin in pre.items()}
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        expect(digest.hexdigest() == LINUX, "wrong Linux 6.18 tarball")
        stream.seek(0)
        wanted = {"linux-6.18/" + k: k for k in pre}
        files = {}
        with tarfile.open(fileobj=stream, mode="r|xz") as tar:
            for member in tar:
                name = wanted.get(member.name)
                if not name:
                    continue
                expect(name not in files and member.isfile(), member.name)
                files[name] = tar.extractfile(member).read()
    expect({k: sha(v) for k, v in files.items()} == pre, "incomplete source or input mismatch")
    return files


def snapshot(directory):
    return {p.relative_to(directory).as_posix(): sha(p.read_bytes())
            for p in directory.rglob("*") if p.is_file()}


def roundtrip(files, patches, pre, post, program):
    # Rollback applies only to an expendable copy of the 17 inputs.
    expect({k: sha(v) for k, v in files.items()} == pre, "bad preimage")
    env = dict(os.environ, LC_ALL="C")
    for name in ("POSIXLY_CORRECT", "PATCH_VERSION_CONTROL", "VERSION_CONTROL"):
        env.pop(name, None)
    steps = []
    with tempfile.TemporaryDirectory(prefix="proj63-p0-") as tmp:
        wd = Path(tmp)
        for name, buf in files.items():
            (wd / name).parent.mkdir(parents=True, exist_ok=True)
            (wd / name).write_bytes(buf)
        for reverse, expected in ((False, post), (True, pre)):
            order = list(patches.items())
            if reverse:
                order.reverse()
            for name, buf in order:
                cmd = [program, "-p1", "--binary", "--batch", "--fuzz=0", "--no-backup-if-mismatch"]
                cmd += ["-R", "-E", "--force"] if reverse else ["-N"]
                r = subprocess.run(cmd, input=buf, cwd=wd, env=env, timeout=30,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                log = r.stdout.decode("utf-8", "replace")
                expect(r.returncode == 0 and "with fuzz" not in log,
                       f"{name} reverse={reverse} rc={r.returncode}\n{log}")
                steps.append(dict(name=name, reverse=reverse, exit=r.returncode, output=log.splitlines()))
            actual = snapshot(wd)
            expect(actual == expected, f"source mismatch reverse={reverse}: "
                   + str(sorted(k for k in actual.keys() | expected.keys()
                                if actual.get(k) != expected.get(k))))
    return steps


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    src = cli.add_mutually_exclusive_group()
    src.add_argument("--linux", type=Path, help="original linux-6.18.tar.xz")
    src.add_argument("--tree", type=Path, help="Linux 6.18 source root, only 17 pinned inputs read")
    cli.add_argument("--patch", default="patch", help="path to GNU patch")
    cli.add_argument("--receipt", type=Path, help="write a new receipt, never overwrite")
    args = cli.parse_args()
    patches, pre, post = audit()
    if not args.linux and not args.tree:
        if args.receipt:
            cli.error("receipt requires --linux or --tree")
        print("P0 inputs OK | 5 patch digests, V5 cleanup and both fixture identities | no staging")
        return
    files = inputs(args.linux, args.tree, pre)
    steps = roundtrip(files, patches, pre, post, args.patch)
    if args.receipt:
        version = subprocess.check_output([args.patch, "--version"], text=True).splitlines()[0]
        record = dict(base=BASE, kit=MANIFEST, linux_tar_sha256=LINUX if args.linux else None,
                      check="sparse-17-only", kernel_built=False, guests=0, patch=version,
                      series={k: sha(v) for k, v in patches.items()}, steps=steps,
                      postimage=post, restored=pre)
        with args.receipt.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(record, stream, indent=2)
            stream.write("\n")
    print("P0 sparse source OK | 17 inputs -> 5 patches -> 28 outputs -> reverse -> 17 originals | no build")


if __name__ == "__main__":
    main()
