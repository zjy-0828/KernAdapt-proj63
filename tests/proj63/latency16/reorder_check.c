// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt diagnostic for unassisted two-reader guard ordering.
 * CPU0 observes actual PI dependencies. No synthetic waiter, dispatch
 * helper or control operation on the gate. Do not use as a timing run.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if defined(PROJ63_GUARD_ASSIST_AVAILABLE) && defined(PROJ63_RWSEM_ASSIST_AVAILABLE) && \
    !defined(CONFIG_PREEMPT_RT)
#include "rtmutex_common.h"

enum role { L0, L1, MEDIUM, WRITER, NROLE };
enum scenario { M_ON_L0, M_ON_L1, M_PENDING_L1 };
static const int fifo[] = { 10, 10, 40, 80 };

struct actor {
	struct task_struct *task;
	struct completion ready, start, done;
	int id, base;
	bool entered, boosted, release, pending;
};

static struct actor team[NROLE];
static struct proj63_thread_rwlock_reader typed_lock;
static struct rw_semaphore rw;
static struct proj63_rwsem_reader_bank rw_bank;
static struct rw_semaphore *sem;
static struct proj63_rwsem_reader_bank *bank;
static atomic_t inside, writes;
static int scenario, first, stage;
static bool enabled, typed;

#define CHECK(cond) do { if (!(cond)) panic("P63ORDER FAIL typed=%d case=%d stage=%d line=%d", \
		typed, scenario, stage, __LINE__); } while (0)

static int __init select_order(char *arg)
{
	enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.ordercheck=", select_order);

static void wait_event_done(struct completion *c)
{
	CHECK(wait_for_completion_timeout(c, 5 * HZ));
}

static int placement(int id)
{
	return id == MEDIUM ? first + 1 : id == WRITER ? 3 : id + 1;
}

static void await_flag(bool *flag)
{
	ktime_t limit = ktime_add_ms(ktime_get(), 250);

	while (!smp_load_acquire(flag)) {
		CHECK(ktime_before(ktime_get(), limit));
		cpu_relax();
	}
}

static void take_write(void)
{
	if (typed)
		proj63_thread_reader_write_lock(&typed_lock);
	else
		down_write(sem);
}

static void drop_write(void)
{
	if (typed)
		proj63_thread_reader_write_unlock(&typed_lock);
	else
		up_write(sem);
}

static void run_reader(struct actor *a)
{
	bool hold = scenario == M_PENDING_L1 && a->id == L1;
	unsigned long before;
	ktime_t limit;

	if (typed)
		proj63_thread_reader_read_lock(&typed_lock);
	else
		down_read(sem);
	CHECK(preemptible() && atomic_inc_return(&inside) == a->id + 1);
	CHECK(bank->slots[a->id].task == current);
	CHECK(rt_mutex_owner(&bank->slots[a->id].guard) == current);
	before = current->nvcsw;
	limit = ktime_add_ms(ktime_get(), hold ? 100 : 750);
	/* Only this diagnostic widens the interval between the incoming
	 * reschedule request and the actual context switch. IRQs stay on.
	 * CPU0 releases this section after checking H's real waiter.
	 */
	if (hold)
		preempt_disable();
	smp_store_release(&a->entered, true);
	while (!smp_load_acquire(&a->release)) {
		if (hold && !READ_ONCE(a->pending) && test_tsk_need_resched(current))
			smp_store_release(&a->pending, true);
		if (!READ_ONCE(a->boosted) && READ_ONCE(current->prio) == team[WRITER].base)
			smp_store_release(&a->boosted, true);
		CHECK(ktime_before(ktime_get(), limit));
		cpu_relax();
	}
	if (hold)
		preempt_enable();
	CHECK(preemptible() && before == current->nvcsw);
	CHECK(READ_ONCE(current->prio) == team[WRITER].base);
	CHECK(atomic_dec_return(&inside) >= 0);
	if (typed)
		proj63_thread_reader_read_unlock(&typed_lock);
	else
		up_read(sem);
}

static bool clean(struct task_struct *t, int base)
{
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&t->pi_lock, flags);
	ok = t->prio == base && t->normal_prio == base && !t->pi_blocked_on &&
	     !task_has_pi_waiters(t) && !t->pi_top_task;
	raw_spin_unlock_irqrestore(&t->pi_lock, flags);
	return ok;
}

