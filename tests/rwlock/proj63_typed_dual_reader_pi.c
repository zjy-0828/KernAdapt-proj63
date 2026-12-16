// SPDX-License-Identifier: GPL-2.0-only
/*
 * RPF1, selected typed thread readers only. One finite positive workload.
 * Only actor starts are gated. Releases are natural. There is no rendezvous,
 * polling, delay or hook inside either reader's critical section. The
 * separate guard/PI/bank observations establish queued donation, not
 * descheduling, an atomic snapshot, or a latency measurement.
 */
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

#if !defined(CONFIG_PROJ63_RWLOCK_PI) || !defined(CONFIG_PROJ63_RWLOCK_READER_PI) || \
	!defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_PROJ63_RWSEM_READER_PI) || \
	!defined(CONFIG_DETECT_HUNG_TASK_BLOCKER) || !defined(CONFIG_PREEMPT) || \
	!defined(CONFIG_SMP) || defined(CONFIG_PREEMPT_RT) || defined(CONFIG_SCHED_PROXY_EXEC) || \
	defined(CONFIG_SCHED_CLASS_EXT) || defined(CONFIG_PROJ63_MUTEX_PI) || \
	defined(CONFIG_PROJ63_RWLOCK_READER_VM_TEST) || defined(CONFIG_PROJ63_RWSEM_VM_TEST) || \
	defined(CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE) || defined(CONFIG_DEBUG_RT_MUTEXES) || \
	defined(CONFIG_LOCK_STAT) || defined(CONFIG_DEBUG_LOCK_ALLOC)
#error "Use the selected non-RT typed reader PI witness profile"
#endif
static_assert(PROJ63_RWSEM_READER_SLOTS == 2);

enum { TDP_L0, TDP_L1, TDP_HIGH, TDP_NACTORS };
enum { TDP_FAILED = -1, TDP_INITIAL, TDP_HELD, TDP_LEAVING, TDP_RESTORED };

struct tdp_actor {
	struct task_struct *p;
	struct completion ready, go, done;
	int phase, post;
	u32 work;
	bool ok;
};

struct tdp_sample {
	unsigned int live, observed;
	int count, base, pi;
};

static struct proj63_thread_rwlock_reader target;
static struct tdp_actor a[TDP_NACTORS];
static struct tdp_sample tdp_samples[2];
static int opt, attempted, entered, other1;
static bool abort_start;
static u32 payload = 41;

static int __init tdp_opt(char *v)
{
	opt = !opt && v && !strcmp(v, "1") ? 1 : -1;
	return 1;
}
__setup("proj63.typed_dual_pi=", tdp_opt);

/* Only before launch or after all actors have returned. */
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

static bool self_ok(int id)
{
	bool high = id == TDP_HIGH;
	int p = high ? 19 : 120;

	return raw_smp_processor_id() == id + 1 && current->nr_cpus_allowed == 1 &&
		cpumask_test_cpu(id + 1, current->cpus_ptr) &&
		READ_ONCE(current->policy) == (high ? SCHED_FIFO : SCHED_NORMAL) &&
		READ_ONCE(current->rt_priority) == (high ? 80 : 0) &&
		READ_ONCE(current->normal_prio) == p &&
		READ_ONCE(current->prio) == p && !READ_ONCE(current->pi_top_task);
}

static noinline u32 fixed_work(int id)
{
	u32 x = id + 1, i, n = 1U << (23 + id);

	for (i = 0; i < n; ++i) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r"(x));
	}
	return x;
}

static bool tdp_reader(int id)
{
	struct proj63_rwsem_reader *s = &target.bank.slots[id];
	struct tdp_actor *r = &a[id];
	bool ok;

	proj63_thread_reader_read_lock(&target);
	ok = self_ok(id) && READ_ONCE(payload) == 41 &&
		atomic_read(&target.backend.rwbase.readers) == (int)(READER_BIAS + id + 1) &&
		!rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex) &&
		READ_ONCE(target.bank.live) == (id == TDP_L0 ? 1 : 3) &&
		!READ_ONCE(target.bank.observed) && READ_ONCE(s->task) == current &&
		READ_ONCE(s->depth) == 1 && !READ_ONCE(s->retiring) &&
		rt_mutex_owner(&s->guard) == current;
	if (ok) {
		smp_store_release(&r->phase, TDP_HELD);
		r->work = fixed_work(id);
		ok = !smp_load_acquire(&entered) && READ_ONCE(payload) == 41;
	}
	smp_store_release(&r->phase, ok ? TDP_LEAVING : TDP_FAILED);
	proj63_thread_reader_read_unlock(&target);
	r->post = READ_ONCE(current->prio);
	ok = ok && r->post == 120 && self_ok(id);
	smp_store_release(&r->phase, ok ? TDP_RESTORED : TDP_FAILED);
	return ok;
}

