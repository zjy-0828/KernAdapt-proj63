#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build-free sparse check and preparation of disposable Linux 6.18 diagnostics."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = Path(os.getenv("KA15_REPO", Path.cwd())).resolve()
if not (ROOT / "kernel/patches/p0-1215/preimage.sha256").is_file():
    ROOT = HERE.parents[1] / "repo"
STAGE = ROOT / "tests/proj63/stage3"
ARCHIVE = "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b"
CONFIG = "a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb"
FIXTURE = "kernel/locking/ka15.c"
BASE = "patches/proj63/"
PATCHES = (
    (BASE+"ordinary-rwsem-pi.patch", "3b8a5e1f1034f266e92446195384919a7e722e7e558a40f2318b2d92b358a92c"),
    (BASE+"thread-rwlock-pi.patch", "72ebfdc0c6cc1eb09e6d5f75a9bce3f3a23a9bddebf7dc900197a26fed34d0af"),
    (BASE+"rwlock-opt/writer-gate.patch", "a063157812674eeaf31dd0257e6413089c11cc1a018aee9c58927ac1feee86a3"),
    (BASE+"rwsem-reader-pi.patch", "738db1986387034cf4c35fb0a6984c3c6ada225804a1f57fd551bbd5d9b120c6"),
    (BASE+"rwsem-reader-fast.patch", "fbce965445d342cf2413adc12aa11063a7410ee346f2b3f66c4fdf9c27f2436b"),
    ("tests/proj63/auto-reader-compat/r3-writer-context.patch",
     "9a3188a46f05626d12c35f0994f4ca7e5d6f6c0ad9c230b2757623e5dbeb487a"),
    (BASE+"rwsem-writer-progress.patch", "2fc30719cc8cd3f563bd85671f233e5bb76824ea66b9e69237cf328041c53d40"),
    (BASE+"thread-rwlock-observe.patch", "f5e30a14988776d641ed6b789a3aee0d80d858f493a392e650c195e9b63e1a7d"),
)
ARMS = {"base": 2, "gate": 3, "progress": 7, "observe": 8, "rt": 0}
PROGRESS = ("progress", "observe")
LEGACY = ("base", "rt")


def require(value, text):
    if not value:
        raise ValueError(text)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for b in iter(lambda: stream.read(1048576), b""):
            h.update(b)
    return h.hexdigest()


def original(tree):
    manifest = ROOT / "kernel/patches/p0-1215/preimage.sha256"
    require(digest(manifest) == "ad2df5289f3817b048459c96a6b5f901a6cc92dba60deee2f8bef97a52deb596",
            "Linux source pins")
    files = {name: h for h, name in (line.split() for line in manifest.read_text().splitlines())}
    for filename, h in files.items():
        f = tree/filename
        require(not f.is_symlink() and digest(f) == h, f)
    return files


def snapshot(path):
    return {p.relative_to(path).as_posix(): digest(p) for p in sorted(path.rglob("*")) if p.is_file()}


def patch(tree, sequence, reverse=False):
    for name, h in (reversed(sequence) if reverse else sequence):
        data = (ROOT/name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == h, name)
        command = ["patch", "--no-backup-if-mismatch", "--batch", "--fuzz=0", "-p1"]
        command += ["-R", "-E", "--force"] if reverse else ["--forward"]
        proc = subprocess.run(command, input=data, cwd=tree, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, LC_ALL="C"))
        require(proc.returncode == 0 and b"with fuzz" not in proc.stdout,
                f"{name} reverse={reverse} {proc.stdout.decode(errors='replace')}")


def once(text, anchor, replacement):
    require(text.count(anchor) == 1, f"ambiguous hook {anchor!r}")
    return text.replace(anchor, replacement)


def instrument(tree, arm):
    folder = tree/"kernel/locking"
    path = folder/"rwbase_rt.c"
    text = path.read_text()
    start = text.index("static void __sched __rwbase_read_unlock(")
    end = text.index("static __always_inline void rwbase_read_unlock", start)
    body = text[start:end]
    lock = "\traw_spin_lock_irq(&rtm->wait_lock);"
    body = once(body, lock, "\tka15_probe(rwb, 1, NULL);\n" + lock)
    wake = "\tif (owner)\n\t\trt_mutex_wake_q_add_task(&wqh, owner, state);"
    body = once(body, wake, "\tka15_probe(rwb, 2, owner);\n" + wake)
    if arm in PROGRESS:
        skip = "\tif (atomic_read(&rwb->readers) != 0) {\n"
        body = once(body, skip, skip + "\t\tka15_probe(rwb, 3, NULL);\n")
    declaration = "extern void ka15_probe(struct rwbase_rt *, int, struct task_struct *);\n"
    text = text[:start] + declaration + body + text[end:]
    if arm not in LEGACY:
        anchor = ("\tif (rwbase_take_empty(rwb))" if arm in PROGRESS else
                  "\tif (private_fast && atomic_cmpxchg_acquire(&rwb->readers, READER_BIAS,\n"
                  "\t\t\t\t\t\t   WRITER_BIAS) == READER_BIAS)")
        text = once(text, anchor + "\n\t\treturn 0;",
                    anchor + " {\n\t\tka15_probe(rwb, 4, NULL);\n\t\treturn 0;\n\t}")
    path.write_text(text)
    if arm in PROGRESS:
        path = folder/"rwsem.c"
        text = path.read_text()
        anchor = "static int proj63_grant_readers("
        text = once(text, anchor, declaration+anchor)
        anchor = "\t\tr->granted = true;"
        text = once(text, anchor, anchor + "\n\t\tka15_probe(rwb, 5, r->task);")
        path.write_text(text)
    (folder/"ka15_arm.h").write_text(
        "/* SPDX-License-Identifier: GPL-2.0-only */\n"
        f'#define KA15_ARM "{arm}"\n#define KA15_FAST {int(arm not in LEGACY)}\n'
        f'#define KA15_LEGACY {int(arm in LEGACY)}\n')
    shutil.copyfile(HERE/"ka15.c", tree/FIXTURE)
    with (folder/"Makefile").open("a") as fd:
        fd.write("\nobj-y += ka15.o\n")


def prepare(tree, arm, output, scratch):
    """Only output, when specified, receives a copy. Never patch tree itself."""
    pre = original(tree)
    sequence = PATCHES[:ARMS[arm]]
    with tempfile.TemporaryDirectory(dir=scratch, prefix="source-check-") as temp:
        wd = Path(temp)
        for name in pre:
            (wd/name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(tree/name, wd/name)
        patch(wd, sequence)
        functional = snapshot(wd)
        patch(wd, sequence, reverse=True)
        require(snapshot(wd) == pre, "reverse did not restore all 17 inputs")
        patch(wd, sequence)
        require(snapshot(wd) == functional, "patch replay")
        instrument(wd, arm)
        diagnostic = snapshot(wd)
        if output is not None:
            for name in diagnostic:
                if diagnostic[name] == pre.get(name):
                    continue
                target = output/name
                require((name in pre and digest(target) == pre[name]) or
                        (name not in pre and not target.exists()), target)
                shutil.copyfile(wd/name, target)
        return dict(arm=arm, patches=dict(sequence), preimage=pre, reverse_ok=True,
                    functional=functional, diagnostic=diagnostic)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("tree", type=Path, help="pristine directory with the 17 pinned Linux files")
    args = cli.parse_args()
    print(json.dumps({arm: prepare(args.tree, arm, None, HERE) for arm in ARMS},
                     indent=2, sort_keys=True))

