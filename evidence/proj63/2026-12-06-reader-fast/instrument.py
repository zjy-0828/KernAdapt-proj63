"""Instrument a disposable copy of the frozen ordinary reader PI kernel only."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
def replace(file, needle, value):
    path = root / file
    text = path.read_text()
    if text.count(needle) != 1:
        raise ValueError((file, needle))
    path.write_text(text.replace(needle, value))

fixture = "kernel/locking/proj63_reader_perf.c"
rwsem = "kernel/locking/rwsem.c"
rwbase = "kernel/locking/rwbase_rt.c"
sched = "kernel/sched/core.c"
replace(fixture,"static int fixed_reader(void *arg)", """/* Diagnostic storage, written only by CPU1 for the marked R0 exit. */
struct switch_record { u64 when; int prev, next, prev_eff, next_eff; };
struct exit_record { u64 stage[4]; int edges; struct switch_record sw[16]; };
static struct exit_record exits[TOTAL];
static struct exit_record *armed;
static struct task_struct *monitored, *interferer;

void p63_release_point(int event);
void p63_release_switch(struct task_struct *prev, struct task_struct *next);
void p63_release_point(int event)
{
	struct exit_record *row = READ_ONCE(armed);

	if (row && current == READ_ONCE(monitored))
		row->stage[event] = ktime_get_ns();
}

void p63_release_switch(struct task_struct *prev, struct task_struct *next)
{
	struct exit_record *row;
	struct switch_record *sw;

	if (raw_smp_processor_id() != 1)
		return;
	row = READ_ONCE(armed);
	if (!row)
		return;
	if (row->edges == ARRAY_SIZE(row->sw))
		panic("P63RD switch buffer exhausted");
	sw = &row->sw[row->edges++];
	sw->when = ktime_get_ns();
	sw->prev = prev == monitored ? 1 : prev == interferer ? 2 : 0;
	sw->next = next == monitored ? 1 : next == interferer ? 2 : 0;
	sw->prev_eff = READ_ONCE(prev->prio);
	sw->next_eff = READ_ONCE(next->prio);
}

static int fixed_reader(void *arg)""")
replace(fixture, "		s->pre = ktime_get_ns();", """		if (!r->id) {
			WRITE_ONCE(monitored, current);
			WRITE_ONCE(armed, &exits[n]);
		}
		s->pre = ktime_get_ns();""")
replace(fixture, "		s->rel = ktime_get_ns();","""		s->rel = ktime_get_ns();
		if (!r->id)
			WRITE_ONCE(armed, NULL);""")
replace(fixture, "		wait_for_completion(&mid_go);", "		WRITE_ONCE(interferer, current);\n		wait_for_completion(&mid_go);")
replace(fixture, '	pr_info("P63AP_DONE\\n");', '''	for (i = WARM; i < TOTAL; i++) {
		struct exit_record *r = &exits[i];

		pr_info("P63RD EXIT %d %llu %llu %llu %llu %d\\n", i-WARM,
			r->stage[0], r->stage[1], r->stage[2], r->stage[3], r->edges);
		for (j = 0; j < r->edges; j++) {
			struct switch_record *sw = &r->sw[j];
			pr_info("P63RD SW %d %d %llu %d %d %d %d\\n", i-WARM, j,
				sw->when, sw->prev, sw->next, sw->prev_eff, sw->next_eff);
		}
	}
	pr_info("P63AP_DONE\\n");''')
replace(sched, "		trace_sched_switch(preempt, prev, next, prev_state);",
"""		extern void p63_release_switch(struct task_struct *, struct task_struct *);
		p63_release_switch(prev, next);
		trace_sched_switch(preempt, prev, next, prev_state);""")
release = "proj63_reader_releasing(struct rw_semaphore *sem)\n{"
fast = ("static bool " + release) in (root/rwsem).read_text()
kind = "bool" if fast else "void"
signature = "static " + kind + " " + release
replace(rwsem, signature, "extern void p63_release_point(int event);\n#define P63_COUNT_PROBE(evt) p63_release_point(evt)\n" + signature)
if fast:
    replace(rwsem, "		if (likely(rt_mutex_cmpxchg_release(&s->guard, current, NULL)))\n			return false;", """		p63_release_point(0);
		if (likely(rt_mutex_cmpxchg_release(&s->guard, current, NULL))) {
			p63_release_point(1);
			return false;
		}""")
    replace(rwsem, "		rt_mutex_slowunlock(&s->guard);", "		rt_mutex_slowunlock(&s->guard);\n		p63_release_point(1);")
else:
    replace(rwsem, "		WRITE_ONCE(s->task, NULL);\n		__rt_mutex_unlock(&s->guard);",
            "		WRITE_ONCE(s->task, NULL);\n		p63_release_point(0);\n		__rt_mutex_unlock(&s->guard);\n		p63_release_point(1);")
replace(rwbase, '	if (unlikely(atomic_dec_and_test(&rwb->readers)))','''#ifdef P63_COUNT_PROBE
	bool last;

	P63_COUNT_PROBE(2);
	last = atomic_dec_and_test(&rwb->readers);
	P63_COUNT_PROBE(3);
	if (unlikely(last))
#else
	if (unlikely(atomic_dec_and_test(&rwb->readers)))
#endif''')
