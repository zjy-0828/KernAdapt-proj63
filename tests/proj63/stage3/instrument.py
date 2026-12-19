#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Assemble disposable guest diagnostics from a verified F tree. AI-assisted."""
import argparse
import hashlib
from pathlib import Path
import subprocess

t = Path(__file__).resolve().parent
p = argparse.ArgumentParser()
p.add_argument("lab", type=Path)
p.add_argument("mode", choices=("baseline", "candidate", "clean"))
p.add_argument("fixtures", nargs="*")
a = p.parse_args()
src = a.lab / "linux/kernel/locking"
hashes = {line.split()[1]: line.split()[0] for line in
          (a.lab / "lock-files.sha256").read_text().splitlines()}
for name in ("rwsem.c", "Makefile"):
    path = src / name
    backup = a.lab / (name + ".F")
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    if hashlib.sha256(backup.read_bytes()).hexdigest() != hashes["kernel/locking/"+name]:
        raise ValueError(name)
    path.write_bytes(backup.read_bytes())
if a.mode != "baseline":
    subprocess.run(["patch", "--batch", "-p1", "--fuzz=0", "-i", str(t/"claim.patch")],
                   check=True, cwd=src.parent.parent)
s = (src / "rwsem.c").read_text()
mk = (src / "Makefile").read_text()

def once(anchor, replacement):
    global s
    if s.count(anchor) != 1:
        raise ValueError(anchor)
    s = s.replace(anchor, replacement)

if "late" in a.fixtures:
    start = "static void proj63_reader_acquired(struct rw_semaphore *sem)\n{"
    once(start, "extern void ka_late_hook(struct rw_semaphore *, int);\n" + start)
    once("\t/* Already counted under rwbase.", "\tka_late_hook(sem, 1);\n\t/* Already counted under rwbase.")
    x = "\tif (unlikely(atomic_read(&sem->rwbase.readers) >= 0))\n\t\treturn;\n"
    once(x, x+"\tka_late_hook(sem, 2);\n")
    x = "\t\tif (READ_ONCE(s->task) || !__rt_mutex_trylock(&s->guard))"
    once(x, "\t\tif (!i)\n\t\t\tka_late_hook(sem, 3);\n"+x)
    once("\t\ts->depth = 1;", "\t\tka_late_hook(sem, 4);\n\t\ts->depth = 1;")
    x = "\tfirst = proj63_second_reader_first(sem, state, &direct);"
    once(x, "\tka_late_hook(sem, 5);\n"+x)
    x = "\t\t__rt_mutex_unlock(g);\n\t}\n\treturn 0;\n}\n#define rwbase_drain"
    once(x, x.replace("\treturn 0;", "\tka_late_hook(sem, 6);\n\treturn 0;"))
if "cancel" in a.fixtures:
    x = "static bool proj63_reader_releasing(struct rw_semaphore *sem, bool *published)\n{"
    once(x, "extern void ka_cancel_probe(struct rw_semaphore *, int);\n"+x)
    x = "\t\tpreempt_disable();\n\t\tWRITE_ONCE(s->task, NULL);"
    once(x,x.replace("WRITE_ONCE", "ka_cancel_probe(sem, 1);\n\t\tWRITE_ONCE"))
    x = "\t\tif (proj63_publish_before_wake(sem, &s->guard))\n\t\t\t*published = true;\n\t\telse\n\t\t\trt_mutex_slowunlock(&s->guard);"
    once(x, """		if (proj63_publish_before_wake(sem, &s->guard)) {
			*published = true;
			ka_cancel_probe(sem, 3);
		} else {
			rt_mutex_slowunlock(&s->guard);
			ka_cancel_probe(sem, 2);
		}""")
    once("\tif (restore_preemption)\n\t\tpreempt_enable();",
         "\tif (restore_preemption) {\n\t\tka_cancel_probe(sem, 0);\n\t\tpreempt_enable();\n\t}")
for f in a.fixtures:
    path = t / (f + ".c")
    if not path.exists():
        path = t.parent / "latency16" / (f + ".c")
    (src / ("ka3_" + f + ".c")).write_bytes(path.read_bytes())
    mk += "\nobj-y += ka3_" + f + ".o\n"
if a.mode == "candidate":
    mk += "CFLAGS_ka3_late.o += -DKA_CLAIM_CHECK\n"
(src / "rwsem.c").write_text(s)
(src / "Makefile").write_text(mk)
