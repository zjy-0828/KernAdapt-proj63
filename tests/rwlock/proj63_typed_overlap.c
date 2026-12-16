// SPDX-License-Identifier: GPL-2.0-only
/* Current selected typed backend: overlap and exclusion, not blocker or timing proof. */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/errno.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kernel.h>
#include <linux/kthread.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <linux/string.h>

#if !defined(CONFIG_PROJ63_RWLOCK_PI) || !defined(CONFIG_PROJ63_RWLOCK_READER_PI) || !defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_PROJ63_RWSEM_READER_PI) || defined(CONFIG_PREEMPT_RT)
#error "Selected non-RT typed reader profile only"
#endif
struct role {
	struct task_struct *task;
	struct completion ready, done;
	int cpu;
	u32 work;
};
static struct role roles[3];
static struct proj63_thread_rwlock_reader target;
static DECLARE_COMPLETION(read_go);
static DECLARE_COMPLETION(write_go);
static atomic_t nr = ATOMIC_INIT(0), nw = ATOMIC_INIT(0), bad = ATOMIC_INIT(0);
static atomic_t overlap = ATOMIC_INIT(0), w_saw_two = ATOMIC_INIT(0);
static u32 payload = 41;
static bool abort_start;
static int opt;

static int __init select_overlap(char *v)
{
	opt = !opt && !strcmp(v, "1") ? 1 : -1;
	return 1;
}
__setup("proj63.typed_overlap=", select_overlap);

static noinline u32 run_work(u32 seed)
{
	unsigned int i;
	for (i = 0; i < (1U << 23); ++i) {
		seed = seed * 1664525U + 1013904223U;
		asm volatile("" : "+r"(seed));
	}
	return seed;
}

static int actor(void *arg)
{
	struct role *r = arg;
	u32 v;

	complete(&r->ready);
	wait_for_completion(r->cpu == 3 ? &write_go : &read_go);
	if (READ_ONCE(abort_start))
		goto out;
	if (raw_smp_processor_id() != r->cpu || READ_ONCE(current->policy) != SCHED_NORMAL) {
		atomic_inc(&bad);
		goto out;
	}
	if (r->cpu != 3) {
		proj63_thread_reader_read_lock(&target);
		if (atomic_inc_return(&nr) == 2)
			atomic_set(&overlap, 1);
		v = READ_ONCE(payload);
		if (atomic_read(&nw) || v != 41)
			atomic_inc(&bad);
		r->work = run_work(r->cpu);
		if (v != READ_ONCE(payload) || atomic_read(&nw))
			atomic_inc(&bad);
		atomic_dec(&nr);
		proj63_thread_reader_read_unlock(&target);
	} else {
		atomic_set(&w_saw_two, atomic_read(&nr) == 2);
		proj63_thread_reader_write_lock(&target);
		if (atomic_inc_return(&nw) != 1 || atomic_read(&nr) || READ_ONCE(payload) != 41)
			atomic_inc(&bad);
		WRITE_ONCE(payload, 42);
		atomic_dec(&nw);
		proj63_thread_reader_write_unlock(&target);
	}
out:
	complete(&r->done);
	return 0;
}

static bool drained_bank(void)
{
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(target.bank.slots); ++i) {
		struct proj63_rwsem_reader *s = &target.bank.slots[i];

		if (s->task || s->depth || s->retiring || rt_mutex_base_is_locked(&s->guard))
			return false;
	}
	return !target.bank.live && !target.bank.observed &&
		list_empty(&target.bank.progress.reader_waiters) &&
		list_empty(&target.bank.progress.reader_grants) &&
		!rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex);
}

static int __init typed_overlap(void)
{
	cpumask_t saved;
	unsigned int i, created = 0;
	unsigned long cut, now;
	int rc = 0;

	if (!opt)
		return 0;
	if (opt != 1 || num_online_cpus() != 4 ||
	    !cpu_online(0) || !cpu_online(1) || !cpu_online(2) || !cpu_online(3))
		goto hold;
	cpumask_copy(&saved, current->cpus_ptr);
	if (set_cpus_allowed_ptr(current, cpumask_of(0)))
		goto hold;

	proj63_thread_rwlock_reader_init(&target);
	for (i = 0; i < ARRAY_SIZE(roles); ++i) {
		struct role *r = &roles[i];

		r->cpu = i + 1;
		init_completion(&r->ready);
		init_completion(&r->done);
		r->task = kthread_create(actor, r, "p63to/%u", i + 1);
		if (IS_ERR(r->task)) {
			WRITE_ONCE(abort_start, true);
			rc = -EIO;
			break;
		}
		get_task_struct(r->task);
		kthread_bind(r->task, r->cpu);
		created++;
	}
	for (i = 0; i < created; ++i)
		wake_up_process(roles[i].task);
	cut = jiffies + 2 * HZ;
	for (i = 0; !rc && i < created; ++i) {
		now = jiffies;
		if (time_after_eq(now, cut) ||
		    !wait_for_completion_timeout(&roles[i].ready, cut - now)) {
			WRITE_ONCE(abort_start, true);
			rc = -ETIMEDOUT;
		}
	}
	complete_all(&read_go);
	if (!rc) {
		cut = jiffies + HZ;
		while (atomic_read(&nr) != 2 && !completion_done(&roles[0].done) &&
		       !completion_done(&roles[1].done) && time_before(jiffies, cut))
			usleep_range(50, 100);
	}
	complete_all(&write_go);
	cut = jiffies + 2 * HZ;
	for (i = 0; i < created; ++i) {
		now = jiffies;
		if (!completion_done(&roles[i].done) &&
		    (time_after_eq(now, cut) ||
		     !wait_for_completion_timeout(&roles[i].done, cut - now))) {
			rc = -ETIMEDOUT;
			continue; /* No stop or put of a still-live actor. */
		}
		if (kthread_stop_put(roles[i].task))
			rc = -EIO;
	}
	if (set_cpus_allowed_ptr(current, &saved))
		rc = -EIO;
	if (rc)
		goto hold;
	if (!atomic_read(&overlap) || !atomic_read(&w_saw_two) ||
	    atomic_read(&bad) || atomic_read(&nr) || atomic_read(&nw) ||
	    rwsem_is_locked(&target.backend) || !drained_bank() ||
	    READ_ONCE(payload) != 42 || roles[0].work != 880803841U ||
	    roles[1].work != 377487362U)
		goto hold;
	pr_info("P63TOV END overlap=1 writer_pre_call_saw_two=1 data=42 work0=%u work1=%u clean=1\n",
		roles[0].work, roles[1].work);
	return 0;
hold:
	pr_info("P63TOV HOLD\n");
	return -EIO;
}
late_initcall_sync(typed_overlap);
