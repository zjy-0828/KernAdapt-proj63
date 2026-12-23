// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, Linux 6.18 guest diagnostic. Build in kernel/locking.
 * CPU0 coordinates, CPU1 owns A, CPU2 owns B and blocks on A, CPUs 3/4
 * contend on B. Only real public mutex operations create the PI edges.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if defined(CONFIG_PROJ63_MUTEX_PI) && defined(CONFIG_SMP) && !defined(CONFIG_PREEMPT_RT)
#include "rtmutex_common.h"

enum role { OWNER_A, BRIDGE, SECOND, HIGHEST, NR_ROLES };
enum trial { HANDOFF, WITHDRAW_BOTH, OWNER_RETRY, OWNER_SLEEP };
static const int fifo[] = { 10, 20, 55, 80 };

struct actor {
	struct task_struct *task;
	struct completion ready, start, acquired, release, done;
	int id, base, final, rc, order, after_a;
};

static struct actor team[NR_ROLES];
static DEFINE_MUTEX(lock_a);
static DEFINE_MUTEX(lock_b);
static atomic_t a_inside, b_inside, sequence;
static bool enabled, park_owner;
static int trial, phase;

#define LIMIT (5 * HZ)
#define CHECK(x) do { if (!(x)) panic("P63CHAIN FAIL case=%d phase=%d line=%d", \
				     trial, phase, __LINE__); } while (0)

static int __init chain_select(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.chaincheck=", chain_select);

static void await_event(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, LIMIT));
}

static void enter_lock(struct mutex *lock, atomic_t *inside, int id)
{
	CHECK(rt_mutex_owner(&lock->rtmutex) == current);
	CHECK(!READ_ONCE(current->pi_blocked_on));
	CHECK(!atomic_cmpxchg(inside, 0, id + 1));
}

static void leave_lock(struct mutex *lock, atomic_t *inside, int id)
{
	CHECK(rt_mutex_owner(&lock->rtmutex) == current);
	CHECK(atomic_cmpxchg(inside, id + 1, 0) == id + 1);
	mutex_unlock(lock);
}

static void restored(struct actor *a)
{
	unsigned long flags;
	bool clear;

	raw_spin_lock_irqsave(&current->pi_lock, flags);
	a->final = current->prio;
	clear = !current->pi_blocked_on && !task_has_pi_waiters(current) &&
		!current->pi_top_task && current->normal_prio == a->base;
	raw_spin_unlock_irqrestore(&current->pi_lock, flags);
	CHECK(clear && a->final == a->base);
}

static int actor_cpu(int id)
{
#ifdef P63_LATE_OWNER_CHECK
	if (trial >= OWNER_RETRY && id == SECOND)
		return 1;
#endif
	return id + 1;
}

#ifdef P63_LATE_OWNER_CHECK
/* Only the bridge on A writes these observations. Never take a second
 * lock or sleep inside the observer, including the wait_lock site.
 */
