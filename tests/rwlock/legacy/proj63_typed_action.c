// SPDX-License-Identifier: GPL-2.0-only
/* The lock and actors are private to this disposable measurement kernel. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/cputime.h>
#include <linux/timekeeping.h>
#include <uapi/linux/sched/types.h>
#include "../sched/sched.h"

#define NR_WAITERS 6
#define NR_TRIALS 4
#define OWNER_CPU_NS (64ULL * NSEC_PER_MSEC)
#define TIMEOUT_NS (5ULL * NSEC_PER_SEC)

static struct proj63_thread_rwlock subject;
static inline void *action_backend(void)
{
#ifdef CONFIG_PROJ63_RWLOCK_PI
 return &subject.backend.rwbase.rtmutex;
#else
 return &subject.backend.raw_lock;
#endif
}
static struct completion held_signal;
static struct task_struct *owner;
static u64 held, work_end, released, owner_cpu_start, owner_cpu_end;
static u32 owner_hash;
static int owner_class, owner_end_class, owner_prio, owner_end_prio;
static int finished, started;

struct actor {
	struct task_struct *task;
	struct completion exited;
	int tid, cpu, class, prio;
	u64 req, acq, rel, first_sleep;
	u64 work_units;
};
static struct actor waiters[NR_WAITERS];
static struct actor rival;
static struct completion owner_exit;

static int class_id(struct task_struct *p)
{
	const struct sched_class *c = READ_ONCE(p->sched_class);

	if (c == &ext_sched_class)
		return 2;
	if (c == &fair_sched_class)
		return 1;
	return 0;
}

static u32 work_batch(u32 v)
{
	unsigned int i;

	for (i = 0; i < 8192; i++) {
		v = v * 1664525U + 1013904223U;
		barrier_data(v);
	}
	return v;
}

static int run_owner(void *unused)
{
	u32 v = 7;

	proj63_thread_write_lock(&subject);
	held = ktime_get_ns();
	owner_class = class_id(current);
	owner_prio = READ_ONCE(current->prio);
	owner_cpu_start = task_sched_runtime(current);
	complete(&held_signal);
	do {
		v = work_batch(v);
		/* Read accounting already updated by the normal scheduler tick. */
		owner_cpu_end = READ_ONCE(current->se.sum_exec_runtime);
		BUG_ON(ktime_get_ns() - held > TIMEOUT_NS);
	} while (ktime_get_ns() - held < OWNER_CPU_NS);
	owner_end_class = class_id(current);
	owner_end_prio = READ_ONCE(current->prio);
	owner_hash = v;
	smp_store_release(&work_end, ktime_get_ns());
	proj63_thread_write_unlock(&subject);
	released = ktime_get_ns();
	smp_store_release(&finished, 1);
	complete(&owner_exit);
	return 0;
}

static int run_waiter(void *arg)
{
	struct actor *a = arg;

	a->class = class_id(current);
	a->prio = READ_ONCE(current->prio);
	a->cpu = raw_smp_processor_id();
	smp_store_release(&a->req, ktime_get_ns());
	proj63_thread_write_lock(&subject);
	a->acq = ktime_get_ns();
	proj63_thread_write_unlock(&subject);
	a->rel = ktime_get_ns();
	complete(&a->exited);
	return 0;
}

static int run_rival(void *arg)
{
	struct actor *a = arg;
	u32 v = 11;

	a->class = class_id(current);
	a->prio = READ_ONCE(current->prio);
	a->cpu = raw_smp_processor_id();
	a->req = ktime_get_ns();
	while (!smp_load_acquire(&finished)) {
		v = work_batch(v);
		a->work_units++;
		BUG_ON(ktime_get_ns() - a->req > TIMEOUT_NS);
	}
	barrier_data(v);
	a->rel = ktime_get_ns();
	complete(&a->exited);
	return 0;
}

static struct task_struct *prepare(int (*fn)(void *), void *arg, int cpu,
				   const char *role, int num)
{
	struct sched_param param = {};
	struct task_struct *p;

	p = kthread_create(fn, arg, "p63act/%s%d", role, num);
	BUG_ON(IS_ERR(p));
	get_task_struct(p);
	kthread_bind(p, cpu);
	set_user_nice(p, 0);
	BUG_ON(sched_setscheduler_nocheck(p, SCHED_NORMAL, &param));
	return p;
}

static void await_exit(struct completion *c)
{
	BUG_ON(!wait_for_completion_timeout(c, 10 * HZ));
}

