#!/usr/bin/env python3
"""Apply identical diagnostic-only hooks to a private copy of the old/new sources."""
from pathlib import Path
import sys
here = Path(__file__).resolve().parent
tree = Path(sys.argv[1])
def edit(path, changes):
    p = tree / path
    src = p.read_text()
    for old, new in changes:
        if src.count(old) != 1:
            raise ValueError(f"{path}: expected one match for {old!r}")
        src = src.replace(old, new)
    p.write_text(src)
(tree/"include/linux/p63_sched_probe.h").write_bytes((here/"probe.h").read_bytes())
inc='#include <linux/p63_sched_probe.h>\n'
edit('kernel/sched/core.c', [
    ('#include "sched.h"', inc+'#include "sched.h"'),
    ('\ttrace_sched_wakeup(p);','\tp63diag(\'W\', p, 0);\n\ttrace_sched_wakeup(p);'),
    ('\t\ttrace_sched_switch(preempt, prev, next, prev_state);',
     "\t\tp63diag((preempt || !prev_state) ? 'P' : 'O', prev, prev_state);\n"
     "\t\tp63diag('I', next, 0);\n\t\ttrace_sched_switch(preempt, prev, next, prev_state);")])
edit('kernel/locking/rtmutex.c', [
    ('#include <linux/sched.h>', inc+'#include <linux/sched.h>'),
    ('\tbool res = true;\n\n\trcu_read_lock();','\tbool res = true, spun = false;\n\n\tp63diag(\'S\', current, 0);\n\trcu_read_lock();'),
    ('\t\tcpu_relax();\n\t}\n\trcu_read_unlock();\n\treturn res;',
     '\t\tspun = true;\n\t\tcpu_relax();\n\t}\n\trcu_read_unlock();\n\tp63diag(\'s\', current, spun);\n\treturn res;')])
edit('kernel/locking/qrwlock.c',[
    ('#include <linux/smp.h>',inc+'#include <linux/smp.h>'),
    ('\ttrace_contention_begin(lock, LCB_F_SPIN | LCB_F_WRITE);',
     "\tp63diag('Q', current, 0);\n\ttrace_contention_begin(lock, LCB_F_SPIN | LCB_F_WRITE);"),
    ('\tatomic_or(_QW_WAITING, &lock->cnts);',
     "\tp63diag('D', current, 0);\n\tatomic_or(_QW_WAITING, &lock->cnts);"),
    ('\n}\nEXPORT_SYMBOL(queued_write_lock_slowpath);',
     "\n\tp63diag('q', current, 0);\n}\nEXPORT_SYMBOL(queued_write_lock_slowpath);")])
edit('kernel/locking/proj63_perf_fixture.c', [
    ('static u32 work(', (here/'records.inc').read_text()+'\nstatic u32 work('),
    ('\tfor (kind = MUTEX; kind < KINDS; kind++) {', '\tWRITE_ONCE(p63diag_high, current);\n\tfor (kind = MUTEX; kind < KINDS; kind++) {'),
    ('\t\t\ts->start = ktime_get_ns();','\t\t\ts->start = ktime_get_ns();\n\t\t\tif (kind == RWLOCK && i >= 0)\n\t\t\t\tsmp_store_release(&diag_active, &diag_samples[i]);'),
    ('\t\t\ts->wait = ktime_get_ns() - s->start;', '\t\t\ts->wait = ktime_get_ns() - s->start;\n\t\t\tif (kind == RWLOCK && i >= 0)\n\t\t\t\tsmp_store_release(&diag_active, NULL);'),
    ('\tcomplete(&finished);', '\tWRITE_ONCE(p63diag_high, NULL);\n\tcomplete(&finished);'),
    ('\tpr_info("P63P done', '\tdump_diag();\n\tpr_info("P63P done')])
