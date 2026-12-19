#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""KernAdapt stage3, independent offline source replay. AI assisted.
No kernel build or guest. Use a scratch subdirectory only in the review folder.
Reads original patch bytes from the frozen Git commit, not the current checkout.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

REV = "3bb97c39578cfba1c37c04f6898d26776f151a53"
SOURCE_SHA = "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b"
PAST = "kernel/locking/rwlock"
P0 = "kernel/patches/p0-1215"
F = "kernel/patches/latency16"
STAGE = "tests/proj63/stage3"
EXTRA = ["claim.patch", "signal.patch", "udf.patch"]
BASE = "evidence/proj63/2026-12-15-p0/build"
SELECTED = "evidence/proj63/2026-12-16-latency/checks/selected-core.json"
BACKUPS = {"kernel/Kconfig.locks.orig", "kernel/locking/rwsem.c.orig",
           "kernel/locking/rwbase_rt.c.orig"}


def need(value, label):
    if not value:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def table(raw):
    rows = [s.split() for s in raw.decode().splitlines()]
    result = {path: h for h, path in rows}
    need(len(result) == len(rows) and
         all(re.fullmatch(r"[0-9a-f]{64}", h) for h in result.values()), "manifest")
    return result


def state(path):
    return {str(p.relative_to(path)): file_hash(p) for p in sorted(path.rglob("*")) if p.is_file()}


def subset(actual, expected, label):
    mismatch = [n for n, h in expected.items() if actual.get(n) != h]
    need(not mismatch, f"{label}: {mismatch}")


def changes(raw):
    entries = re.findall(rb"^\+\+\+ b/(\S+)", raw, flags=re.M)
    names = [p.decode() for p in entries]
    need(bool(names), "empty patch")
    return names


def mentions(raw):
    return [p for p in changes(raw) if p.endswith((".orig", ".rej"))]


def check_style(raw, tree):
    cmd = ["perl", "scripts/checkpatch.pl", "--no-tree", "--strict",
           "--no-signoff", "--show-types", "--patch", "-"]
    proc = subprocess.run(cmd, input=raw, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, cwd=tree, env={**os.environ, "LC_ALL": "C"})
    out = proc.stdout.decode(errors="replace")
    match = re.search(r"total: (\d+) errors, (\d+) warnings, (\d+) checks, (\d+) lines checked", out)
    need(match and proc.returncode in (0, 1), "checkpatch: " + out[-500:])
    results = dict(zip(("errors", "warnings", "checks", "lines"), map(int, match.groups())))
    diags = re.findall(r"^(ERROR|WARNING|CHECK):([A-Z0-9_]+):", out, re.M)
    results["by_type"] = dict(collections.Counter(f"{s}:{c}" for s, c in diags))
    need(sum(results[k] for k in ("errors", "warnings", "checks")) == len(diags), "style count")
    return results