static void run_trial(int trial)
{
	int i, owner_tid, max_sleep = 0, max_sleep_oncpu = 0, oncpu_samples = 0;
	int max_issued = 0;
	bool with_rival = trial % 2, rival_started = false;

	init_completion(&held_signal);
	init_completion(&owner_exit);
	WRITE_ONCE(finished, 0);
	WRITE_ONCE(work_end, 0);
	memset(waiters, 0, sizeof(waiters));
	for (i = 0; i < NR_WAITERS; i++) {
		struct actor *a = &waiters[i];

		init_completion(&a->exited);
		a->task = prepare(run_waiter, a, 2 + i % 2, "W", i);
		a->tid = a->task->pid;
	}
	memset(&rival, 0, sizeof(rival));
	if (with_rival) {
		init_completion(&rival.exited);
		rival.task = prepare(run_rival, &rival, 1, "C", 0);
		rival.tid = rival.task->pid;
	}
	owner = prepare(run_owner, NULL, 1, "L", 0);
	owner_tid = owner->pid;
	wake_up_process(owner);
	await_exit(&held_signal);
	for (i = 0; i < NR_WAITERS; i++)
		wake_up_process(waiters[i].task);

	/* CPU0 samples independently. These asynchronous snapshots document
	 * observed sleep, not the order of the mutex's waiter list. No actor
	 * needs a sampler acknowledgement to finish work or release the lock.
	 */
	while (!smp_load_acquire(&finished)) {
		int issued = 0, asleep = 0;
		bool on_cpu = READ_ONCE(owner->on_cpu);

		for (i = 0; i < NR_WAITERS; i++) {
			struct actor *a = &waiters[i];
			u64 sample;

			if (!smp_load_acquire(&a->req))
				continue;
			issued++;
			sample = ktime_get_ns();
			if (READ_ONCE(a->task->on_rq) ||
			    !(READ_ONCE(a->task->__state) & TASK_UNINTERRUPTIBLE) ||
			    smp_load_acquire(&work_end))
				continue;
			asleep++;
			if (!a->first_sleep)
				a->first_sleep = sample;
		}
		max_sleep = max(max_sleep, asleep);
		max_issued = max(max_issued, issued);
		if (on_cpu) {
			oncpu_samples++;
			max_sleep_oncpu = max(max_sleep_oncpu, asleep);
		}
		if (with_rival && issued == NR_WAITERS && !rival_started) {
			rival_started = true;
			wake_up_process(rival.task);
		}
		usleep_range(100, 200);
	}

	await_exit(&owner_exit);
	BUG_ON(kthread_stop_put(owner));
	for (i = 0; i < NR_WAITERS; i++) {
		await_exit(&waiters[i].exited);
		BUG_ON(kthread_stop_put(waiters[i].task));
	}
	if (with_rival) {
		/* Also complete a late rival if the owner finished first. */
		if (!rival_started)
			wake_up_process(rival.task);
		await_exit(&rival.exited);
		BUG_ON(kthread_stop_put(rival.task));
	}
	pr_info("P63T_ACTION trial=%d pi=%d lock=%px backend=%px owner=%d waiters=%d held=%llu work_end=%llu released=%llu cpu_ns=%llu class=%d end_class=%d prio=%d end_prio=%d max_issued=%d max_sleep=%d max_sleep_oncpu=%d oncpu_samples=%d hash=%u rival=%d rival_start=%llu rival_end=%llu rival_batches=%llu\n",
		trial, IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI), &subject, action_backend(), owner_tid,
		NR_WAITERS, held, work_end, released, owner_cpu_end-owner_cpu_start,
		owner_class, owner_end_class, owner_prio, owner_end_prio, max_issued,
		max_sleep, max_sleep_oncpu, oncpu_samples, owner_hash, rival.tid,
		rival.req, rival.rel, rival.work_units);
	for (i = 0; i < NR_WAITERS; i++) {
		struct actor *a = &waiters[i];

		pr_info("P63T_WAITER trial=%d slot=%d tid=%d req=%llu first_sleep=%llu acq=%llu rel=%llu cpu=%d class=%d prio=%d\n",
			trial, i, a->tid, a->req, a->first_sleep, a->acq, a->rel,
			a->cpu, a->class, a->prio);
	}
}

static int run(const char *v, const struct kernel_param *kp)
{
	int i;

	if (!sysfs_streq(v, "1") || xchg(&started, 1))
		return -EINVAL;
	if (raw_smp_processor_id() != 0 || !cpu_online(3))
		return -ENODEV;
	proj63_thread_rwlock_init(&subject);
	for (i = 0; i < NR_TRIALS; i++)
		run_trial(i);
	pr_info("P63T_ACTION_DONE trials=%d\n", NR_TRIALS);
	return 0;
}
static const struct kernel_param_ops run_ops = { .set = run };
module_param_cb(run, &run_ops, NULL, 0200);