static bool observed[4], resume_bridge, stop_medium;
void p63_owner_event(struct rt_mutex_base *lock, unsigned int event);
void p63_owner_event(struct rt_mutex_base *lock, unsigned int event)
{
	unsigned long until;

	if (lock != &lock_a.rtmutex || trial < OWNER_RETRY ||
	    current != team[BRIDGE].task)
		return;
	CHECK(event < ARRAY_SIZE(observed));
	smp_store_release(&observed[event], true);
	if (event != 1 || trial != OWNER_RETRY)
		return;
	until = jiffies + LIMIT;
	while (!smp_load_acquire(&resume_bridge)) {
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
}

static void wait_observed(unsigned int event)
{
	unsigned long until = jiffies + LIMIT;

	while (!smp_load_acquire(&observed[event])) {
		CHECK(time_before(jiffies, until));
		usleep_range(10, 30);
	}
}
#endif

static int worker(void *arg)
{
	struct actor *a = arg;
	unsigned long until;

	a->base = current->normal_prio;
	CHECK(current->prio == a->base && a->base == MAX_RT_PRIO - 1 - fifo[a->id]);
	CHECK(raw_smp_processor_id() == actor_cpu(a->id));
	if (a->id == HIGHEST || (a->id == SECOND && trial == WITHDRAW_BOTH))
		allow_signal(SIGUSR1);
	complete(&a->ready);
	await_event(&a->start);
	switch (a->id) {
	case OWNER_A:
		mutex_lock(&lock_a);
		enter_lock(&lock_a, &a_inside, a->id);
		complete(&a->acquired);
		if (trial != WITHDRAW_BOTH) {
			/* A runnable remote holder permits X's optimistic spin.
			 * No other actor or controller shares this CPU.
			 */
			until = jiffies + LIMIT;
			while (!smp_load_acquire(&park_owner)) {
				CHECK(time_before(jiffies, until));
				cpu_relax();
			}
		}
		await_event(&a->release);
		leave_lock(&lock_a, &a_inside, a->id);
		break;
	case BRIDGE:
		mutex_lock(&lock_b);
		enter_lock(&lock_b, &b_inside, a->id);
		mutex_lock(&lock_a);
		enter_lock(&lock_a, &a_inside, a->id);
		CHECK(rt_mutex_owner(&lock_b.rtmutex) == current);
		a->order = atomic_inc_return(&sequence);
		leave_lock(&lock_a, &a_inside, a->id);
		a->after_a = READ_ONCE(current->prio);
		complete(&a->acquired);
		await_event(&a->release);
		leave_lock(&lock_b, &b_inside, a->id);
		break;
	default:
#ifdef P63_LATE_OWNER_CHECK
		if (trial >= OWNER_RETRY && a->id == SECOND) {
			/* A real FIFO55 interferer on the owner's CPU. */
			until = jiffies + LIMIT;
			complete(&a->acquired);
			while (!smp_load_acquire(&stop_medium)) {
				CHECK(time_before(jiffies, until));
				cpu_relax();
			}
			break;
		}
#endif
		if (a->id == SECOND && trial == HANDOFF)
			mutex_lock(&lock_b);
		else
			a->rc = mutex_lock_interruptible(&lock_b);
		if (!a->rc) {
			enter_lock(&lock_b, &b_inside, a->id);
			a->order = atomic_inc_return(&sequence);
			complete(&a->acquired);
			await_event(&a->release);
			leave_lock(&lock_b, &b_inside, a->id);
		}
	}
	restored(a);
	complete(&a->done);
	return 0;
}

static void prepare(int id)
{
	struct sched_param param = { .sched_priority = fifo[id] };
	struct actor *a = &team[id];
	struct task_struct *t;

	*a = (struct actor){ .id = id };
	init_completion(&a->ready);
	init_completion(&a->start);
	init_completion(&a->acquired);
	init_completion(&a->release);
	init_completion(&a->done);
	t = kthread_create(worker, a, "p63chain/%d", id);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, actor_cpu(id));
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	await_event(&a->ready);
}

/* Validate the gate tree and its owner's separate PI tree. Never hold
 * both mutexes' internal locks together. Stack nodes stay under wait_lock.
 * The controller holds the public release barriers between snapshots.
 */
static bool edge(struct mutex *m, int holder, int top, int second, int prio)
{
	struct rt_mutex_base *lock = &m->rtmutex;
	struct task_struct *owner = team[holder].task;
	struct rt_mutex_waiter *w;
	struct rb_node *next;
	unsigned long flags;
	bool ok = false;

	raw_spin_lock_irqsave(&lock->wait_lock, flags);
	if (rt_mutex_owner(lock) != owner || !rt_mutex_has_waiters(lock))
		goto out;
	w = rt_mutex_top_waiter(lock);
	if (w->task != team[top].task || w->lock != lock || w->tree.prio != prio ||
	    READ_ONCE(w->task->pi_blocked_on) != w || READ_ONCE(w->task->prio) != prio)
		goto out;
#ifdef PROJ63_SINGLE_REQUEUE
	if (w->proj63_plain_mutex !=
	    (top == BRIDGE || (top == SECOND && trial == HANDOFF)))
		goto out;
#endif
	next = rb_next(&w->tree.entry);
	if (second >= 0) {
		struct rt_mutex_waiter *other;

		if (!next)
			goto out;
		other = rb_entry(next, struct rt_mutex_waiter, tree.entry);
		if (other->task != team[second].task || other->lock != lock ||
		    READ_ONCE(other->task->pi_blocked_on) != other ||
		    other->tree.prio != team[second].base || rb_next(next))
			goto out;
	} else if (next) {
		goto out;
	}

	raw_spin_lock(&owner->pi_lock);
	ok = owner->prio == prio && owner->normal_prio == team[holder].base &&
	     task_has_pi_waiters(owner) && task_top_pi_waiter(owner) == w &&
	     owner->pi_top_task == w->task && w->pi_tree.prio == prio;
	raw_spin_unlock(&owner->pi_lock);
out:
	raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
	return ok;
}

