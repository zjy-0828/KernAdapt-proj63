#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare private diagnostic and policy branches from exactly press03-R."""
from pathlib import Path
from hashlib import sha256
from difflib import unified_diff
import sys

out, ref = map(Path, sys.argv[1:])
rw = (ref/"rwsem.c").read_text()
rb = (ref/"rwbase_rt.c").read_text()
fixture = (ref/"ka3_pressure.c").read_text()
assert sha256(rw.encode()).hexdigest() == "1d9b6ca7595bb3d8bbe75d46124e8d7531357c2e9a7e009d85da9dc7ed68953b"
assert sha256(rb.encode()).hexdigest() == "95814409616758bba3acf89fb04f3d1ade0fa1f3049af18ac94d5d1d1c327a8d"
assert sha256(fixture.encode()).hexdigest() == "0888a00b85a4632c34d32d275ef7b21ba4708f16246964c66bcfc4f8356280ec"

def change(text, src, dst):
    if text.count(src) != 1:
        raise ValueError(src)
    return text.replace(src,dst)

def delta(a,b,name):
    path = "kernel/locking/"+name
    return "".join(unified_diff(a.splitlines(True), b.splitlines(True), "a/"+path, "b/"+path))

def protect(text):
    end = "\treturn false;\n}\n\n/*\n * Each arriving writer"
    return change(text,end,"""\t/*
\t * On a cold hint, even the first arrival can lose the PI gate to
\t * later writers. Reserve during this attempt. The normal expiry,
\t * handoff and PI rules still apply, including on a raced hint.
\t */
\treturn !recent;
}

/*
 * Each arriving writer""")

hook = r"""
/* AI-assisted diagnostics only. One identified task writes its timestamps.
 * The gate wait_lock serializes reader credits. Print after the last join.
 */
struct ka23_sample {
	u64 begin, admission, gate, done;
	bool reserved, cold;
};
static struct ka23_sample ka23_cur, ka23_first, ka23_max;
static struct task_struct *ka23_w;
static struct rwbase_rt *ka23_r;
static u64 ka23_batches, ka23_give, ka23_take, ka23_expire, ka23_delay;
static u64 ka23_requests, ka23_reserved;

void ka23_arm(struct rw_semaphore *sem, struct task_struct *who);
void ka23_flush(int test);

void ka23_arm(struct rw_semaphore *sem, struct task_struct *who)
{
	ka23_batches = ka23_give = ka23_take = ka23_expire = ka23_delay = 0;
	ka23_requests = ka23_reserved = 0;
	memset(&ka23_max, 0, sizeof(ka23_max));
	WRITE_ONCE(ka23_r, &sem->rwbase);
	WRITE_ONCE(ka23_w, who);
}

static bool ka23_holder(struct rwbase_rt *r)
{
	return r == READ_ONCE(ka23_r) && current == READ_ONCE(ka23_w);
}

static void ka23_show(int test, const char *what, struct ka23_sample *v)
{
	pr_info("KA23PATH %d %s %d %d %llu %llu %llu %llu\n", test, what,
		v->reserved, v->cold, v->begin, v->admission, v->gate, v->done);
}

void ka23_flush(int test)
{
	WRITE_ONCE(ka23_w, NULL);
	WRITE_ONCE(ka23_r, NULL);
	pr_info("KA23FLOW %d %llu %llu %llu %llu %llu %llu %llu\n",
		test, ka23_requests, ka23_reserved, ka23_batches, ka23_give,
		ka23_take, ka23_expire, ka23_delay);
	ka23_show(test, "first", &ka23_first);
	ka23_show(test, "max", &ka23_max);
}

#define ka23_gate_mark(rwb) do { if (ka23_holder(rwb)) ka23_cur.gate = ktime_get_ns(); } while (0)
"""
# All actors stopped at the ready barrier. Flush before per-task retries.
ff = change(fixture, "static void pressure(int id)", """extern void ka23_arm(struct rw_semaphore *sem, struct task_struct *who);
extern void ka23_flush(int test);

static void pressure(int id)""")
ff = change(ff, "\tprimed(l->readers);", "\tprimed(l->readers);\n\tka23_arm(&subject, team[count - 1].task);")
ff = change(ff, "\tCHECK(drain >= end_ns && !atomic_read(&occupied));",
            "\tCHECK(drain >= end_ns && !atomic_read(&occupied));\n\tka23_flush(id);")
