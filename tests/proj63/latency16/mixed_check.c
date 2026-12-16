// SPDX-License-Identifier: GPL-2.0-only
/* Diagnostic for the one-time reader deferral candidate. Build in kernel/locking. */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#ifdef CONFIG_PROJ63_RWSEM_PI
#include "rtmutex_common.h"

enum role { READ0, WRITE1, READ1, WRITE2, NACTORS };
enum scenario { ONCE_ONLY, TWO_READERS, AGED, DOWNGRADE };
static const int fifo[] = { 20, 65, 25, 80 };
struct actor {
	struct task_struct *task;
	struct completion ready, release, done;
	bool go, acquired, drop;
	int id, order, base, final;
	ktime_t before_drop;
} ____cacheline_aligned;
struct fixture {
	struct rw_semaphore sem;
	struct proj63_rwsem_reader_bank bank;
};
static struct fixture fixtures[4];
static struct actor actors[NACTORS];
static struct rw_semaphore *subject;
static atomic_t order, occupancy;
static bool enabled;
static int test_id, stage;

#define LIMIT (5 * HZ)
#define CHECK(cond) do { if (!(cond)) panic("P63MIXED FAIL case=%d stage=%d line=%d", \
					   test_id, stage, __LINE__); } while (0)

static int __init mixed_select(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.mixedcheck=", mixed_select);

static void await_event(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, LIMIT));
}

/* All actors are bound and runnable before the first timed request.
 * The short start and W1 release handshakes avoid a reschedule in the
 * 2 ms window. We never modify a kernel deadline or force a winner.
 */
static void await_flag(bool *flag)
{
	unsigned long until = jiffies + LIMIT;

	while (!smp_load_acquire(flag)) {
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
}

static int worker(void *arg)
{
	struct actor *a = arg;
	bool reader = a->id == READ0 || a->id == READ1;
	int unit = reader ? 1 : 100;
	int n;

	a->base = current->normal_prio;
	CHECK(current->prio == a->base && raw_smp_processor_id() == a->id + 1);
	complete(&a->ready);
	await_flag(&a->go);
	if (reader)
		down_read(subject);
	else
		down_write(subject);
	n = atomic_add_return(unit, &occupancy);
	CHECK(reader ? n > 0 && n <= 2 : n == 100);
	a->order = atomic_inc_return(&order);
	smp_store_release(&a->acquired, true);
	if (test_id == ONCE_ONLY && a->id == WRITE1)
		await_flag(&a->drop);
	else
		await_event(&a->release);
	CHECK(atomic_sub_return(unit, &occupancy) >= 0);
	a->before_drop = ktime_get();
	if (reader)
		up_read(subject);
	else
		up_write(subject);
	a->final = READ_ONCE(current->prio);
	CHECK(a->final == a->base && !READ_ONCE(current->pi_blocked_on));
	complete(&a->done);
	return 0;
}

static void prepare(int id)
{
	struct actor *a = &actors[id];
	struct sched_param param = { .sched_priority = fifo[id] };
	struct task_struct *t;

	*a = (struct actor){ .id = id };
	init_completion(&a->ready);
	init_completion(&a->release);
	init_completion(&a->done);
	t = kthread_create(worker, a, "p63mix/%d", id);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, id + 1);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	await_event(&a->ready);
}

static void finish(int id)
{
	struct actor *a = &actors[id];

	if (test_id == ONCE_ONLY && id == WRITE1)
		smp_store_release(&a->drop, true);
	else
		complete(&a->release);
	await_event(&a->done);
	CHECK(!kthread_stop_put(a->task));
}

/* Inspect real rtmutex waiters and the FIFO under the same wait_lock.
 * Only return a copied timestamp. No stack waiter survives the unlock.
 */
static ktime_t queued(struct task_struct *holder, int top, unsigned int mask)
{
	struct rt_mutex_base *gate = &subject->rwbase.rtmutex;
	struct proj63_rwsem_progress *p = subject->read_progress;
	unsigned long until = jiffies + LIMIT, flags;
	struct proj63_queued_reader *r;
	struct rb_node *node;
	ktime_t deadline = 0;
	unsigned int seen;
	bool match;
	int i, nr;

	for (;;) {
		CHECK(time_before(jiffies, until));
		raw_spin_lock_irqsave(&gate->wait_lock, flags);
		seen = 0;
		nr = 0;
		for (node = rb_first(&gate->waiters.rb_root); node; node = rb_next(node)) {
			struct rt_mutex_waiter *w = rb_entry(node, struct rt_mutex_waiter,
							     tree.entry);

			for (i = 0; i < NACTORS; i++)
				if ((mask & BIT(i)) && actors[i].task == w->task &&
				    READ_ONCE(w->task->pi_blocked_on) == w)
					seen |= BIT(i);
		}
		match = seen == mask && rt_mutex_owner(gate) == holder &&
			rt_mutex_has_waiters(gate) &&
			rt_mutex_top_waiter(gate)->task == actors[top].task &&
			READ_ONCE(holder->prio) == actors[top].base &&
			atomic_read(&subject->rwbase.readers) == WRITER_BIAS &&
			list_empty(&p->reader_grants);
		list_for_each_entry(r, &p->reader_waiters, entry) {
			if (r->granted || r->task != actors[nr ? READ1 : READ0].task)
				match = false;
			if (!nr)
				deadline = r->priority_deadline;
			nr++;
		}
		raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
		if (match && nr == ((mask & BIT(READ1)) ? 2 : 1))
			return deadline;
		cpu_relax();
	}
}