static void expect_chain(int donor, int second)
{
	int prio = team[donor].base;
	unsigned long until = jiffies + LIMIT;

	for (;;) {
		CHECK(time_before(jiffies, until));
		if (edge(&lock_a, OWNER_A, BRIDGE, -1, prio) &&
		    (donor == BRIDGE || edge(&lock_b, BRIDGE, donor, second, prio)))
			break;
		usleep_range(50, 150);
	}
	CHECK(atomic_read(&a_inside) == OWNER_A + 1 &&
	      atomic_read(&b_inside) == BRIDGE + 1 && !atomic_read(&sequence));
	CHECK(rt_mutex_owner(&lock_b.rtmutex) == team[BRIDGE].task);
	pr_info("P63CHAIN edge case=%d phase=%d donor=%d owner_prio=%d bridge_prio=%d next=%d\n",
		trial, phase, donor, READ_ONCE(team[OWNER_A].task->prio),
		READ_ONCE(team[BRIDGE].task->prio), second);
}

/* rtmutex_spin_on_owner() does not test signals. Keep A owned while
 * its owner parks, then confirm that the blocked chain has switched out.
 */
static void park_chain(void)
{
	unsigned long until = jiffies + LIMIT;
	int i;

	smp_store_release(&park_owner, true);
	for (i = OWNER_A; i < NR_ROLES; i++) {
		struct task_struct *t = team[i].task;

		while (smp_load_acquire(&t->on_cpu) ||
		       !(READ_ONCE(t->__state) & TASK_NORMAL)) {
			CHECK(time_before(jiffies, until));
			usleep_range(50, 150);
		}
	}
}

static void finish(int id, bool cancel)
{
	struct actor *a = &team[id];

	if (cancel)
		CHECK(!send_sig(SIGUSR1, a->task, 1));
	else
		complete(&a->release);
	await_event(&a->done);
	CHECK(a->rc == (cancel ? -EINTR : 0));
	CHECK(!cancel || (!a->order && !completion_done(&a->acquired)));
	CHECK(!kthread_stop_put(a->task));
}

static void check_free(struct mutex *m)
{
	struct rt_mutex_base *lock = &m->rtmutex;
	unsigned long flags;
	bool clear;

	raw_spin_lock_irqsave(&lock->wait_lock, flags);
	clear = !READ_ONCE(lock->owner) && !rt_mutex_has_waiters(lock) &&
		!lock->waiters.rb_leftmost;
	raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
	CHECK(clear && !mutex_is_locked(m));
}