def run(root, archive, scratch):
    repo, prep, candidate = root / "repo", root / "prepare03", root / "candidate"
    def git(name):
        return subprocess.check_output(["git", "-C", str(repo), "show", REV + ":" + name])

    need((prep / "checkout").read_text().strip() == REV and
         (prep / "worktree").read_bytes() == b"", "prepare revision")
    source_sha = file_hash(archive)
    v5 = json.loads(git(f"{PAST}/postimage.json"))
    old = git(f"{PAST}/linux-6.18-v5.patch")
    need(source_sha == SOURCE_SHA == v5["archive_sha256"] and digest(old) == v5["patch_sha256"],
         "upstream or V5 identity")
    original = table(git(f"{BASE}/preimage.sha256"))
    p0 = table(git(f"{P0}/postimage.sha256"))
    pins = table(git(f"{P0}/patches.sha256"))
    selected = json.loads(git(SELECTED))
    series = git(f"{F}/series").decode().splitlines()
    need(len(pins) == 5 and len(original) == 17 and len(p0) == 28 and
         series == list(selected["patches"]) and len(series) == 24, "series")
    patches = {name: git(("patches/proj63/" if i < 2 else P0 + "/") + name)
               for i, name in enumerate(pins)}
    patches.update({name: git(f"{F}/{name}") for name in series})
    need({p: digest(raw) for p, raw in patches.items()} == {**pins, **selected["patches"]},
         "P0 or F patch bytes")
    additions = {p: git(f"{STAGE}/{p}") for p in EXTRA}
    logged = table((prep / "patches").read_bytes())
    need(len(logged) == 3 and {Path(k).name: v for k, v in logged.items()} ==
         {p: digest(raw) for p, raw in additions.items()}, "incremental patch identity")
    for name, raw in additions.items():
        need((repo / STAGE / name).read_bytes() == raw, name + " checkout drift")
    patches.update(additions)
    cleaned = patches["linux-6.18-v5-clean.patch"]
    hunks = re.split(rb"(?m)(?=^diff -urN )", old)[1:]
    need(len(hunks) == 18 and set(mentions(old)) == BACKUPS and
         b"".join(h for h in hunks if not mentions(h)) == cleaned, "V5 retained blocks")
    need(len(patches) == 32 and not any(mentions(raw) for raw in patches.values()), "backup targets")
    delta = {p for raw in additions.values() for p in changes(raw)}
    before = table((prep / "before").read_bytes())
    after = table((prep / "after").read_bytes())
    need(set(before) == set(after) == delta and len(delta) == 6 and
         all(after[n] != before[n] for n in delta), "stage3 paths")
    extra = {p: before[p] for p in delta if p.startswith("fs/udf/")}
    need(len(extra) == 4, "UDF")
    base = {**original, **extra}
    tree = scratch / "sparse"
    tree.mkdir()
    # Never unpack the tarball wholesale. Only read regular files with these exact names.
    wanted = {"linux-6.18/" + n: n for n in base}
    with tarfile.open(archive, mode="r|xz") as tar:
        for member in tar:
            if member.name in wanted:
                need(member.isfile(), "upstream member")
                dst = tree / wanted.pop(member.name)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(tar.extractfile(member).read())
                if not wanted:
                    break
    need(state(tree) == base, "upstream preimage")
    offsets = {}
    def apply(name, raw, reverse=False):
        cmd = ["patch", "-p1", "--batch", "--fuzz=0", "--no-backup-if-mismatch",
               "--reverse" if reverse else "--forward"]
        cp = subprocess.run(cmd, cwd=tree, input=raw, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env={**os.environ, "LC_ALL": "C"})
        text = cp.stdout.decode(errors="replace")
        need(not cp.returncode and not re.search("fuzz|skipping|FAILED|Assuming|Reversed", text),
             f"{name}: {text}")
        hits = re.findall(r"^Hunk.*offset.*", text, re.M)
        if hits:
            offsets[("-" if reverse else "+") + name] = hits

    apply("V5", old)
    h = state(tree)
    need(h == {**base, **v5["files"]}, "historical V5 18")
    added = sum(x.startswith(b"+") and not x.startswith(b"+++ ") for x in old.splitlines())
    removed = sum(len((tree / n).read_bytes().splitlines()) for n in BACKUPS)
    apply("V5", old, True)
    need(state(tree) == base, "historical V5 reverse")
    clean15 = {p: h for p, h in v5["files"].items() if p not in BACKUPS}
    apply("clean-only", cleaned)
    need(len(clean15) == 15 and state(tree) == {**base, **clean15}, "clean 15")
    apply("clean-only", cleaned, True)
    need(state(tree) == base, "clean 15 reverse")

    checkpoints = [base]
    for i, (name, raw) in enumerate(patches.items(), 1):
        apply(name, raw)
        snap = state(tree)
        need(not any(p.endswith((".orig", ".rej")) for p in snap), name)
        if i == 5:
            need(snap == {**p0, **extra}, "P0")
        if i == 29:
            f = {**p0, **selected["output"]}
            need(snap == {**f, **extra} and table((candidate / "lock-files.sha256").read_bytes())
                 == f, "F")
            subset(snap, before, "prepare before")
        checkpoints.append(snap)
    need(snap == {**f, **after} and table((candidate / "functional.sha256").read_bytes()) == after,
         "candidate postimage")
    # The shared tree is used for multiple suites. Its Makefile can contain other test objects.
    real = {p: file_hash((candidate / "Makefile.F") if p == "kernel/locking/Makefile"
                         else (candidate / "linux" / p)) for p in snap}
    subset(real, snap, "shared source drift (avoid concurrent UDF instrumentation)")
    for i, (name, raw) in reversed(list(enumerate(patches.items()))):
        apply(name, raw, True)
        need(state(tree) == checkpoints[i], f"{name} full reverse mismatch")
    styles = {p: check_style(raw, candidate / "linux") for p, raw in patches.items()}
    return dict(revision=REV, archive=source_sha, v5=dict(sha256=digest(old), added=added,
                backup_lines=removed, excluded=sorted(BACKUPS), verified=18, retained=clean15),
                order=[dict(patch=p, sha256=digest(raw), changed=changes(raw))
                       for p, raw in patches.items()], offsets=offsets,
                forward_reverse=32, postimage=snap,
                reviewed_source="candidate/linux + candidate/Makefile.F, excludes test objects",
                style_flags="--no-tree --strict --no-signoff --show-types --patch",
                style=styles, style_total={key: sum(r[key] for r in styles.values())
                                          for key in ("errors", "warnings", "checks")})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--archive", type=Path, default=Path.home() / "proj63-runtime/cache/linux-6.18.tar.xz")
    cli.add_argument("--scratch", type=Path, default=Path(__file__).resolve().parent)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scratch.resolve(), prefix="sparse-") as tmp:
        print(json.dumps(run(args.root.resolve(), args.archive.resolve(), Path(tmp)), indent=2))
