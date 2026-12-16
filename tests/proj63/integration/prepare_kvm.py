"""Verify opt-in fixtures on private copies of 17 inputs. Never build or boot."""
import argparse
import difflib
import io
import json
import os
import runpy
import subprocess
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = runpy.run_path(str(HERE / "source.py"))
ROOT = SOURCE["ROOT"]
STORE = ROOT / "evidence/proj63/2026-12-16-kvm"
RESEARCH = "3a0f1609450d7b033db0356f2d7e389f3633b54061723f058fd3d631e7381811"
INDEX = "07e60ff703f054ec464708d7fb450f5c30c1ff8c42a58df7566fb945dd347572"
read_file, expect, sha = (SOURCE[k] for k in ("read_file", "expect", "sha"))


def apply(wd, patch):
    env = dict(os.environ, LC_ALL="C")
    for name in ("POSIXLY_CORRECT", "PATCH_VERSION_CONTROL", "VERSION_CONTROL"):
        env.pop(name, None)
    result = subprocess.run(["patch", "--binary", "--batch", "--forward", "--fuzz=0",
                             "--no-backup-if-mismatch", "-p1"], cwd=wd, env=env, timeout=30,
                            input=patch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    expect(result.returncode == 0, result.stdout.decode(errors="replace"))


def seed(wd, base):
    for path, data in base.items():
        (wd / path).parent.mkdir(parents=True, exist_ok=True)
        (wd / path).write_bytes(data)


def prepare(name, case, base, patches, kit):
    with tempfile.TemporaryDirectory(prefix="p63-witness-") as tmp:
        wd = Path(tmp)
        seed(wd, base)
        family = case["family"]
        if family == "lp2":
            initial, extras = patches[:2], ["parity", "lp1", "lp2"]
        elif family == "v5":
            initial, extras = [], ["typed"]
        else:
            initial, extras = patches, ["bank", "retire", "ao1", "rpf1", "gcc11"]
            if family == "v2":
                extras.append("v2")
        for patch in initial:
            apply(wd, patch)
        for key in extras:
            apply(wd, kit.read(key + ".patch"))
        # The sequential typed fixture used the original UTS semaphore.
        if family == "v5":
            (wd / "kernel/sys.c").write_bytes(base["kernel/sys.c"])
        dest = wd / case["destination"]
        fixture = ROOT / case["fixture"]
        if name == "focused":
            apply(wd, fixture.read_bytes())
        else:
            dest.write_bytes(read_file(fixture, case["files"][case["destination"]]))
            if family != "lp2":
                with (dest.parent / "Makefile").open("ab") as out:
                    prefix = b"" if name in ("typed", "overlap", "reader") else b"\n"
                    out.write(prefix + f"obj-y += {dest.stem}.o\n".encode())
        actual = SOURCE["snapshot"](wd)
        changed = [k for k in set(actual) | set(case["files"]) if actual.get(k) != case["files"].get(k)]
        expect(not changed, f"{name}: staged source mismatch {changed}")
        # Only export after the flattened, single-use diff reproduces every scoped file.
        diff = []
        for path in sorted(actual):
            before = base.get(path, b"")
            after = (wd / path).read_bytes()
            src = "a/" + path if path in base else "/dev/null"
            diff.extend(difflib.diff_bytes(difflib.unified_diff, before.splitlines(True),
                                           after.splitlines(True), src.encode(), ("b/" + path).encode()))
    patch = b"".join(diff)
    with tempfile.TemporaryDirectory(prefix="p63-roundtrip-") as tmp:
        seed(Path(tmp), base)
        apply(Path(tmp), patch)
        expect(SOURCE["snapshot"](Path(tmp)) == actual, f"{name}: flattened diff")
    return patch


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--tree", required=True, type=Path, help="pristine Linux 6.18, read only")
    parser.add_argument("--research", required=True, type=Path, help="pinned separate fixture-inputs.zip")
    parser.add_argument("--case", help="export one case instead of checking all")
    parser.add_argument("--out", type=Path, help="new export directory, outside source trees")
    args = parser.parse_args()
    if (args.case is None) != (args.out is None):
        parser.error("supply --case and --out together")
    if args.out:
        path = args.out.resolve()
        expect(not path.exists() and not args.out.is_symlink() and
               all(not path.is_relative_to(d.resolve()) for d in (args.tree, ROOT)),
               "use a fresh external output directory")
    patches, pre, _ = SOURCE["audit"]()
    base = SOURCE["inputs"](None, args.tree, pre)
    index = json.loads(read_file(STORE / "index.json", INDEX))
    with zipfile.ZipFile(io.BytesIO(read_file(args.research, RESEARCH))) as kit, \
            zipfile.ZipFile(io.BytesIO(read_file(STORE / "boots.zip", index["archive"]))) as boots:
        cases = json.loads(kit.read("profiles.json"))
        if args.case is not None and args.case not in cases:
            parser.error("choose from " + ", ".join(cases))
        for name in ([args.case] if args.case else cases):
            case = cases[name]
            patch = prepare(name, case, base, list(patches.values()), kit)
            rec = index["boots"][name]
            config = boots.read("config/" + rec["config"] + ".config")
            expect(sha(config) == rec["config"], "config mismatch")
            selector = next(s for s in rec["append"].split() if s.startswith("proj63."))
            print(name, case["family"], selector, "source match", len(case["files"]))
            if args.out:
                path.mkdir(mode=0o700)
                (path / "fixture.patch").write_bytes(patch)
                (path / "effective.config").write_bytes(config)
                (path / "expected.sha256").write_text("".join(
                    f"{v}  {k}\n" for k, v in sorted(case["files"].items())))
    print("Verified scoped source only. No kernel build or guest run.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired, zipfile.BadZipFile) as exc:
        raise SystemExit(f"REJECT: {exc}")
