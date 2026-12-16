// SPDX-License-Identifier: GPL-2.0-only
/* Normal selected typed reader-holder PI witness; no timing or fault hook. */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/errno.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <linux/string.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

#if !defined(CONFIG_PROJ63_RWLOCK_PI) || !defined(CONFIG_PROJ63_RWLOCK_READER_PI) || !defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_PROJ63_RWSEM_READER_PI) || !defined(CONFIG_DETECT_HUNG_TASK_BLOCKER) || !defined(CONFIG_PREEMPT) || !defined(CONFIG_SMP) || defined(CONFIG_PREEMPT_RT) || defined(CONFIG_SCHED_PROXY_EXEC) || defined(CONFIG_SCHED_CLASS_EXT) || defined(CONFIG_PROJ63_MUTEX_PI) || defined(CONFIG_PROJ63_RWLOCK_READER_VM_TEST) || defined(CONFIG_PROJ63_RWSEM_VM_TEST) || defined(CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE) || defined(CONFIG_DEBUG_RT_MUTEXES) || defined(CONFIG_LOCK_STAT) || defined(CONFIG_DEBUG_LOCK_ALLOC)
#error "Use the selected non-RT typed reader PI witness profile"
#endif
static_assert(PROJ63_RWSEM_READER_SLOTS == 2);

struct trp_actor {
	struct task_struct *p;
	struct completion ready, go, done;
	bool ok;
};
static struct trp_actor a[2];
static struct proj63_thread_rwlock_reader target;
static int opt, phase, attempted, entered, abort_start;
static u32 payload = 41, work;
static int observed_base, observed_pi, restored_prio;

static int __init trp_opt(char *v)
{
	opt = !opt && v && !strcmp(v, "1") ? 1 : -1;
	return 1;
}
__setup("proj63.typed_reader_pi=", trp_opt);

static bool clean(void)
{
	unsigned int i;

	if (target.backend.reader_pi != target.bank.slots ||
	    target.backend.read_progress != &target.bank.progress ||
	    rwsem_is_locked(&target.backend) || target.backend.write_owner ||
	    rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex) ||
	    rt_mutex_has_waiters(&target.backend.rwbase.rtmutex) ||
	    target.bank.live || target.bank.observed ||
	    !list_empty(&target.bank.progress.reader_waiters) ||
	    !list_empty(&target.bank.progress.reader_grants))
		return false;
	for (i = 0; i < ARRAY_SIZE(target.bank.slots); ++i) {
		struct proj63_rwsem_reader *s = &target.bank.slots[i];

		if (s->task || s->depth || s->retiring ||
		    rt_mutex_base_is_locked(&s->guard) || rt_mutex_has_waiters(&s->guard))
			return false;
	}
	return true;
}

static bool self_ok(bool high)
{
	int p = high ? 19 : 120;

	return raw_smp_processor_id() == 1 && current->nr_cpus_allowed == 1 &&
		cpumask_test_cpu(1, current->cpus_ptr) &&
		READ_ONCE(current->policy) == (high ? SCHED_FIFO : SCHED_NORMAL) &&
		READ_ONCE(current->rt_priority) == (high ? 80 : 0) &&
		READ_ONCE(current->normal_prio) == p &&
		READ_ONCE(current->prio) == p && !READ_ONCE(current->pi_top_task);
}

static noinline u32 fixed_work(void)
{
	u32 x = 1, i;

	for (i = 0; i < (1U << 23); ++i) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r"(x));
	}
	return x;
}

static int trp_actor_fn(void *arg)
{
	struct trp_actor *r = arg;
	bool hi = r == &a[1], ok;

	complete(&r->ready);
	if (!wait_for_completion_timeout(&r->go, 5 * HZ) ||
	    READ_ONCE(abort_start) || !self_ok(hi))
		goto done;
	if (!hi) {
		struct proj63_rwsem_reader *s = &target.bank.slots[0];

		proj63_thread_reader_read_lock(&target);
		ok = self_ok(false) && READ_ONCE(payload) == 41 &&
			atomic_read(&target.backend.rwbase.readers) == (int)(READER_BIAS + 1U) &&
			!rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex) &&
			READ_ONCE(target.bank.live) == 1 && !READ_ONCE(target.bank.observed) &&
			READ_ONCE(s->task) == current && READ_ONCE(s->depth) == 1 &&
			!READ_ONCE(s->retiring) && rt_mutex_owner(&s->guard) == current;
		smp_store_release(&phase, ok ? 1 : -1);
		work = fixed_work();
		ok = ok && !smp_load_acquire(&entered) && READ_ONCE(payload) == 41;
		smp_store_release(&phase, 2);
		proj63_thread_reader_read_unlock(&target);
		restored_prio = READ_ONCE(current->prio);
		r->ok = ok && self_ok(false);
	} else {
		if (smp_load_acquire(&phase) != 1)
			goto done;
		smp_store_release(&attempted, 1);
		proj63_thread_reader_write_lock(&target);
		smp_store_release(&entered, 1);
		ok = smp_load_acquire(&phase) == 2 &&
			rw_base_is_write_locked(&target.backend.rwbase) &&
			rt_mutex_owner(&target.backend.rwbase.rtmutex) == current &&
			READ_ONCE(target.backend.write_owner) == current && READ_ONCE(payload) == 41;
		if (ok)
			WRITE_ONCE(payload, 42);
		proj63_thread_reader_write_unlock(&target);
		r->ok = ok && self_ok(true);
	}
done:
	complete(&r->done);
	return 0;
}

