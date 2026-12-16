/* SPDX-License-Identifier: GPL-2.0-only */
/* KernAdapt 6.18 diagnostic only. AI-assisted. Included once by p63bench.c.
 * No task pointers escape the callback. Never enter the scheduler, print,
 * allocate, or acquire another lock here. Switch is a selection boundary.
 */
#include <linux/tracepoint.h>
#include <linux/timekeeping.h>
#include <trace/events/sched.h>
#ifndef CONFIG_TRACEPOINTS
#error "p63events requires a diagnostic kernel selecting TRACEPOINTS"
#endif

#define P63EV_CPUS 6
#define P63EV_CAP 2048
enum p63ev_type { P63EV_PI = 1, P63EV_SWITCH, P63EV_WAKE, P63EV_RECHECK, P63EV_COUNT, P63EV_KEY };

struct p63ev_slot {
	u64 ns;
	u32 row_id, pid, peer, caller, state;
	s16 old, normal, other, target;
	u8 type, cpu, dest, preempt;
	u32 commit;
};
struct p63ev_buffer {
	atomic_t reserved;
	struct p63ev_slot slots[P63EV_CAP];
} ____cacheline_aligned;
static struct p63ev_buffer p63ev_buf[P63EV_CPUS];
static unsigned int p63ev_active;
static atomic_t p63ev_bad_cpu = ATOMIC_INIT(0);

static bool notrace p63ev_matches(struct task_struct *p)
{
	int i;

	if (!p)
		return false;
	for (i = 0; i < ROLES; ++i)
		if (p == workers[i].task)
			return true;
	/* Include the optional service as a candidate, never infer its
	 * identity just from CPU number. This filter is not a task lookup.
	 */
	return READ_ONCE(p->policy) == SCHED_FIFO &&
	       READ_ONCE(p->normal_prio) == 49 && (task_cpu(p) == 2 || task_cpu(p) == 5);
}

static void notrace p63ev_record(unsigned int type, struct task_struct *p,
				struct task_struct *q, unsigned int state, bool preempt)
{
	unsigned int id = smp_load_acquire(&p63ev_active);
	unsigned int cpu, n;
	struct p63ev_slot *e;

	if (!id || (!p63ev_matches(p) && !p63ev_matches(q)))
		return;
	cpu = raw_smp_processor_id();
	if (cpu >= P63EV_CPUS) {
		atomic_inc(&p63ev_bad_cpu);
		return;
	}
	/* Tracepoint dispatch disables preemption, but allow nesting. */
	n = atomic_fetch_inc_relaxed(&p63ev_buf[cpu].reserved);
	if (n >= P63EV_CAP)
		return;
	e = &p63ev_buf[cpu].slots[n];
	e->ns = ktime_get_mono_fast_ns();
	e->row_id = id;
	e->pid = READ_ONCE(p->pid);
	e->peer = q ? READ_ONCE(q->pid) : 0;
	e->caller = READ_ONCE(current->pid);
	e->state = state;
	e->old = READ_ONCE(p->prio);
	e->normal = READ_ONCE(p->normal_prio);
	e->other = q ? READ_ONCE(q->prio) : -1;
	e->target = type == P63EV_PI ?
		(q ? min(e->normal, e->other) : e->normal) : -1;
	e->type = type;
	e->cpu = cpu;
	e->dest = task_cpu(p);
	e->preempt = preempt;
	smp_store_release(&e->commit, n + 1);
}

/*
 * Diagnostic #25 only. The caller has retaken the wait lock following
 * an empty cached first node seen by a boosted, still queued waiter.
 * state=1 records that the lock now confirms this waiter as top.
 * peer is the owner at the recheck. No waiter pointer is retained.
 */
void p63_top_recheck(struct task_struct *owner, bool top);
void notrace p63_top_recheck(struct task_struct *owner, bool top)
{
	p63ev_record(P63EV_RECHECK, current, owner, top, false);
}

/* 0/1: count still nonzero/already zero after the poll. 2: publication
 * under the gate lock, not proof of a subsequent context switch.
 */
void p63_count_recheck(unsigned int point);
void notrace p63_count_recheck(unsigned int point)
{
	preempt_disable_notrace();
	p63ev_record(P63EV_COUNT, current, NULL, point, false);
	preempt_enable_notrace();
}

/* Diagnostic only. Both the waiter tree and receiver PI lock are held. */
void p63_single_key(struct task_struct *receiver);
void notrace p63_single_key(struct task_struct *receiver)
{
	p63ev_record(P63EV_KEY, current, receiver, 0, false);
}

static void notrace p63ev_pi(void *arg, struct task_struct *p, struct task_struct *donor)
{
	p63ev_record(P63EV_PI, p, donor, 0, false);
}

static void notrace p63ev_switch(void *arg, bool preempt, struct task_struct *prev,
				struct task_struct *next, unsigned int prev_state)
{
	p63ev_record(P63EV_SWITCH, prev, next, prev_state, preempt);
}

static void notrace p63ev_wake(void *arg, struct task_struct *p)
{
	p63ev_record(P63EV_WAKE, p, NULL, 0, false);
}

static void p63ev_calibrate(unsigned int phase)
{
	int cpu;

	for (cpu = 0; cpu < P63EV_CPUS; ++cpu) {
		u64 a, b, c;

		BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(cpu)));
		a = ktime_get_ns();
		b = ktime_get_mono_fast_ns();
		c = ktime_get_ns();
		pr_info("P63CAL %u %d %llu %llu %llu\n", phase,
			raw_smp_processor_id(), a, b, c);
	}
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
}

static void p63ev_begin(void)
{
	/* Fatal registration errors leave no dump in this disposable guest. */
	p63ev_calibrate(0);
	BUG_ON(register_trace_sched_pi_setprio(p63ev_pi, NULL));
	BUG_ON(register_trace_sched_switch(p63ev_switch, NULL));
	BUG_ON(register_trace_sched_wakeup(p63ev_wake, NULL));
}

static void p63ev_dump(unsigned int count)
{
	int cpu;
	unsigned int n;

	BUG_ON(unregister_trace_sched_wakeup(p63ev_wake, NULL));
	BUG_ON(unregister_trace_sched_switch(p63ev_switch, NULL));
	BUG_ON(unregister_trace_sched_pi_setprio(p63ev_pi, NULL));
	tracepoint_synchronize_unregister();
	p63ev_calibrate(1);
	pr_info("P63EVBEGIN 1 %u %u %u\n", count, P63EV_CPUS, P63EV_CAP);
	for (cpu = 0; cpu < P63EV_CPUS; ++cpu) {
		struct p63ev_buffer *b = &p63ev_buf[cpu];
		unsigned int total = atomic_read(&b->reserved);
		unsigned int kept = min_t(unsigned int, total, P63EV_CAP);

		for (n = 0; n < kept; ++n) {
			struct p63ev_slot *e = &b->slots[n];

			BUG_ON(smp_load_acquire(&e->commit) != n + 1);
			pr_info("P63EV %u %u %u %llu %u %u %u %u %u %u %u %d %d %d %d\n",
				e->cpu, n, e->row_id, e->ns, e->type, e->pid,
				e->peer, e->caller, e->dest, e->state, e->preempt,
				e->old, e->normal, e->other, e->target);
		}
		pr_info("P63EVCPU %d %u %u\n", cpu, kept, total - kept);
	}
	pr_info("P63EVEND %d\n", atomic_read(&p63ev_bad_cpu));
}