static void run_case(int which)
{
	struct actor *x = &team[BRIDGE], *s = &team[SECOND];
	int i;

	trial = which;
	phase = 0;
	park_owner = false;
	atomic_set(&sequence, 0);
	for (i = 0; i < NR_ROLES; i++)
		prepare(i);
	complete(&team[OWNER_A].start);
	await_event(&team[OWNER_A].acquired);
	phase = 1;
	complete(&x->start);
	expect_chain(BRIDGE, -1);
	phase = 2;
	complete(&s->start);
	expect_chain(SECOND, -1);
	phase = 3;
	complete(&team[HIGHEST].start);
	expect_chain(HIGHEST, SECOND);
	phase = 4;
	park_chain();
	expect_chain(HIGHEST, SECOND);
	finish(HIGHEST, true);
	expect_chain(SECOND, -1);
	if (trial == WITHDRAW_BOTH) {
		phase = 5;
		finish(SECOND, true);
		expect_chain(BRIDGE, -1);
		CHECK(!rt_mutex_has_waiters(&lock_b.rtmutex));
	}
	phase = 6;
	finish(OWNER_A, false);
	await_event(&x->acquired);
	CHECK(x->order == 1 && x->after_a == (trial == HANDOFF ? s->base : x->base));
	check_free(&lock_a);
	if (trial == HANDOFF)
		CHECK(edge(&lock_b, BRIDGE, SECOND, -1, s->base));
	phase = 7;
	finish(BRIDGE, false);
	if (trial == HANDOFF) {
		await_event(&s->acquired);
		CHECK(s->order == 2 && READ_ONCE(s->task->prio) == s->base);
		finish(SECOND, false);
	}
	phase = 8;
	CHECK(atomic_read(&sequence) == (trial == HANDOFF ? 2 : 1));
	CHECK(!atomic_read(&a_inside) && !atomic_read(&b_inside));
	check_free(&lock_a);
	check_free(&lock_b);
	CHECK(mutex_trylock(&lock_b));
	CHECK(mutex_trylock(&lock_a));
	mutex_unlock(&lock_a);
	mutex_unlock(&lock_b);
	check_free(&lock_a);
	check_free(&lock_b);
	pr_info("P63CHAIN case=%d highest_rc=%d second_rc=%d x_after_a=%d x_order=%d second_order=%d restored=1 clean=1 reusable=1\n",
		trial, team[HIGHEST].rc, s->rc, x->after_a, x->order, s->order);
}

#ifdef P63_LATE_OWNER_CHECK
static void late_case(bool parked)
{
	struct actor *l = &team[OWNER_A], *x = &team[BRIDGE];
	struct actor *m = &team[SECOND], *h = &team[HIGHEST];
	unsigned long until;
	int i;

	trial = parked ? OWNER_SLEEP : OWNER_RETRY;
	phase = 0;
	park_owner = resume_bridge = stop_medium = false;
	memset(observed, 0, sizeof(observed));
	atomic_set(&sequence, 0);
	for (i = 0; i < NR_ROLES; i++)
		prepare(i);
	complete(&l->start);
	await_event(&l->acquired);
	complete(&x->start);
	wait_observed(0);
	expect_chain(BRIDGE, -1);
	phase = 1;
	complete(&m->start);
	await_event(&m->acquired);
	wait_observed(1);
	if (parked) {
		wait_observed(3);
		until = jiffies + LIMIT;
		while (smp_load_acquire(&x->task->on_cpu) ||
		       READ_ONCE(x->task->__state) != TASK_UNINTERRUPTIBLE) {
			CHECK(time_before(jiffies, until));
			usleep_range(10, 30);
		}
	}
	phase = 2;
	complete(&h->start);
	expect_chain(HIGHEST, -1);
	until = jiffies + LIMIT;
	while (!task_curr(l->task) || !READ_ONCE(l->task->on_cpu)) {
		CHECK(time_before(jiffies, until));
		usleep_range(10, 30);
	}
	if (!parked) {
		smp_store_release(&resume_bridge, true);
		wait_observed(2);
	}
	CHECK(observed[2] == !parked && observed[3] == parked);
	phase = 3;
	smp_store_release(&stop_medium, true);
	smp_store_release(&park_owner, true);
	finish(OWNER_A, false);
	await_event(&x->acquired);
	CHECK(x->order == 1 && x->after_a == h->base);
	CHECK(edge(&lock_b, BRIDGE, HIGHEST, -1, h->base));
	check_free(&lock_a);
	finish(BRIDGE, false);
	await_event(&h->acquired);
	CHECK(h->order == 2);
	finish(HIGHEST, false);
	finish(SECOND, false);
	CHECK(!atomic_read(&a_inside) && !atomic_read(&b_inside));
	check_free(&lock_a);
	check_free(&lock_b);
	CHECK(mutex_trylock(&lock_b));
	CHECK(mutex_trylock(&lock_a));
	mutex_unlock(&lock_a);
	mutex_unlock(&lock_b);
	pr_info("P63LATEOWNER parked=%u retry=%u restored=1 clean=1 reusable=1\n",
		parked, observed[2]);
}
#endif

static int __init chain_check_init(void)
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
	run_case(HANDOFF);
	run_case(WITHDRAW_BOTH);
#ifdef P63_LATE_OWNER_CHECK
	late_case(false);
	late_case(true);
#endif
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63CHAIN PASS\n");
	return 0;
}
late_initcall(chain_check_init);
#endif