static int worker(void *arg)
{
	struct actor *a = arg;

	CHECK(raw_smp_processor_id() == placement(a->id));
	CHECK(clean(current, a->base));
	complete(&a->ready);
	wait_event_done(&a->start);
	if (a->id <= L1) {
		run_reader(a);
	} else if (a->id == MEDIUM) {
		ktime_t limit = ktime_add_ms(ktime_get(), 750);

		smp_store_release(&a->entered, true);
		while (!smp_load_acquire(&a->release)) {
			CHECK(ktime_before(ktime_get(), limit));
			cpu_relax();
		}
	} else {
		/* H never waits on a controller completion after gate entry. */
		take_write();
		CHECK(preemptible() && !atomic_cmpxchg(&inside, 0, 100));
		CHECK(rt_mutex_owner(&sem->rwbase.rtmutex) == current);
		CHECK(atomic_read(&sem->rwbase.readers) == WRITER_BIAS);
		CHECK(atomic_inc_return(&writes) == 1);
		CHECK(atomic_cmpxchg(&inside, 100, 0) == 100);
		drop_write();
	}
	CHECK(clean(current, a->base));
	complete(&a->done);
	return 0;
}

static void prepare(int id)
{
	struct actor *a = &team[id];
	struct sched_param param = { .sched_priority = fifo[id] };
	struct task_struct *t;
	ktime_t limit;

	*a = (struct actor){ .id = id, .base = MAX_RT_PRIO - 1 - fifo[id] };
	init_completion(&a->ready);
	init_completion(&a->start);
	init_completion(&a->done);
	t = kthread_create(worker, a, "p63order/%d", id);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, placement(id));
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	wait_event_done(&a->ready);
	/* M must actually be off CPU before either reader is launched. */
	limit = ktime_add_ms(ktime_get(), 250);
	while (smp_load_acquire(&t->on_cpu) || !(READ_ONCE(t->__state) & TASK_UNINTERRUPTIBLE)) {
		CHECK(ktime_before(ktime_get(), limit));
		cpu_relax();
	}
}

static bool running(struct task_struct *t)
{
	return task_is_running(t) && READ_ONCE(t->on_cpu) && task_curr(t) &&
	       sched_task_on_rq(t);
}

static bool precondition(void)
{
	struct task_struct *r = team[first].task;
	struct task_struct *other = team[1 - first].task;
	struct task_struct *m = team[MEDIUM].task;

	if (!running(other) || test_tsk_need_resched(other) ||
	    !task_is_running(r) || !sched_task_on_rq(r) ||
	    !task_is_running(m) || !sched_task_on_rq(m) ||
	    task_cpu(m) != task_cpu(r) || READ_ONCE(m->prio) != team[MEDIUM].base ||
	    READ_ONCE(r->prio) != team[first].base || READ_ONCE(other->prio) != team[1 - first].base)
		return false;
	if (scenario == M_PENDING_L1)
		return smp_load_acquire(&team[first].pending) && running(r) &&
		       test_tsk_need_resched(r) && !READ_ONCE(m->on_cpu) &&
		       !smp_load_acquire(&team[MEDIUM].entered);
	return !READ_ONCE(r->on_cpu) && !task_curr(r) && running(m) &&
	       smp_load_acquire(&team[MEDIUM].entered);
}

/* Hold only one guard wait_lock at a time. Neither reader can release
 * until the controller has observed its own donation. H's waiter lives
 * only inside this locked snapshot and never escapes onto CPU0.
 */
static bool guard_state(int id, bool donation, bool released)
{
	struct rt_mutex_base *g = &bank->slots[id].guard;
	struct task_struct *owner = team[id].task, *h = team[WRITER].task;
	struct rt_mutex_waiter *w;
	unsigned long flags;
	bool ok = false;

	raw_spin_lock_irqsave(&g->wait_lock, flags);
	if (released) {
		ok = !rt_mutex_owner(g) && !rt_mutex_has_waiters(g) &&
		     !READ_ONCE(bank->slots[id].task);
		goto out;
	}
	if (rt_mutex_owner(g) != owner || READ_ONCE(bank->slots[id].task) != owner ||
	    rt_mutex_has_waiters(g) != donation)
		goto out;
	if (!donation) {
		ok = clean(owner, team[id].base);
		goto out;
	}
	w = rt_mutex_top_waiter(g);
	if (w->task != h || w->lock != g || rb_next(&w->tree.entry) ||
	    w->tree.prio != team[WRITER].base || READ_ONCE(h->pi_blocked_on) != w)
		goto out;
	raw_spin_lock(&owner->pi_lock);
	ok = owner->prio == team[WRITER].base && owner->normal_prio == team[id].base &&
	     task_has_pi_waiters(owner) && task_top_pi_waiter(owner) == w &&
	     owner->pi_top_task == h && w->pi_tree.prio == team[WRITER].base;
	raw_spin_unlock(&owner->pi_lock);
out:
	raw_spin_unlock_irqrestore(&g->wait_lock, flags);
	return ok;
}