bb = change(rb, "\tif (rwbase_rtmutex_lock_state(rtm, state))\n\t\treturn -EINTR;",
            """\tif (rwbase_rtmutex_lock_state(rtm, state))
\t\treturn -EINTR;
#ifdef ka23_gate_mark
\tka23_gate_mark(rwb);
#endif""")

def instrument(text):
    at = "static struct proj63_rwsem_progress *proj63_progress(struct rwbase_rt *rwb)"
    text = change(text,at,hook+"\n"+at)
    text = change(text, "\tif (recent && last < prio)", """\tif (current == READ_ONCE(ka23_w) &&
\t    p == proj63_progress(READ_ONCE(ka23_r)))
\t\tka23_cur.cold = !recent;
\tif (recent && last < prio)""")
    text = change(text,"\tif (proj63_defer_once(rwb, p, bias))\n\t\treturn 0;",
                  """\tif (proj63_defer_once(rwb, p, bias)) {
\t\tif (rwb == READ_ONCE(ka23_r))
\t\t\tka23_delay++;
\t\treturn 0;
\t}""")
    text = change(text,"\treturn n;\n}\n\n/* A grantee",
                  """\tif (n && rwb == READ_ONCE(ka23_r)) {
\t\tka23_give += n;
\t\tka23_batches++;
\t}
\treturn n;
}

/* A grantee""")
    text = change(text,"\t\tatomic_sub(expired, &rwb->readers);",
                  "\t\tatomic_sub(expired, &rwb->readers);\n\t\tif (rwb == READ_ONCE(ka23_r))\n\t\t\tka23_expire += expired;")
    text = change(text,"\tlist_del_init(&reader.entry);",
                  "\tif (reader.granted && &sem->rwbase == READ_ONCE(ka23_r))\n\t\tka23_take++;\n\tlist_del_init(&reader.entry);")
    text = change(text, "\tstruct rt_mutex_base *slot = proj63_writer_enter(sem);",
                  """\tstruct rt_mutex_base *slot;
\tbool watch = ka23_holder(&sem->rwbase);

\tif (watch) {
\t\tmemset(&ka23_cur, 0, sizeof(ka23_cur));
\t\tka23_cur.begin = ktime_get_ns();
\t}
\tslot = proj63_writer_enter(sem);
\tif (watch) {
\t\tka23_cur.admission = ktime_get_ns();
\t\tka23_cur.reserved = !!slot;
\t}""")
    return change(text, "\tif (slot) {\n\t\tatomic64_set_release(proj63_expiry",
                  """\tif (watch) {
\t\tka23_cur.done = ktime_get_ns();
\t\tka23_reserved += !!slot;
\t\tif (!ka23_requests++)
\t\t\tka23_first = ka23_cur;
\t\tif (ka23_cur.done - ka23_cur.begin > ka23_max.done - ka23_max.begin)
\t\t\tka23_max = ka23_cur;
\t}
\tif (slot) {
\t\tatomic64_set_release(proj63_expiry""")

for n in ("P","Rd","Pd"):
    d = out/n
    d.mkdir(parents=True,exist_ok=False)
    ww = protect(rw) if n.startswith("P") else rw
    a,b,c = (instrument(ww),bb,ff) if n.endswith("d") else (ww,rb,fixture)
    patch = ""
    for name, old, src in (("rwsem.c",rw,a),("rwbase_rt.c",rb,b),("ka3_pressure.c",fixture,c)):
        (d/name).write_text(src)
        patch += delta(old,src,name)
    (d/"arm.patch").write_text(patch)
    print(n,sha256(patch.encode()).hexdigest())