/* H checks both actual owners before its sole public write acquisition. */
static bool both_named(void)
{
	unsigned long flags;
	bool ok;
	int i;

	if (!raw_spin_trylock_irqsave(&target.bank.register_lock, flags))
		return false;
	ok = target.bank.live == 3 && !target.bank.observed &&
		atomic_read(&target.backend.rwbase.readers) == (int)(READER_BIAS + 2U) &&
		!rt_mutex_base_is_locked(&target.backend.rwbase.rtmutex) &&
		!READ_ONCE(target.backend.write_owner);
	for (i = TDP_L0; ok && i <= TDP_L1; ++i) {
		struct proj63_rwsem_reader *s = &target.bank.slots[i];

		ok = smp_load_acquire(&a[i].phase) == TDP_HELD && s->task == a[i].p &&
			s->depth == 1 && !READ_ONCE(s->retiring) &&
			rt_mutex_owner(&s->guard) == a[i].p;
	}
	raw_spin_unlock_irqrestore(&target.bank.register_lock, flags);
	return ok;
}

static bool tdp_writer(void)
{
	int last;
	bool ok;

	if (!both_named())
		return false;
	smp_store_release(&attempted, 1);
	proj63_thread_reader_write_lock(&target);
	smp_store_release(&entered, 1);
	/* H can acquire exclusivity before the last up_read returns. */
	last = smp_load_acquire(&a[TDP_L1].phase);
	ok = smp_load_acquire(&a[TDP_L0].phase) == TDP_RESTORED &&
		(last == TDP_LEAVING || last == TDP_RESTORED) &&
		rw_base_is_write_locked(&target.backend.rwbase) &&
		rt_mutex_owner(&target.backend.rwbase.rtmutex) == current &&
		READ_ONCE(target.backend.write_owner) == current &&
		!READ_ONCE(target.bank.live) && !READ_ONCE(target.bank.observed) &&
		READ_ONCE(payload) == 41;
	if (ok)
		WRITE_ONCE(payload, 42);
	proj63_thread_reader_write_unlock(&target);
	return ok && self_ok(TDP_HIGH);
}

static int tdp_actor_fn(void *arg)
{
	struct tdp_actor *r = arg;
	int id = r - a;

	complete(&r->ready);
	if (wait_for_completion_timeout(&r->go, 5 * HZ) &&
	    !READ_ONCE(abort_start) && self_ok(id))
		r->ok = id == TDP_HIGH ? tdp_writer() : tdp_reader(id);
	complete(&r->done);
	return 0;
}

/*
 * CPU0 only. Each helper takes at most one raw lock. A waiter pointer
 * never escapes its protecting lock. H may be natively spinning on the
 * remote owner while queued; TASK_UNINTERRUPTIBLE alone is NOT sleep.
 */
static bool writer_waits(int id)
{
	struct task_struct *h = a[TDP_HIGH].p;
	struct rt_mutex_waiter *w;
	unsigned long flags;
	bool ok;

	if (!raw_spin_trylock_irqsave(&h->pi_lock, flags))
		return false;
	w = h->pi_blocked_on;
	ok = w && w->task == h && w->lock == &target.bank.slots[id].guard &&
		h->policy == SCHED_FIFO && h->rt_priority == 80 &&
		h->normal_prio == 19 && h->prio == 19 &&
		READ_ONCE(h->__state) == TASK_UNINTERRUPTIBLE;
	raw_spin_unlock_irqrestore(&h->pi_lock, flags);
	return ok;
}