static void expect_donation(int id, bool second)
{
	ktime_t limit = ktime_add_ms(ktime_get(), 250);
	struct task_struct *m = team[MEDIUM].task;

	for (;;) {
		CHECK(ktime_before(ktime_get(), limit));
		CHECK(!atomic_read(&writes));
		if (smp_load_acquire(&team[id].boosted) &&
		    rt_mutex_owner(&sem->rwbase.rtmutex) == team[WRITER].task &&
		    atomic_read(&sem->rwbase.readers) == (second ? 1 : 2) &&
		    guard_state(id, true, false) && guard_state(1 - id, false, second) &&
		    running(team[id].task) && READ_ONCE(m->prio) == team[MEDIUM].base &&
		    sched_task_on_rq(m) && task_is_running(m) &&
		    (second ? clean(team[first].task, team[first].base) : !READ_ONCE(m->on_cpu)))
			break;
		cpu_relax();
	}
	CHECK(atomic_read(&inside) == (second ? 1 : 2));
	if (!second)
		CHECK(!smp_load_acquire(&team[1 - id].boosted));
}

static void run_case(int which, bool local)
{
	ktime_t limit;
	int i;

	scenario = which;
	stage = 0;
	first = which == M_ON_L0 ? L0 : L1;
	CHECK(!bank->progress.assist && sem->read_progress == &bank->progress);
	if (local) {
		CHECK(!proj63_rwsem_assist_start(sem, bank, 2));
		CHECK(bank->progress.assist);
	}
	atomic_set(&inside, 0);
	atomic_set(&writes, 0);
	for (i = 0; i < NROLE; i++)
		prepare(i);
	for (i = L0; i <= L1; i++) {
		complete(&team[i].start);
		await_flag(&team[i].entered);
	}
	stage = 1;
	complete(&team[MEDIUM].start);
	limit = ktime_add_ms(ktime_get(), 200);
	while (!precondition()) {
		CHECK(ktime_before(ktime_get(), limit));
		cpu_relax();
	}
	stage = 2;
	complete(&team[WRITER].start);
	expect_donation(first, false);
	stage = 3;
	smp_store_release(&team[first].release, true);
	expect_donation(1 - first, true);
	stage = 4;
	smp_store_release(&team[1 - first].release, true);
	wait_event_done(&team[WRITER].done);
	/* Keep M runnable through both PI edges and the write acquisition. */
	await_flag(&team[MEDIUM].entered);
	smp_store_release(&team[MEDIUM].release, true);
	for (i = L0; i <= MEDIUM; i++)
		wait_event_done(&team[i].done);
	for (i = 0; i < NROLE; i++)
		CHECK(!kthread_stop_put(team[i].task));
	stage = 5;
	CHECK(atomic_read(&writes) == 1 && !atomic_read(&inside));
	if (local)
		CHECK(!proj63_rwsem_assist_stop(sem, bank));
	CHECK(!bank->progress.assist && !bank->progress.sleeping_for_count);
	CHECK(!rt_mutex_base_is_locked(&sem->rwbase.rtmutex));
	CHECK(!rt_mutex_has_waiters(&sem->rwbase.rtmutex));
	CHECK(atomic_read(&sem->rwbase.readers) == READER_BIAS);
	for (i = 0; i < 2; i++) {
		CHECK(!bank->slots[i].task && !bank->slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&bank->slots[i].guard));
		CHECK(!rt_mutex_has_waiters(&bank->slots[i].guard));
	}
	take_write();
	CHECK(rt_mutex_owner(&sem->rwbase.rtmutex) == current);
	drop_write();
	if (local) {
		pr_info("P63SELECT typed=%d case=%d first=%d second=%d jobs=0 restored=1 reusable=1\n",
			typed, which, first, 1 - first);
		return;
	}
	pr_info("P63ORDER typed=%d case=%d medium_cpu=%d pending=%d first=%d second=%d no_service=1 restored=1 reusable=1\n",
		typed, scenario, first + 1, which == M_PENDING_L1, first, 1 - first);
}

static int __init order_check_init(void)
{
	cpumask_t saved;
	int i, kind;

	if (!enabled)
		return 0;
	CHECK(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&rw, &rw_bank);
	proj63_thread_rwlock_reader_init(&typed_lock);
	for (kind = 0; kind < 2; kind++) {
		typed = kind;
		sem = typed ? &typed_lock.backend : &rw;
		bank = typed ? &typed_lock.bank : &rw_bank;
		for (i = M_ON_L0; i <= M_PENDING_L1; i++)
			run_case(i, false);
#ifdef P63_SELECT_CHECK
		for (i = M_ON_L0; i <= M_PENDING_L1; i++)
			run_case(i, true);
#endif
	}
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63ORDER PASS\n");
	return 0;
}
late_initcall(order_check_init);
#endif