/* Controller only. No nested raw locks or waiter access after pi_lock. */
static bool witness(void)
{
	struct task_struct *l = a[0].p, *h = a[1].p;
	struct proj63_rwsem_reader *s = &target.bank.slots[0];
	unsigned long f;
	int base, prio;
	bool ok;

	if (!smp_load_acquire(&attempted) || smp_load_acquire(&entered) ||
	    smp_load_acquire(&phase) != 1 ||
	    READ_ONCE(h->__state) != TASK_UNINTERRUPTIBLE ||
	    READ_ONCE(h->on_rq) || READ_ONCE(h->on_cpu))
		return false;
	if (!raw_spin_trylock_irqsave(&h->pi_lock, f))
		return false;
	{
		struct rt_mutex_waiter *w = h->pi_blocked_on;

		ok = w && w->task == h && w->lock == &s->guard &&
			h->normal_prio == 19 && h->prio == 19 &&
			READ_ONCE(h->__state) == TASK_UNINTERRUPTIBLE &&
			!READ_ONCE(h->on_rq) && !READ_ONCE(h->on_cpu);
	}
	raw_spin_unlock_irqrestore(&h->pi_lock, f);
	if (!ok || !raw_spin_trylock_irqsave(&l->pi_lock, f))
		return false;
	base = l->normal_prio;
	prio = l->prio;
	ok = base == 120 && prio == 19 && l->policy == SCHED_NORMAL &&
		l->pi_top_task == h && !l->pi_blocked_on;
	raw_spin_unlock_irqrestore(&l->pi_lock, f);
	if (!ok || !raw_spin_trylock_irqsave(&target.bank.register_lock, f))
		return false;
	ok = target.bank.live == 1 && target.bank.observed == 1 &&
		s->task == l && s->depth == 1 && !s->retiring &&
		rt_mutex_owner(&s->guard) == l &&
		rt_mutex_owner(&target.backend.rwbase.rtmutex) == h &&
		atomic_read(&target.backend.rwbase.readers) == 1 &&
		!READ_ONCE(target.backend.write_owner) &&
		!smp_load_acquire(&entered) && smp_load_acquire(&phase) == 1;
	raw_spin_unlock_irqrestore(&target.bank.register_lock, f);
	if (ok) {
		observed_base = base;
		observed_pi = prio;
	}
	return ok;
}

static int __init trp_init(void)
{
	cpumask_t saved;
	unsigned long cut, now;
	int i, n = 0;
	bool ok = true, seen = false, drained = true;

	if (!opt)
		return 0;
	if (opt != 1 || num_online_cpus() != 4 || !cpu_online(0) ||
	    !cpu_online(1) || !cpu_online(2) || !cpu_online(3))
		goto hold;
	proj63_thread_rwlock_reader_init(&target);
	if (!clean())
		goto hold;
	cpumask_copy(&saved, current->cpus_ptr);
	if (set_cpus_allowed_ptr(current, cpumask_of(0)))
		goto hold;
	for (i = 0; i < 2; ++i) {
		struct sched_param sp = { .sched_priority = i ? 80 : 0 };
		struct task_struct *p;

		init_completion(&a[i].ready);
		init_completion(&a[i].go);
		init_completion(&a[i].done);
		p = kthread_create(trp_actor_fn, &a[i], "p63trp/%d", i);
		if (IS_ERR(p)) {
			ok = false;
			break;
		}
		a[i].p = get_task_struct(p);
		++n;
		kthread_bind(p, 1);
		if (sched_setscheduler_nocheck(p, i ? SCHED_FIFO : SCHED_NORMAL, &sp)) {
			ok = false;
			break;
		}
	}
	for (i = 0; i < n; ++i)
		wake_up_process(a[i].p);
	cut = jiffies + HZ;
	for (i = 0; ok && i < n; ++i) {
		now = jiffies;
		if (time_after_eq(now, cut) ||
		    !wait_for_completion_timeout(&a[i].ready, cut - now))
			ok = false;
	}
	if (ok && n == 2) {
		complete(&a[0].go);
		cut = jiffies + HZ;
		while (!smp_load_acquire(&phase) && !completion_done(&a[0].done) &&
		       time_before(jiffies, cut))
			usleep_range(50, 100);
		if (smp_load_acquire(&phase) == 1 && time_before(jiffies, cut)) {
			complete(&a[1].go);
			while (smp_load_acquire(&phase) == 1 && time_before(jiffies, cut)) {
				if (witness()) {
					seen = true;
					break;
				}
				usleep_range(50, 100);
			}
		}
	}
	if (!seen) {
		WRITE_ONCE(abort_start, 1);
		for (i = 0; i < n; ++i)
			complete_all(&a[i].go);
	}
	cut = jiffies + 2 * HZ;
	for (i = 0; i < n; ++i) {
		now = jiffies;
		if (time_after_eq(now, cut) ||
		    !wait_for_completion_timeout(&a[i].done, cut - now))
			drained = false;
	}
	if (drained)
		for (i = 0; i < n; ++i)
			if (kthread_stop_put(a[i].p))
				ok = false;
	if (set_cpus_allowed_ptr(current, &saved))
		ok = false;
	if (!drained || !ok || !seen || n != 2 || !a[0].ok || !a[1].ok ||
	    work != 880803841U || phase != 2 || attempted != 1 ||
	    entered != 1 || payload != 42 || !clean())
		goto hold;
	pr_info("P63TRP END cpu=1 slot=0 guard_waiter=H donor=H base=%d pi=%d post=%d exclusive=1 data=42 work=%u clean=1\n",
		observed_base, observed_pi, restored_prio, work);
	return 0;
hold:
	pr_info("P63TRP HOLD\n");
	return -EIO;
}
late_initcall_sync(trp_init);
