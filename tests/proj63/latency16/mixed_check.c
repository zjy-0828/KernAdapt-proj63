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
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
#include <linux/sched/signal.h>
#endif

enum role { READ0, WRITE1, READ1, WRITE2, NACTORS };
enum scenario { ONCE_ONLY, TWO_READERS, AGED, DOWNGRADE,
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	GRANT_EXPIRE, GRANT_CANCEL,
#endif
#ifdef PROJ63_AGED_ONCE_AVAILABLE
	AGED_ONCE,
#endif
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	LATE_WRITER, EARLY_PAIR, KILLABLE_WRITER,
#endif
	NR_SCENARIOS };
static const int fifo[] = { 20, 65, 25, 80 };
struct actor {
	struct task_struct *task;
	struct completion ready, release, done;
	bool go, acquired, drop;
	int id, order, base, final;
	ktime_t before_drop;
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	int rc;
	ktime_t entered;
#endif
} ____cacheline_aligned;
struct fixture {
	struct rw_semaphore sem;
	struct proj63_rwsem_reader_bank bank;
};
static struct fixture fixtures[NR_SCENARIOS];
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

static int actor_cpu(int id)
{
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	if ((test_id == GRANT_EXPIRE || test_id == GRANT_CANCEL) && id == READ1)
		return READ0 + 1;
#endif
	return id + 1;
}