static void run_case(int which)
{
	struct actor *r = &actors[READ0], *w = &actors[WRITE1];
	struct proj63_rwsem_progress *p;
	struct rt_mutex_base *gate;
	unsigned int mask = BIT(READ0);
	bool pair = which == TWO_READERS;
	int base = current->normal_prio;
	ktime_t deadline, release;
	s64 second_left = 0;

	test_id = which;
	stage = 0;
	subject = &fixtures[which].sem;
	init_rwsem_reader_pi(subject, &fixtures[which].bank);
	p = subject->read_progress;
	gate = &subject->rwbase.rtmutex;
	atomic_set(&order, 0);
	atomic_set(&occupancy, 0);
	prepare(READ0);
	prepare(WRITE1);
	if (pair)
		prepare(READ1);
	if (which == ONCE_ONLY)
		prepare(WRITE2);
	down_write(subject);
	atomic_set(&occupancy, 100);
	stage = 1;
	smp_store_release(&r->go, true);
	deadline = queued(current, READ0, mask);
	CHECK(deadline > 0);
	if (pair) {
		mask |= BIT(READ1);
		smp_store_release(&actors[READ1].go, true);
		queued(current, READ1, mask);
	}
	stage = 2;
	smp_store_release(&w->go, true);
	CHECK(queued(current, WRITE1, mask | BIT(WRITE1)) == deadline);
	if (which == AGED) {
		unsigned long until = jiffies + LIMIT;

		while (ktime_before(ktime_get(), deadline)) {
			CHECK(time_before(jiffies, until));
			cpu_relax();
		}
	}
	atomic_set(&occupancy, which == DOWNGRADE ? 1 : 0);
	release = ktime_get();
	CHECK(ktime_before(release, deadline) == (which != AGED));
	if (which == DOWNGRADE)
		downgrade_write(subject);
	else
		up_write(subject);
	CHECK(READ_ONCE(current->prio) == base);
	stage = 3;
	if (which == ONCE_ONLY) {
		await_flag(&w->acquired);
		CHECK(w->order == 1 && !smp_load_acquire(&r->acquired));
		smp_store_release(&actors[WRITE2].go, true);
		CHECK(!queued(w->task, WRITE2, BIT(READ0) | BIT(WRITE2)));
		finish(WRITE1);
		second_left = ktime_to_ns(ktime_sub(deadline, w->before_drop));
		CHECK(second_left > 0);
		await_flag(&r->acquired);
		CHECK(r->order == 2 && !smp_load_acquire(&actors[WRITE2].acquired));
		finish(READ0);
		await_flag(&actors[WRITE2].acquired);
		CHECK(actors[WRITE2].order == 3);
		finish(WRITE2);
	} else {
		await_flag(&r->acquired);
		if (pair)
			await_flag(&actors[READ1].acquired);
		CHECK(!smp_load_acquire(&w->acquired));
		CHECK(atomic_read(&order) == (pair ? 2 : 1));
		if (which == DOWNGRADE) {
			CHECK(atomic_read(&occupancy) == 2);
			atomic_dec(&occupancy);
			up_read(subject);
		}
		finish(READ0);
		if (pair)
			finish(READ1);
		await_flag(&w->acquired);
		CHECK(w->order == (pair ? 3 : 2));
		finish(WRITE1);
	}
	stage = 4;
	CHECK(!atomic_read(&occupancy) && current->prio == base);
	CHECK(atomic_read(&subject->rwbase.readers) == READER_BIAS);
	CHECK(!rt_mutex_base_is_locked(gate) && !rt_mutex_has_waiters(gate));
	CHECK(list_empty(&p->reader_waiters) && list_empty(&p->reader_grants));
	CHECK(!atomic64_read(&p->writer_expires));
	CHECK(!rt_mutex_base_is_locked(&p->writer_admission));
	CHECK(!rt_mutex_has_waiters(&p->writer_admission));
	CHECK(down_write_trylock(subject));
	up_write(subject);
	pr_info("P63MIXED case=%d left_ns=%lld second_left_ns=%lld r0=%d r1=%d w1=%d w2=%d restored=1 reusable=1\n",
		which, ktime_to_ns(ktime_sub(deadline, release)), second_left,
		r->order, pair ? actors[READ1].order : 0, w->order,
		which == ONCE_ONLY ? actors[WRITE2].order : 0);
}

static int __init mixed_test(void)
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
	for (i = ONCE_ONLY; i <= DOWNGRADE; i++)
		run_case(i);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63MIXED PASS\n");
	return 0;
}
late_initcall(mixed_test);
#endif

