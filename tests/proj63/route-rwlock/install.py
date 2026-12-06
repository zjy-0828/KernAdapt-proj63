#!/usr/bin/env python3
"""Install two disposable benchmark translation units from a frozen workload."""
import hashlib
import sys
from pathlib import Path

FIXTURE = "54e4e30d326fa31e30ae870053bc651b5dd9948da33678b9243c1587c10e3f5b"
DECLARE = """#ifndef DECLARE_RWSEM_READER_PI
#define DECLARE_RWSEM_READER_PI(name) DECLARE_RWSEM(name)
#endif
static DECLARE_RWSEM_READER_PI(sem);"""
CONFIG = '''pr_info("P63AP CONFIG %d %d\\n", IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI));'''
def replace(s,a,b,count=1):
    if s.count(a)!=count:
        raise RuntimeError("unexpected frozen source layout "+repr(a))
    return s.replace(a,b)
def prepare_fair_workers(s):
    # All five runnable spinning actors must exist before any of them can
    # occupy a CPU waiting for the last actor. Nothing after f->start changes.
    signature="static void launch(struct role *r, int id, int cpu, int fifo, int (*fn)(void *))"
    create=signature.replace("void launch", "struct task_struct *prepare_worker")
    s=replace(s,signature,create)
    s=replace(s,"wake_up_process(task);\n}", "return task;\n}\n\n"+signature+"\n{\n\twake_up_process(prepare_worker(r, id, cpu, fifo, fn));\n}")
    s=replace(s,"struct fair_case *f = &fair[num];","struct fair_case *f = &fair[num];\n\tstruct task_struct *workers[5];")
    s=replace(s,"launch(&fr[i],", "workers[i] = prepare_worker(&fr[i],")
    s=replace(s,"launch(&fw[i],", "workers[i + 2] = prepare_worker(&fw[i],")
    s=replace(s,"for (i = 0; i < 2; i++)\n\t\twait_for_completion(&fr[i].ready);","for (i = 0; i < ARRAY_SIZE(workers); i++)\n\t\twake_up_process(workers[i]);\n\tfor (i = 0; i < 2; i++)\n\t\twait_for_completion(&fr[i].ready);")
    return s

def generate(repo,typed):
    raw=(repo/"tests/proj63/auto-reader-perf-vm/fixture.c").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=FIXTURE:raise ValueError("changed workload")
    s=prepare_fair_workers(raw.decode())
    target="typed" if typed else "direct"
    s=replace(s,"#include <linux/rwsem.h>","#include <linux/proj63_thread_rwlock.h>" if typed else "#include <linux/spinlock.h>")
    s=replace(s,DECLARE,"static struct proj63_thread_rwlock sem;" if typed else "static DEFINE_RWLOCK(sem);")
    for a,b,n in (("down_read","read_lock",4),("up_read","read_unlock",3),("down_write","write_lock",3),("up_write","write_unlock",3)):
        s=replace(s,a+"(&sem);",("proj63_thread_" if typed else "")+b+"(&sem);",n)
    s=replace(s,"proj63.reader_perf=","proj63.rwlock_"+target+"_perf=")
    if typed:
        s=replace(s,"launch(&coordinator","proj63_thread_rwlock_init(&sem);\n\tlaunch(&coordinator")
    s=replace(s,CONFIG,'''pr_info("P63RL_FEATURES api=%s rwlock_pi=%d rwsem_pi=%d reader_pi=%d\\n",
        "'''+target+'''", IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
        IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI));
    pr_info("P63AP CONFIG %d %d\\n", '''+str(int(typed))+''', IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI));''')
    return s
def main(repo,src):
    k=src/"kernel/locking"
    for target in ("direct","typed"):
        code=generate(repo,target=="typed")
        name="proj63_rwlock_"+target+"_perf"
        p=k/(name+".c")
        if p.exists() and p.read_text()!=code:raise ValueError("existing TU differs "+str(p))
        p.write_text(code)
        mf=k/"Makefile";s=mf.read_text();line="obj-y += "+name+".o"
        if line not in s.splitlines():mf.write_text(s+"\n"+line+"\n")
        print(name,hashlib.sha256(code.encode()).hexdigest())
if __name__=="__main__":
    if len(sys.argv)!=3:raise SystemExit("usage: install.py REPO KERNEL_SOURCE")
    main(*(Path(p).resolve() for p in sys.argv[1:]))