static int worker(void *arg)
{
	struct actor *a = arg;
	bool reader = a->id == READ0 || a->id == READ1;
	int unit = reader ? 1 : 100;
	int n;

	a->base = current->normal_prio;
	CHECK(current->prio == a->base && raw_smp_processor_id() == actor_cpu(a->id));
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	if (test_id == GRANT_CANCEL && a->id == WRITE1)
		allow_signal(SIGKILL);
#endif
	complete(&a->ready);
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	/* READ1 is only a bounded FIFO25 interferer here. It never touches
	 * the semaphore. READ0 (FIFO20) must already be queued before kick.
	 */
	if ((test_id == GRANT_EXPIRE || test_id == GRANT_CANCEL) && a->id == READ1) {
		ktime_t limit;

		await_event(&a->release);
		limit = ktime_add_ms(ktime_get(), 250);
		smp_store_release(&a->acquired, true);
		while (!smp_load_acquire(&a->drop)) {
			CHECK(ktime_before(ktime_get(), limit));
			cpu_relax();
		}
		goto done;
	}
#endif
	await_flag(&a->go);
	if (reader)
		down_read(subject);
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	else if (test_id == KILLABLE_WRITER && a->id == WRITE1)
		CHECK(!down_write_killable(subject));
#endif
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	else if (test_id == GRANT_CANCEL && a->id == WRITE1) {
		a->rc = down_write_killable(subject);
		CHECK(a->rc == -EINTR);
		goto done;
	}
#endif
	else
		down_write(subject);
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	if (test_id == GRANT_EXPIRE || test_id == GRANT_CANCEL)
		a->entered = ktime_get();
#endif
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
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
done:
#endif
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
	kthread_bind(t, actor_cpu(id));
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
			READ_ONCE(holder->prio) == min(holder->normal_prio, actors[top].base) &&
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

static void wait_past(ktime_t deadline)
{
	unsigned long until = jiffies + LIMIT;

	while (!ktime_after(ktime_get(), deadline)) {
		CHECK(time_before(jiffies, until));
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
	bool aged = which == AGED, once = which == ONCE_ONLY;
	bool second = once;
	int top = WRITE1;
#ifdef PROJ63_AGED_ONCE_AVAILABLE
	s64 queued_left = 0;
#endif
	int base = current->normal_prio;
	ktime_t deadline, release;
	s64 second_left = 0;

	test_id = which;
	stage = 0;
	subject = &fixtures[which].sem;
	init_rwsem_reader_pi(subject, &fixtures[which].bank);
#ifdef PROJ63_AGED_ONCE_AVAILABLE
	if (which >= AGED_ONCE) {
		CHECK(proj63_rwsem_set_aged_once(subject, true));
		aged = true;
		once = second = which == AGED_ONCE;
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
		if (which == EARLY_PAIR)
			second = true;
#endif
	}
#endif
	p = subject->read_progress;
	gate = &subject->rwbase.rtmutex;
	atomic_set(&order, 0);
	atomic_set(&occupancy, 0);
	prepare(READ0);
	prepare(WRITE1);
	if (pair)
		prepare(READ1);
	if (second)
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
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	if (which == LATE_WRITER)
		wait_past(deadline);
#endif
	smp_store_release(&w->go, true);
	mask |= BIT(WRITE1);
	CHECK(queued(current, WRITE1, mask) == deadline);
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	if (which == EARLY_PAIR) {
		top = WRITE2;
		mask |= BIT(WRITE2);
		smp_store_release(&actors[WRITE2].go, true);
		CHECK(queued(current, top, mask) == deadline);
	}
	/* The snapshot includes the actual PI nodes. Timing a start flag
	 * would not prove the writer reached the gate before expiry.
	 */
	if (which >= AGED_ONCE) {
		queued_left = ktime_to_ns(ktime_sub(deadline, ktime_get()));
		CHECK(which == LATE_WRITER ? queued_left < 0 : queued_left > 0);
	}
#endif
	if (aged) {
		wait_past(deadline);
		CHECK(queued(current, top, mask) == deadline);
	}
	atomic_set(&occupancy, which == DOWNGRADE ? 1 : 0);
	release = ktime_get();
	CHECK(ktime_before(release, deadline) == !aged);
	if (which == DOWNGRADE)
		downgrade_write(subject);
	else
		up_write(subject);
	CHECK(READ_ONCE(current->prio) == base);
	stage = 3;
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	if (which == EARLY_PAIR) {
		/* Both writers genuinely arrived in the original window.
		 * W2 is higher priority. The token must be spent even though
		 * W1 would otherwise still qualify on W2's release.
		 */
		struct actor *first = &actors[WRITE2];

		await_flag(&first->acquired);
		CHECK(first->order == 1 && !smp_load_acquire(&r->acquired));
		CHECK(!smp_load_acquire(&w->acquired));
		CHECK(!queued(first->task, WRITE1, BIT(READ0) | BIT(WRITE1)));
		finish(WRITE2);
		second_left = ktime_to_ns(ktime_sub(deadline, first->before_drop));
		CHECK(second_left < 0);
		await_flag(&r->acquired);
		CHECK(r->order == 2 && !smp_load_acquire(&w->acquired));
		CHECK(atomic_read(&occupancy) == 1);
		finish(READ0);
		await_flag(&w->acquired);
		CHECK(w->order == 3 && rt_mutex_owner(gate) == w->task);
		CHECK(atomic_read(&subject->rwbase.readers) == WRITER_BIAS);
		finish(WRITE1);
	} else
#endif
	if (once) {
		await_flag(&w->acquired);
		CHECK(w->order == 1 && !smp_load_acquire(&r->acquired));
		smp_store_release(&actors[WRITE2].go, true);
		CHECK(!queued(w->task, WRITE2, BIT(READ0) | BIT(WRITE2)));
		finish(WRITE1);
		second_left = ktime_to_ns(ktime_sub(deadline, w->before_drop));
		CHECK(aged ? second_left < 0 : second_left > 0);
		await_flag(&r->acquired);
		CHECK(r->order == 2 && !smp_load_acquire(&actors[WRITE2].acquired));
#ifdef PROJ63_AGED_ONCE_AVAILABLE
		if (which == AGED_ONCE) {
			unsigned long flags, until = jiffies + LIMIT;
			bool draining;

			/* A claimed credit can be anonymous if W2 has already
			 * closed admission. Verify the physical reader instead.
			 */
			CHECK(atomic_read(&occupancy) == 1);
			do {
				CHECK(time_before(jiffies, until));
				raw_spin_lock_irqsave(&gate->wait_lock, flags);
				draining = rt_mutex_owner(gate) == actors[WRITE2].task &&
					atomic_read(&subject->rwbase.readers) == 1 &&
					list_empty(&p->reader_waiters) &&
					list_empty(&p->reader_grants);
				raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
				cpu_relax();
			} while (!draining);
		}
#endif
		finish(READ0);
		await_flag(&actors[WRITE2].acquired);
		CHECK(actors[WRITE2].order == 3);
		CHECK(rt_mutex_owner(gate) == actors[WRITE2].task);
		CHECK(atomic_read(&subject->rwbase.readers) == WRITER_BIAS);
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
#ifdef PROJ63_AGED_ONCE_AVAILABLE
	if (which >= AGED_ONCE) {
		struct proj63_rwsem_reader_bank *bank = &fixtures[which].bank;
		int i;

		for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
			CHECK(!bank->slots[i].task && !bank->slots[i].depth);
			CHECK(!rt_mutex_base_is_locked(&bank->slots[i].guard));
			CHECK(!rt_mutex_has_waiters(&bank->slots[i].guard));
		}
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
		CHECK(!p->sleeping_for_count);
#endif
		CHECK(proj63_rwsem_set_aged_once(subject, false));
		pr_info("P63MIXED early case=%d queue_left_ns=%lld\n", which, queued_left);
	}
#endif
	CHECK(down_write_trylock(subject));
	up_write(subject);
	pr_info("P63MIXED case=%d left_ns=%lld second_left_ns=%lld r0=%d r1=%d w1=%d w2=%d restored=1 reusable=1\n",
		which, ktime_to_ns(ktime_sub(deadline, release)), second_left,
		r->order, pair ? actors[READ1].order : 0, w->order,
		second ? actors[WRITE2].order : 0);
}

#ifdef PROJ63_COUNT_WAKE_AVAILABLE
/* Sample the actual grant and sleeping writer in the same gate-locked
 * snapshot. A missed window fails the case. No retry of the trial.
 */
static ktime_t observe_grant(ktime_t *observed)
{
	struct proj63_rwsem_progress *p = subject->read_progress;
	struct rt_mutex_base *gate = &subject->rwbase.rtmutex;
	struct task_struct *w = actors[WRITE1].task;
	ktime_t limit = ktime_add_ms(ktime_get(), 100);
	unsigned long flags;

	for (;;) {
		struct proj63_queued_reader *r;
		ktime_t expiry = 0;

		CHECK(ktime_before(ktime_get(), limit));
		raw_spin_lock_irqsave(&gate->wait_lock, flags);
		if (p->sleeping_for_count && rt_mutex_owner(gate) == w &&
		    atomic_read(&subject->rwbase.readers) == 1 &&
		    list_empty(&p->reader_waiters) && list_is_singular(&p->reader_grants) &&
#ifdef CONFIG_SMP
		    !smp_load_acquire(&w->on_cpu) &&
#endif
		    (READ_ONCE(w->__state) & TASK_UNINTERRUPTIBLE)) {
			r = list_first_entry(&p->reader_grants, struct proj63_queued_reader, entry);
			if (r->task == actors[READ0].task && r->granted)
				expiry = r->expires;
		}
		*observed = ktime_get();
		raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
		if (expiry) {
			CHECK(ktime_before(*observed, expiry));
			return expiry;
		}
		cpu_relax();
	}
}

/* In the cancellation gap the unconsumed credit is still counted. After
 * expiry the same reader is back in the FIFO, with no outstanding credit.
 */
static void check_credit(bool outstanding, int owner, ktime_t expiry)
{
	struct proj63_rwsem_progress *p = subject->read_progress;
	struct rt_mutex_base *gate = &subject->rwbase.rtmutex;
	struct list_head *list = outstanding ? &p->reader_grants : &p->reader_waiters;
	struct proj63_queued_reader *r;
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&gate->wait_lock, flags);
	ok = !p->sleeping_for_count && list_is_singular(list) &&
	     list_empty(outstanding ? &p->reader_waiters : &p->reader_grants) &&
	     rt_mutex_has_waiters(gate) &&
	     rt_mutex_top_waiter(gate)->task == actors[READ0].task &&
	     rt_mutex_owner(gate) == (outstanding ? NULL : actors[owner].task) &&
	     atomic_read(&subject->rwbase.readers) ==
		(outstanding ? READER_BIAS + 1 : WRITER_BIAS);
	if (ok) {
		r = list_first_entry(list, struct proj63_queued_reader, entry);
		ok = r->task == actors[READ0].task && r->granted == outstanding &&
		     !r->priority_deadline && (!outstanding || r->expires == expiry);
	}
	raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
	CHECK(ok);
}

static void run_grant_case(int which)
{
	struct actor *r = &actors[READ0], *m = &actors[READ1], *w = &actors[WRITE1];
	bool cancel = which == GRANT_CANCEL;
	int winner = cancel ? WRITE2 : WRITE1;
	int base = current->normal_prio;
	struct proj63_rwsem_progress *p;
	ktime_t defer, observed, expiry;
	unsigned long until;

	test_id = which;
	stage = 10;
	subject = &fixtures[which].sem;
	init_rwsem_reader_pi(subject, &fixtures[which].bank);
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	if (cancel)
		CHECK(proj63_rwsem_set_aged_once(subject, true));
#endif
	p = subject->read_progress;
	atomic_set(&order, 0);
	atomic_set(&occupancy, 0);
	prepare(READ0);
	prepare(READ1);
	prepare(WRITE1);
	if (cancel)
		prepare(WRITE2);
	down_write(subject);
	atomic_set(&occupancy, 100);
	smp_store_release(&r->go, true);
	defer = queued(current, READ0, BIT(READ0));
	CHECK(defer > 0);
	complete(&m->release);
	await_flag(&m->acquired);
	smp_store_release(&w->go, true);
	CHECK(queued(current, WRITE1, BIT(READ0) | BIT(WRITE1)) == defer);
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	if (cancel)
		CHECK(ktime_before(ktime_get(), defer));
#endif
	/* Age the separate one-writer deferral before the initial release. */
	until = jiffies + LIMIT;
	while (ktime_before(ktime_get(), defer)) {
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
	stage = 11;
	atomic_set(&occupancy, 0);
	up_write(subject);
	expiry = observe_grant(&observed);
	CHECK(!smp_load_acquire(&r->acquired));
	if (cancel) {
		stage = 12;
		CHECK(!send_sig(SIGKILL, w->task, 1));
		await_event(&w->done);
		CHECK(w->rc == -EINTR && !w->order && !atomic_read(&order));
		check_credit(true, winner, expiry);
		smp_store_release(&actors[WRITE2].go, true);
		CHECK(!kthread_stop_put(w->task));
	}
	stage = 13;
	await_flag(&actors[winner].acquired);
	CHECK(actors[winner].order == 1 && !smp_load_acquire(&r->acquired));
	CHECK(!ktime_before(actors[winner].entered, expiry));
	check_credit(false, winner, expiry);
	finish(winner);
	smp_store_release(&m->drop, true);
	await_event(&m->done);
	CHECK(!kthread_stop_put(m->task));
	await_flag(&r->acquired);
	CHECK(r->order == 2);
	finish(READ0);
	stage = 14;
	CHECK(!atomic_read(&occupancy) && current->prio == base);
	CHECK(!rwsem_is_locked(subject) && !rt_mutex_base_is_locked(&subject->rwbase.rtmutex));
	CHECK(!p->sleeping_for_count && list_empty(&p->reader_waiters) &&
	      list_empty(&p->reader_grants) && !atomic64_read(&p->writer_expires));
	CHECK(!rt_mutex_has_waiters(&subject->rwbase.rtmutex) &&
	      !rt_mutex_base_is_locked(&p->writer_admission) &&
	      !rt_mutex_has_waiters(&p->writer_admission));
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	if (cancel)
		CHECK(proj63_rwsem_set_aged_once(subject, false));
#endif
	CHECK(down_write_trylock(subject));
	up_write(subject);
	pr_info("P63MIXED grant case=%d cancel=%d parked_ns=%lld expires_ns=%lld acquired_ns=%lld returned=1 reader_order=%d clear=1 reusable=1\n",
		which, cancel, ktime_to_ns(observed), ktime_to_ns(expiry),
		ktime_to_ns(actors[winner].entered), r->order);
}
#endif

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
#ifdef PROJ63_COUNT_WAKE_AVAILABLE
	run_grant_case(GRANT_EXPIRE);
	run_grant_case(GRANT_CANCEL);
#endif
#ifdef PROJ63_AGED_ONCE_AVAILABLE
	run_case(AGED_ONCE);
#endif
#ifdef PROJ63_EARLY_WRITER_AVAILABLE
	run_case(LATE_WRITER);
	run_case(EARLY_PAIR);
	run_case(KILLABLE_WRITER);
#endif
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63MIXED PASS\n");
	return 0;
}
late_initcall(mixed_test);
#endif
