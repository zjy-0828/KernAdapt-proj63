/* SPDX-License-Identifier: GPL-2.0-only */
/* Test-only, built into the disposable Linux 6.18 guest. Codex-assisted.
 * Uses the frozen F public APIs and latency16 work/clock conventions. */
#ifndef KA_COOP_LAB
#define KA_COOP_LAB
#include <linux/init.h>
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/kthread.h>
#include <linux/delay.h>
#include <linux/clocksource_ids.h>
#include <linux/hrtimer.h>
#include <linux/kobject.h>
#include <linux/sysfs.h>
#include <linux/sched/cputime.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/mutex.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <uapi/linux/sched/types.h>
#include "../sched/sched.h"
#include "rtmutex_common.h"
#include <trace/events/sched.h>

#define KA_CHECK(x) do { if (unlikely(!(x))) panic("KA_FAIL %s:%d %s", __FILE__, __LINE__, #x); } while (0)
#define KA_MAX 1536
#define KA_FAIR 1
#define KA_EXT  2
#define KA_RT   3
static inline u32 ka_class(struct task_struct *p)
{
	const struct sched_class *c = READ_ONCE(p->sched_class);

	return c == &fair_sched_class ? KA_FAIR : c == &ext_sched_class ? KA_EXT :
	       c == &rt_sched_class ? KA_RT : 0;
}
static inline void ka_wait(struct completion *event)
{
	KA_CHECK(wait_for_completion_timeout(event, 15 * HZ));
}
static inline void ka_pin(unsigned int mask)
{
	cpumask_t cpus;

	cpumask_clear(&cpus);
	cpumask_bits(&cpus)[0] = mask;
	KA_CHECK(mask && !(mask & ~63u) && !set_cpus_allowed_ptr(current, &cpus));
}
static inline struct task_struct *ka_start(int (*worker)(void *), void *arg, int cpu,
					  int fifo, const char *name)
{
	struct sched_param par = { .sched_priority = fifo };
	struct task_struct *p = kthread_create(worker, arg, "ka_%s", name);

	KA_CHECK(!IS_ERR(p));
	get_task_struct(p);
	/* Unlike kthread_bind, keep the EXT successor eligible for migration. */
	KA_CHECK(!set_cpus_allowed_ptr(p, cpumask_of(cpu)));
	if (fifo)
		KA_CHECK(!sched_setscheduler_nocheck(p, SCHED_FIFO, &par));
	wake_up_process(p);
	return p;
}
static inline void ka_restored(void)
{
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&current->pi_lock, flags);
	ok = current->prio == current->normal_prio && !current->pi_blocked_on &&
		!task_has_pi_waiters(current) && !current->pi_top_task;
	raw_spin_unlock_irqrestore(&current->pi_lock, flags);
	KA_CHECK(ok);
}

/* Fixed arithmetic identical for each arm. Keep individual maximum progress gaps. */
static noinline __maybe_unused u32 ka_work(u32 count, u64 *gap, u64 begin)
{
	u64 t = begin, delta, end, peak = 0;
	u32 i, j, x = 1;

	for (i = 0; i < count; i += 32768) {
		u32 step = min(count - i, 32768u);
		for (j = 0; j < step; j++)
			x = 1664525U * x + 1013904223U;
		barrier_data(x);
		end = ktime_get_ns();
		delta = end - t;
		peak = max(peak, delta);
		t = end;
	}
	*gap = peak;
	return x;
}

struct ka_usage { u64 cpu, switches, migrations; };
static inline struct ka_usage ka_usage_now(void)
{
	return (struct ka_usage){ task_sched_runtime(current),
		current->nvcsw + current->nivcsw, current->se.nr_migrations };
}
static inline void ka_usage_diff(struct ka_usage *a)
{
	struct ka_usage b = ka_usage_now();
	a->cpu = b.cpu - a->cpu;
	a->switches = b.switches - a->switches;
	a->migrations = b.migrations - a->migrations;
}
static inline bool ka_edge(struct task_struct *waiter, struct rt_mutex_base *lock,
			   struct task_struct *holder)
{
	unsigned long flags;
	struct rt_mutex_waiter *w;
	bool valid;

	raw_spin_lock_irqsave(&lock->wait_lock, flags);
	w = READ_ONCE(waiter->pi_blocked_on);
	/* The task is held by the test and the waiter by this lock's wait_lock.
	 * Do not follow a pointer to a waiter belonging to a different tree. */
	valid = false;
	if (w && rt_mutex_owner(lock) == holder) {
		struct rb_node *n;
		for (n = rb_first_cached(&lock->waiters); n; n = rb_next(n))
			if (rb_entry(n, struct rt_mutex_waiter, tree.entry) == w) {
				valid = w->lock == lock && w->task == waiter;
				break;
			}
	}
	raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
	return valid;
}
struct ka_config {
	unsigned int kind, n, warm, work, bg, mask, pause, trylock, reuse, hot, window, flag;
};
extern struct ka_config cfg;
extern struct mutex ka_lock_a, ka_lock_b;
void ka_clocks(int phase);
void ka_mutex_run(void);
void ka_stream_run(void);
extern struct rw_semaphore ka_sem;
extern struct proj63_thread_rwlock_reader ka_typed;
bool ka_register_load(struct rw_semaphore *sem, struct task_struct *p);
void ka_reader_run(void);
#endif