static bool guard_queue(int id, bool selected)
{
	struct rt_mutex_base *g = &target.bank.slots[id].guard;
	struct task_struct *owner = (selected || id == TDP_L1) ? a[id].p : NULL;
	unsigned long flags;
	bool ok;

	if (!raw_spin_trylock_irqsave(&g->wait_lock, flags))
		return false;
	ok = rt_mutex_owner(g) == owner;
	if (selected) {
		struct rb_node *node = rb_first_cached(&g->waiters);
		struct rt_mutex_waiter *w;

		w = node ? rb_entry(node, struct rt_mutex_waiter, tree.entry) : NULL;
		ok = ok && w && w->lock == g && w->task == a[TDP_HIGH].p && !rb_next(node);
	} else {
		ok = ok && !rt_mutex_has_waiters(g);
	}
	raw_spin_unlock_irqrestore(&g->wait_lock, flags);
	return ok;
}

static bool reader_prio(int id, bool selected, struct tdp_sample *v)
{
	struct task_struct *l = a[id].p;
	unsigned long flags;
	bool ok;

	if (!raw_spin_trylock_irqsave(&l->pi_lock, flags))
		return false;
	ok = l->policy == SCHED_NORMAL && !l->rt_priority &&
		l->normal_prio == 120 && !l->pi_blocked_on;
	if (selected) {
		struct rt_mutex_waiter *w;

		w = task_has_pi_waiters(l) ? task_top_pi_waiter(l) : NULL;
		v->base = l->normal_prio;
		v->pi = l->prio;
		ok = ok && v->pi == 19 && l->pi_top_task == a[TDP_HIGH].p &&
			w && w->task == a[TDP_HIGH].p && w->lock == &target.bank.slots[id].guard;
	} else {
		other1 = l->prio;
		ok = ok && other1 == 120 && !l->pi_top_task && !task_has_pi_waiters(l);
	}
	raw_spin_unlock_irqrestore(&l->pi_lock, flags);
	return ok;
}

static bool tdp_window(int id)
{
	return smp_load_acquire(&attempted) && !smp_load_acquire(&entered) &&
		smp_load_acquire(&a[TDP_L1].phase) == TDP_HELD &&
		smp_load_acquire(&a[TDP_L0].phase) == (id == TDP_L0 ? TDP_HELD : TDP_RESTORED);
}

static bool witness(int id)
{
	struct tdp_sample v = { };
	unsigned long flags;
	bool ok;
	int i;

	if (!tdp_window(id) || !writer_waits(id) || !guard_queue(id, true) ||
	    !guard_queue(id ^ 1, false) || !reader_prio(id, true, &v) ||
	    (id == TDP_L0 && !reader_prio(TDP_L1, false, &v)))
		return false;
	if (!raw_spin_trylock_irqsave(&target.bank.register_lock, flags))
		return false;
	v.live = target.bank.live;
	v.observed = target.bank.observed;
	v.count = atomic_read(&target.backend.rwbase.readers);
	/* The writer's original two-slot lease persists through guard 1. */
	ok = v.live == (id == TDP_L0 ? 3 : 2) && v.observed == 3 &&
		v.count == (id == TDP_L0 ? 2 : 1) &&
		rt_mutex_owner(&target.backend.rwbase.rtmutex) == a[TDP_HIGH].p &&
		!READ_ONCE(target.backend.write_owner);
	for (i = TDP_L0; ok && i <= TDP_L1; ++i) {
		struct proj63_rwsem_reader *s = &target.bank.slots[i];
		struct task_struct *owner = i < id ? NULL : a[i].p;

		ok = s->task == owner && s->depth == !!owner &&
			!READ_ONCE(s->retiring) && rt_mutex_owner(&s->guard) == owner;
	}
	raw_spin_unlock_irqrestore(&target.bank.register_lock, flags);
	if (!ok || !tdp_window(id))
		return false;
	tdp_samples[id] = v;
	return true;
}

static bool before_cut(struct completion *c, unsigned long cut)
{
	unsigned long now = jiffies;

	return time_before(now, cut) && wait_for_completion_timeout(c, cut - now);
}

