// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt #43 guest diagnostic. Build in kernel/locking with the poll
 * probe. CPU0 observes real mutex waiters. No retry of a missed window.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/mutex.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if defined(CONFIG_PROJ63_MUTEX_PI) && defined(CONFIG_SMP) && !defined(CONFIG_PREEMPT_RT)
#include "rtmutex_common.h"

enum role { LOW, HIGH, NEW_TOP, NACTORS };
enum scenario { RELEASE_RUNNING, PARK_OWNER, REPLACE_TOP };
enum snapshot { POLLING, PARKED, DISPLACED, BOTH_PARKED };
static const int cpu[] = { 1, 3, 4 };
static const int fifo[] = { 10, 80, 90 };

struct actor {
	struct task_struct *task;
	struct completion ready, start, held, release, done;
	int id, base, order;
	unsigned long sleeps;
};

static struct actor team[NACTORS];
static DEFINE_MUTEX(subject);
static atomic_t inside, sequence, skipped, normal, fault;
static bool enabled, leave_spin;
static int trial, stage;

#define CHECK(x) do { if (!(x)) panic("P63SPIN FAIL case=%d stage=%d line=%d skip=%d wake=%d fault=%d", \
			trial, stage, __LINE__, atomic_read(&skipped), \
			atomic_read(&normal), atomic_read(&fault)); } while (0)

static int __init spin_select(char *arg)
{
	enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.spincheck=", spin_select);

/* Called under wait_lock. No logging, lock acquisition or retained waiter.
 * The owner field may have been cleared already, so identify the outgoing
 * owner by current. Only this mutex belongs to the test.
 */
void p63_poll_event(struct rt_mutex_base *lock, bool skip);
void p63_poll_event(struct rt_mutex_base *lock, bool skip)
{
	struct rt_mutex_waiter *w;
	int target = HIGH;

	if (lock != &subject.rtmutex)
		return;
	if (current == team[LOW].task) {
		if (trial == REPLACE_TOP)
			target = NEW_TOP;
	} else if (trial != REPLACE_TOP || current != team[NEW_TOP].task) {
		atomic_set(&fault, 1);
		return;
	}
	if (!rt_mutex_has_waiters(lock)) {
		atomic_set(&fault, 2);
		return;
	}
	w = rt_mutex_top_waiter(lock);
	if (w->task != team[target].task || w->proj63_polling != skip ||
	    skip != (trial == RELEASE_RUNNING) ||
	    (skip && READ_ONCE(w->task->__state) != TASK_RUNNING))
		atomic_set(&fault, 3);
	atomic_inc(skip ? &skipped : &normal);
}

static void await_event(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, 5 * HZ));
}

static void restored(struct actor *a)
{
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&current->pi_lock, flags);
	ok = current->prio == a->base && current->normal_prio == a->base &&
	     !current->pi_blocked_on && !current->pi_top_task &&
	     !task_has_pi_waiters(current);
	raw_spin_unlock_irqrestore(&current->pi_lock, flags);
	CHECK(ok);
}

static int worker(void *arg)
{
	struct actor *a = arg;
	unsigned long before;
	ktime_t until;

	a->base = current->normal_prio;
	CHECK(a->base == MAX_RT_PRIO - 1 - fifo[a->id] && current->prio == a->base);
	CHECK(raw_smp_processor_id() == cpu[a->id]);
	complete(&a->ready);
	await_event(&a->start);
	before = current->nvcsw;
	mutex_lock(&subject);
	a->sleeps = current->nvcsw - before;
	CHECK(rt_mutex_owner(&subject.rtmutex) == current);
	CHECK(!READ_ONCE(current->pi_blocked_on));
	CHECK(!atomic_cmpxchg(&inside, 0, a->id + 1));
	a->order = atomic_inc_return(&sequence);
	complete(&a->held);
	if (a->id == LOW) {
		until = ktime_add_ms(ktime_get(), 1000);
		while (!smp_load_acquire(&leave_spin)) {
			CHECK(ktime_before(ktime_get(), until));
			cpu_relax();
		}
		if (trial != RELEASE_RUNNING)
			await_event(&a->release);
	} else if (a->id == NEW_TOP) {
		await_event(&a->release);
	}
	CHECK(rt_mutex_owner(&subject.rtmutex) == current);
	CHECK(atomic_cmpxchg(&inside, a->id + 1, 0) == a->id + 1);
	mutex_unlock(&subject);
	restored(a);
	complete(&a->done);
	return 0;
}

static void prepare(int id)
{
	struct actor *a = &team[id];
	struct sched_param param = { .sched_priority = fifo[id] };
	struct task_struct *t;

	*a = (struct actor){ .id = id };
	init_completion(&a->ready);
	init_completion(&a->start);
	init_completion(&a->held);
	init_completion(&a->release);
	init_completion(&a->done);
	t = kthread_create(worker, a, "p63spin/%d", id);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, cpu[id]);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	await_event(&a->ready);
}

static bool parked(struct task_struct *t)
{
	return !smp_load_acquire(&t->on_cpu) &&
	       (READ_ONCE(t->__state) & TASK_UNINTERRUPTIBLE);
}

/* Sample the PI tree under the owner's pi_lock nested inside wait_lock.
 * In DISPLACED, H must rearm and park while L is still running. Only
 * then may L park and force the new top to stop spinning as well.
 */
static bool snapshot(int mode)
{
	struct rt_mutex_base *lock = &subject.rtmutex;
	struct task_struct *l = team[LOW].task, *h = team[HIGH].task;
	bool pair = mode == DISPLACED || mode == BOTH_PARKED;
	struct actor *first = &team[pair ? NEW_TOP : HIGH];
	struct rt_mutex_waiter *top, *w;
	struct rb_node *next;
	unsigned long flags;
	bool ok = false;

	raw_spin_lock_irqsave(&lock->wait_lock, flags);
	if (rt_mutex_owner(lock) != l || !rt_mutex_has_waiters(lock))
		goto out;
	top = rt_mutex_top_waiter(lock);
	if (top->task != first->task || top->lock != lock ||
	    top->tree.prio != first->base || READ_ONCE(first->task->pi_blocked_on) != top)
		goto out;
	next = rb_next(&top->tree.entry);
	if (!!next != pair)
		goto out;
	w = top;
	if (pair) {
		w = rb_entry(next, struct rt_mutex_waiter, tree.entry);
		if (rb_next(next) || top->proj63_polling ||
		    (mode == BOTH_PARKED && !parked(top->task)))
			goto out;
	}
	if (w->task != h || w->lock != lock || w->tree.prio != team[HIGH].base ||
	    READ_ONCE(h->pi_blocked_on) != w || w->proj63_polling != (mode == POLLING))
		goto out;
	if (mode == POLLING) {
		if (READ_ONCE(h->__state) != TASK_RUNNING || !READ_ONCE(h->on_cpu))
			goto out;
	} else if (!parked(h)) {
		goto out;
	}
	if ((mode == PARKED || mode == BOTH_PARKED) ? !parked(l) : !READ_ONCE(l->on_cpu))
		goto out;
	raw_spin_lock(&l->pi_lock);
	ok = l->prio == first->base && l->normal_prio == team[LOW].base &&
	     task_has_pi_waiters(l) && task_top_pi_waiter(l) == top &&
	     l->pi_top_task == first->task && top->pi_tree.prio == first->base;
	raw_spin_unlock(&l->pi_lock);
out:
	raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
	return ok;
}

static void expect_snapshot(int mode)
{
	ktime_t limit = ktime_add_ms(ktime_get(), 250);

	while (!snapshot(mode)) {
		CHECK(ktime_before(ktime_get(), limit));
		cpu_relax();
	}
	CHECK(atomic_read(&inside) == LOW + 1 && atomic_read(&sequence) == 1);
}

static void run_case(int which)
{
	int i, nr = which == REPLACE_TOP ? NACTORS : 2;
	struct actor *l = &team[LOW], *h = &team[HIGH], *x = &team[NEW_TOP];

	trial = which;
	stage = 0;
	leave_spin = false;
	atomic_set(&fault, 0);
	atomic_set(&skipped, 0);
	atomic_set(&normal, 0);
	atomic_set(&sequence, 0);
	for (i = 0; i < nr; i++)
		prepare(i);
	complete(&l->start);
	await_event(&l->held);
	stage = 1;
	complete(&h->start);
	expect_snapshot(POLLING);
	stage = 2;
	if (which == REPLACE_TOP) {
		complete(&x->start);
		expect_snapshot(DISPLACED);
	}
	smp_store_release(&leave_spin, true);
	stage = 3;
	if (which != RELEASE_RUNNING) {
		expect_snapshot(which == REPLACE_TOP ? BOTH_PARKED : PARKED);
		complete(&l->release);
	}
	await_event(&l->done);
	CHECK(!atomic_read(&fault) && l->order == 1);
	stage = 4;
	if (which == REPLACE_TOP) {
		await_event(&x->held);
		CHECK(x->order == 2 && x->sleeps && atomic_read(&inside) == NEW_TOP + 1);
		CHECK(rt_mutex_owner(&subject.rtmutex) == x->task);
		CHECK(atomic_read(&sequence) == 2);
		complete(&x->release);
		await_event(&x->done);
	}
	await_event(&h->done);
	CHECK(h->order == nr && (which == RELEASE_RUNNING ? !h->sleeps : h->sleeps > 0));
	CHECK(!atomic_read(&fault));
	CHECK(atomic_read(&skipped) == (which == RELEASE_RUNNING));
	CHECK(atomic_read(&normal) == (which == RELEASE_RUNNING ? 0 : nr - 1));
	stage = 5;
	for (i = 0; i < nr; i++)
		CHECK(!kthread_stop_put(team[i].task));
	CHECK(!atomic_read(&inside) && atomic_read(&sequence) == nr);
	CHECK(!mutex_is_locked(&subject) && !rt_mutex_has_waiters(&subject.rtmutex));
	CHECK(mutex_trylock(&subject));
	CHECK(rt_mutex_owner(&subject.rtmutex) == current);
	mutex_unlock(&subject);
	pr_info("P63SPIN case=%d polling=1 displaced=%d skip=%d wake=%d h_nv=%lu h_order=%d restored=1 reusable=1\n",
		which, which == REPLACE_TOP, atomic_read(&skipped), atomic_read(&normal),
		h->sleeps, h->order);
}

static int __init spin_check_init(void)
{
	cpumask_t saved;
	int i;

	if (!enabled)
		return 0;
	CHECK(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	for (i = RELEASE_RUNNING; i <= REPLACE_TOP; i++)
		run_case(i);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63SPIN PASS\n");
	return 0;
}
late_initcall(spin_check_init);
#endif