static bool tdp_run_once(void)
{
	unsigned long cut = jiffies + HZ;
	int i;

	if (raw_smp_processor_id() != 0 || current->nr_cpus_allowed != 1)
		return false;
	for (i = TDP_L0; i < TDP_NACTORS; ++i)
		if (!before_cut(&a[i].ready, cut))
			return false;

	cut = jiffies + HZ;
	for (i = TDP_L0; i <= TDP_L1; ++i) {
		complete(&a[i].go);
		while (smp_load_acquire(&a[i].phase) == TDP_INITIAL &&
		       !completion_done(&a[i].done) && time_before(jiffies, cut))
			usleep_range(50, 100);
		if (time_after_eq(jiffies, cut) || smp_load_acquire(&a[i].phase) != TDP_HELD ||
		    smp_load_acquire(&a[TDP_L0].phase) != TDP_HELD)
			return false;
	}
	complete(&a[TDP_HIGH].go);
	for (i = TDP_L0; i <= TDP_L1; ++i) {
		while (time_before(jiffies, cut) &&
		       smp_load_acquire(&a[i].phase) == TDP_HELD &&
		       !completion_done(&a[TDP_HIGH].done)) {
			if (witness(i))
				break;
			usleep_range(50, 100);
		}
		if (time_after_eq(jiffies, cut) || !tdp_samples[i].observed)
			return false;
	}
	return true;
}

static int __init tdp_init(void)
{
	cpumask_t saved;
	unsigned long cut;
	int i, n = 0;
	bool ok = true, drained = true;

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
	for (i = TDP_L0; i < TDP_NACTORS; ++i) {
		struct sched_param sp = { .sched_priority = i == TDP_HIGH ? 80 : 0 };
		struct task_struct *p;

		init_completion(&a[i].ready);
		init_completion(&a[i].go);
		init_completion(&a[i].done);
		p = kthread_create(tdp_actor_fn, &a[i], "p63tdp/%d", i);
		if (IS_ERR(p)) {
			ok = false;
			break;
		}
		a[i].p = get_task_struct(p);
		++n;
		kthread_bind(p, i + 1);
		if (sched_setscheduler_nocheck(p, i == TDP_HIGH ? SCHED_FIFO : SCHED_NORMAL, &sp)) {
			ok = false;
			break;
		}
	}
	for (i = TDP_L0; i < n; ++i)
		wake_up_process(a[i].p);
	ok = ok && n == TDP_NACTORS && tdp_run_once();
	if (!ok) {
		WRITE_ONCE(abort_start, true);
		for (i = TDP_L0; i < n; ++i)
			complete_all(&a[i].go);
	}
	cut = jiffies + 2 * HZ;
	for (i = TDP_L0; i < n; ++i)
		if (!before_cut(&a[i].done, cut))
			drained = false;
	/* Static state and task refs remain valid on a drain timeout. */
	if (drained)
		for (i = TDP_L0; i < n; ++i)
			if (kthread_stop_put(a[i].p))
				ok = false;
	if (set_cpus_allowed_ptr(current, &saved))
		ok = false;
	if (!drained || !ok || !a[TDP_L0].ok || !a[TDP_L1].ok || !a[TDP_HIGH].ok ||
	    a[TDP_L0].phase != TDP_RESTORED || a[TDP_L1].phase != TDP_RESTORED ||
	    a[TDP_L0].work != 880803841U || a[TDP_L1].work != 754974722U ||
	    attempted != 1 || entered != 1 || payload != 42 || !clean())
		goto hold;
	pr_info("P63TDP END cpus=1,2,3 queue0=H donor0=H bank0=%u,%u,%d prio0=%d,%d,%d "
		"other1=%d queue1=H donor1=H bank1=%u,%u,%d prio1=%d,%d,%d "
		"exclusive=1 data=%u work0=%u work1=%u clean=1\n",
		tdp_samples[0].live, tdp_samples[0].observed, tdp_samples[0].count,
		tdp_samples[0].base, tdp_samples[0].pi, a[TDP_L0].post, other1,
		tdp_samples[1].live, tdp_samples[1].observed, tdp_samples[1].count,
		tdp_samples[1].base, tdp_samples[1].pi, a[TDP_L1].post, payload, a[TDP_L0].work, a[TDP_L1].work);
	return 0;
hold:
	pr_info("P63TDP HOLD\n");
	return -EIO;
}
late_initcall_sync(tdp_init);
