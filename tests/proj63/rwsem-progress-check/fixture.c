// SPDX-License-Identifier: GPL-2.0-only
/* Test-only consumer of the public rwsem API and observer of its waiter lists. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/timekeeping.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

enum { LATE = 6, FIRST_W, HIGH_W, TRY_W, NROLE };
enum operation { OP_READ, OP_KILLABLE, OP_XFER, OP_WRITE, OP_TRY_WRITE };

struct actor {
	struct task_struct *task;
	struct completion entered, release, done;
	enum operation op;
	int expected, replacement, result, cpu, fifo;
};

struct view {
	unsigned int fifo, grants, tree;
	unsigned long order;
	int count, owner, tracked, nr, nw;
};

static DECLARE_RWSEM_READER_PI(sem);
static struct actor actors[NROLE];
static atomic_t inside_r, inside_w, ticks;
struct runner {
	int cpu, fifo;
	struct completion running;
};
static struct runner medium_runner = { .cpu = 1, .fifo = 45 };
static struct runner delay_first = { .cpu = 2, .fifo = 95 };
static struct runner delay_high = { .cpu = 3, .fifo = 95 };
static const char *test;
static int payload;
static bool enabled, reclaim, tail_retry;
static DECLARE_COMPLETION(suite_done);

static int __init select_test(char *arg)
{
	enabled = arg && (!strcmp(arg, "baseline") || !strcmp(arg, "head") || !strcmp(arg, "reclaim"));
	reclaim = enabled && strcmp(arg, "baseline");
	tail_retry = enabled && !strcmp(arg, "reclaim");
	return 1;
}
__setup("proj63.rwsem_progress=", select_test);

#define NEED(condition) do { if (!(condition)) \
	panic("P63PG fail case=%s at=%d role=%s condition=%s", \
	      test, __LINE__, current->comm, #condition); } while (0)

static void wait_done(struct completion *c)
{
	NEED(wait_for_completion_timeout(c, 8 * HZ));
}

static int id_of(struct task_struct *task)
{
	int i;

	if (!task)
		return -1;
	for (i = 0; i < NROLE; ++i)
		if (actors[i].task == task)
			return i;
	return -2; /* e.g. controller, which initially owns write */
}

static struct view snapshot(void)
{
	struct rt_mutex_base *rtm = &sem.rwbase.rtmutex;
	struct proj63_queued_reader *r;
	struct view v = {};
	struct rb_node *n;
	struct list_head *fifo;
	unsigned long flags;
	int id;

	raw_spin_lock_irqsave(&rtm->wait_lock, flags);
	v.count = atomic_read(&sem.rwbase.readers);
	v.nr = atomic_read(&inside_r);
	v.nw = atomic_read(&inside_w);
	v.owner = id_of(rt_mutex_owner(rtm));
#ifdef PROJ63_RWSEM_GRANT_NS
	NEED(sem.read_progress);
	fifo = &sem.read_progress->reader_waiters;
	if (sem.read_progress->reader_grants.next) {
		list_for_each_entry(r, &sem.read_progress->reader_grants, entry) {
			id = id_of(r->task);
			NEED(id >= 0 && r->granted && !(v.grants & BIT(id)));
			v.grants |= BIT(id);
		}
	}
#else
	fifo = &sem.reader_waiters;
#endif
	if (fifo->next) {
		list_for_each_entry(r, fifo, entry) {
			id = id_of(r->task);
			NEED(id >= 0 && !r->granted && !(v.fifo & BIT(id)));
			v.fifo |= BIT(id);
			v.order = (v.order << 4) | (id + 1);
		}
	}
	for (n = rb_first_cached(&rtm->waiters); n; n = rb_next(n)) {
		struct rt_mutex_waiter *w = rb_entry(n, struct rt_mutex_waiter, tree.entry);

		id = id_of(w->task);
		NEED(w->lock == rtm && id >= 0 && !(v.tree & BIT(id)));
		v.tree |= BIT(id);
	}
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	for (id = 0; id < PROJ63_RWSEM_READER_SLOTS; ++id)
		v.tracked += READ_ONCE(sem.reader_pi[id].task) != NULL;
#endif
	raw_spin_unlock_irqrestore(&rtm->wait_lock, flags);
	return v;
}

static void report(const char *phase, struct view v)
{
	pr_info("P63PG case=%s phase=%s fifo=%x order=%lx grants=%x tree=%x count=%d owner=%d slots=%d inside_r=%d inside_w=%d\n",
		test, phase, v.fifo, v.order, v.grants, v.tree, v.count, v.owner, v.tracked,
		v.nr, v.nw);
}

static int worker(void *arg)
{
	struct actor *a = arg;
	int ret = 0;

	NEED(raw_smp_processor_id() == a->cpu && current->policy == SCHED_FIFO &&
	     current->rt_priority == a->fifo);
	if (a->op == OP_KILLABLE) {
		allow_signal(SIGKILL);
		ret = down_read_killable(&sem);
		flush_signals(current);
	} else if (a->op == OP_READ) {
		down_read(&sem);
	} else if (a->op == OP_XFER) {
		down_read_non_owner(&sem);
	} else if (a->op == OP_WRITE) {
		down_write(&sem);
	} else {
		ret = down_write_trylock(&sem) ? 0 : -EBUSY;
	}

	if (!ret) {
		if (a->op == OP_WRITE || a->op == OP_TRY_WRITE) {
			NEED(atomic_inc_return(&inside_w) == 1 && !atomic_read(&inside_r));
		} else {
			atomic_inc(&inside_r);
			NEED(!atomic_read(&inside_w));
		}
		NEED(a->expected < 0 || READ_ONCE(payload) == a->expected);
	}
	a->result = ret;
	complete(&a->entered);
	if (!ret && a->op != OP_XFER) {
		wait_done(&a->release);
		if (a->op == OP_WRITE || a->op == OP_TRY_WRITE) {
			WRITE_ONCE(payload, a->replacement);
			atomic_dec(&inside_w);
			up_write(&sem);
		} else {
			atomic_dec(&inside_r);
			up_read(&sem);
		}
	}
	kthread_complete_and_exit(&a->done, 0);
}

static void spawn(int id, enum operation op, int expected, int replacement)
{
	struct actor *a = &actors[id];
	int cpu = id == LATE ? 0 : id == HIGH_W || id == TRY_W ? 3 : op == OP_WRITE ? 2 : 1;
	struct sched_param attr = { .sched_priority =
		id == HIGH_W ? 90 : id == FIRST_W ? 80 : 20 };
	struct task_struct *p;

	NEED(!a->task);
	a->op = op;
	a->expected = expected;
	a->replacement = replacement;
	a->cpu = cpu;
	a->fifo = attr.sched_priority;
	init_completion(&a->entered);
	init_completion(&a->release);
	init_completion(&a->done);
	p = kthread_create(worker, a, "p63pg/%d", id);
	NEED(!IS_ERR(p));
	get_task_struct(p);
	a->task = p;
	kthread_bind(p, cpu);
	NEED(!sched_setscheduler_nocheck(p, SCHED_FIFO, &attr));
	wake_up_process(p);
}

static void queued(int id, bool reader)
{
	unsigned long limit = jiffies + 5 * HZ;
	struct view v;

	do {
		v = snapshot();
		if ((v.tree & BIT(id)) && (!reader || (v.fifo & BIT(id))))
			return;
		usleep_range(100, 200);
	} while (time_before(jiffies, limit));
	report("queue_timeout", v);
	NEED(false);
}

static void entered(int id, int result)
{
	wait_done(&actors[id].entered);
	NEED(actors[id].result == result);
}

static void join(int id)
{
	struct actor *a = &actors[id];
	struct task_struct *p = a->task;

	wait_done(&a->done);
	a->task = NULL;
	NEED(!kthread_stop_put(p));
}

static void release_actor(int id)
{
	complete(&actors[id].release);
	join(id);
}

static void holder(int value)
{
	down_write(&sem);
	NEED(atomic_inc_return(&inside_w) == 1 && !atomic_read(&inside_r));
	WRITE_ONCE(payload, value);
}

static void release_holder(void)
{
	atomic_dec(&inside_w);
	up_write(&sem);
}

static void clean(void)
{
	struct view v = snapshot();

	report("idle", v);
	NEED(v.count == (int)READER_BIAS && v.owner == -1 && !v.fifo &&
	     !v.grants && !v.tree && !v.tracked && !atomic_read(&inside_r) && !atomic_read(&inside_w));
}

static int run_on_cpu(void *arg)
{
	struct runner *r = arg;

	NEED(raw_smp_processor_id() == r->cpu && current->policy == SCHED_FIFO &&
	     current->rt_priority == r->fifo);
	complete(&r->running);
	while (!kthread_should_stop()) {
		int i;

		for (i = 0; i < 128; ++i)
			cpu_relax();
		if (r == &medium_runner)
			atomic_inc(&ticks);
	}
	return 0;
}

static struct task_struct *start_runner(struct runner *r)
{
	struct sched_param attr = { .sched_priority = r->fifo };
	struct task_struct *p;

	init_completion(&r->running);
	p = kthread_create(run_on_cpu, r, "p63pg/cpu%d", r->cpu);
	NEED(!IS_ERR(p));
	get_task_struct(p);
	kthread_bind(p, r->cpu);
	NEED(!sched_setscheduler_nocheck(p, SCHED_FIFO, &attr));
	wake_up_process(p);
	wait_done(&r->running);
	return p;
}

static struct view wait_draining(int count)
{
	unsigned long limit = jiffies + 5 * HZ;
	struct view v;

	do {
		v = snapshot();
		if (v.owner == FIRST_W && v.count == count)
			return v;
		usleep_range(100, 200);
	} while (time_before(jiffies, limit));
	report("drain_timeout", v);
	NEED(false);
	return v;
}

static void batch_case(void)
{
	struct task_struct *held_writer;
	struct view v;
	int i;

	test = "batch";
	holder(11);
	for (i = 0; i < 6; ++i) {
		spawn(i, OP_READ, i < 4 ? 11 : 22, 0);
		queued(i, true);
	}
	spawn(FIRST_W, OP_WRITE, 11, 22);
	queued(FIRST_W, false);
	v = snapshot();
	report("initial_queue", v);
	NEED(v.fifo == 0x3f && v.order == 0x123456 && v.tree == (0x3f | BIT(FIRST_W)));
	/* Let all four named readers consume before the next writer runs. */
	held_writer = start_runner(&delay_first);
	release_holder();
	for (i = 0; i < 4; ++i)
		entered(i, 0);
	NEED(!kthread_stop_put(held_writer));
	v = wait_draining(4);
	NEED(v.fifo == 0x30 && v.order == 0x56 && atomic_read(&inside_r) == 4);
	spawn(LATE, OP_READ, 22, 0);
	queued(LATE, true);
	spawn(HIGH_W, OP_WRITE, 22, 33);
	queued(HIGH_W, false);
	v = snapshot();
	report("first_four", v);
	NEED(v.count == 4 && v.fifo == 0x70 && v.order == 0x567 &&
	     v.tree == (0x70 | BIT(HIGH_W)) && !completion_done(&actors[FIRST_W].entered));
	for (i = 0; i < 3; ++i)
		release_actor(i);
	NEED(!completion_done(&actors[FIRST_W].entered));
	release_actor(3);
	entered(FIRST_W, 0);
	v = snapshot();
	report("first_writer", v);
	NEED(v.count == WRITER_BIAS && v.fifo == 0x70 && !atomic_read(&inside_r));
	held_writer = start_runner(&delay_high);
	release_actor(FIRST_W);
	for (i = 4; i <= LATE; ++i)
		entered(i, 0);
	NEED(!kthread_stop_put(held_writer));
	NEED(atomic_read(&inside_r) == 3 && !completion_done(&actors[HIGH_W].entered));
	for (i = 4; i <= LATE; ++i)
		release_actor(i);
	entered(HIGH_W, 0);
	release_actor(HIGH_W);
	NEED(READ_ONCE(payload) == 33);
	clean();
}

static void cancel_before(void)
{
	struct view v;

	test = "cancel_before";
	holder(41);
	spawn(0, OP_KILLABLE, 41, 0);
	queued(0, true);
	spawn(1, OP_READ, 41, 0);
	queued(1, true);
	NEED(!send_sig(SIGKILL, actors[0].task, 1));
	entered(0, -EINTR);
	v = snapshot();
	report("removed", v);
	NEED(v.fifo == BIT(1) && v.tree == BIT(1) && v.count == WRITER_BIAS);
	join(0);
	release_holder();
	entered(1, 0);
	release_actor(1);
	clean();
}

static void cancel_after(void)
{
	struct task_struct *m;
	struct view v;

	test = "cancel_after";
	holder(43);
	spawn(0, OP_KILLABLE, 43, 0);
	queued(0, true);
	m = start_runner(&medium_runner);
	release_holder();
	v = snapshot();
	report("committed_before_signal", v);
	NEED(!v.fifo && v.count == (int)(READER_BIAS + 1) && (v.tree & BIT(0)) &&
	     !completion_done(&actors[0].entered));
	#ifdef PROJ63_RWSEM_GRANT_NS
	NEED(v.grants == BIT(0));
#endif
	NEED(!send_sig(SIGKILL, actors[0].task, 1));
	NEED(!kthread_stop_put(m));
	entered(0, 0);
	release_actor(0);
	clean();
}

/* Same offered schedule for both versions. M remains runnable until the
 * controller explicitly removes it; H is above M, R is below it on CPU1.
 */
static void reserved_case(void)
{
	struct task_struct *m, *held_writer;
	struct view credit;
	struct view v;
	u64 start, stop;
	int before;

	test = "reserved";
	holder(71);
	spawn(0, OP_READ, reclaim ? 72 : 71, 0);
	queued(0, true);
	spawn(FIRST_W, OP_WRITE, 71, 72);
	queued(FIRST_W, false);
	m = start_runner(&medium_runner);
	held_writer = start_runner(&delay_first);
	before = atomic_read(&ticks);
	start = ktime_get_ns();
	release_holder();
	credit = snapshot();
	NEED(!credit.fifo && credit.count == (int)(READER_BIAS + 1) &&
	     credit.tree == (BIT(0) | BIT(FIRST_W)) && !credit.tracked);
#ifdef PROJ63_RWSEM_GRANT_NS
	NEED(credit.grants == BIT(0));
#endif
	NEED(!kthread_stop_put(held_writer));
	if (reclaim) {
		NEED(wait_for_completion_timeout(&actors[FIRST_W].entered, 2 * HZ));
		NEED(!actors[FIRST_W].result);
		v = snapshot();
		report("writer_during_medium", v);
		NEED(v.owner == FIRST_W && v.count == WRITER_BIAS && v.fifo == BIT(0) &&
		     v.tree == BIT(0) && !v.tracked && !atomic_read(&inside_r));
	} else {
		wait_draining(1);
		msleep(30);
		v = snapshot();
		report("blocked_during_medium", v);
		NEED(v.owner == FIRST_W && v.count == 1 && !v.fifo && v.tree == BIT(0) &&
		     !v.tracked && !atomic_read(&inside_r) && !completion_done(&actors[FIRST_W].entered));
	}
	stop = ktime_get_ns();
	report("credit_before_writer", credit);
	NEED(!completion_done(&actors[0].entered) && atomic_read(&ticks) != before);
	pr_info("P63PG case=reserved phase=medium reclaim=%d duration_ns=%llu ticks_before=%d ticks_after=%d R_prio=%d H_prio=%d\n",
		reclaim, stop - start, before, atomic_read(&ticks),
		READ_ONCE(actors[0].task->prio), READ_ONCE(actors[FIRST_W].task->prio));
	NEED(!kthread_stop_put(m));
	if (reclaim)
		release_actor(FIRST_W);
	entered(0, 0);
	release_actor(0);
	if (!reclaim) {
		entered(FIRST_W, 0);
		release_actor(FIRST_W);
	}
	NEED(READ_ONCE(payload) == 72);
	clean();
}

/* Four older readers share M's CPU. The fifth can run throughout this test.
 * Delay W2 after it actually enqueues so that the second grant is stable.
 */
static void rotation_case(void)
{
	struct task_struct *m, *held_writer;
	struct view first, next;
	int i, consumed = tail_retry ? 3 : 4;

	test = "rotation";
	holder(81);
	for (i = 0; i < 4; ++i) {
		spawn(i, OP_READ, -1, 0);
		queued(i, true);
	}
	spawn(LATE, OP_READ, tail_retry ? 82 : 83, 0);
	queued(LATE, true);
	spawn(FIRST_W, OP_WRITE, 81, 82);
	queued(FIRST_W, false);
	m = start_runner(&medium_runner);
	held_writer = start_runner(&delay_first);
	release_holder();
	first = snapshot();
	NEED(first.fifo == BIT(LATE) && first.count == (int)(READER_BIAS + 4));
#ifdef PROJ63_RWSEM_GRANT_NS
	NEED(first.grants == 0x0f);
#endif
	NEED(!kthread_stop_put(held_writer));
	entered(FIRST_W, 0);
	next = snapshot();
	report("after_expiry", next);
	NEED(next.fifo == (0x0f | BIT(LATE)) && !next.grants && !atomic_read(&inside_r) &&
	     next.order == (tail_retry ? 0x71234 : 0x12347));
	spawn(HIGH_W, OP_WRITE, 82, 83);
	queued(HIGH_W, false);
	held_writer = start_runner(&delay_high);
	release_actor(FIRST_W);
	if (tail_retry)
		entered(LATE, 0);
	next = snapshot();
	report("second_handoff", next);
	NEED(next.fifo == (tail_retry ? BIT(3) : BIT(LATE)) &&
	     next.count == (int)(READER_BIAS + 4));
#ifdef PROJ63_RWSEM_GRANT_NS
	NEED(next.grants == (tail_retry ? 0x07 : 0x0f));
#endif
	NEED(atomic_read(&inside_r) == (int)tail_retry && !completion_done(&actors[HIGH_W].entered));
	if (tail_retry)
		release_actor(LATE);
	NEED(!kthread_stop_put(m));
	for (i = 0; i < consumed; ++i) {
		entered(i, 0);
		release_actor(i);
	}
	NEED(!kthread_stop_put(held_writer));
	entered(HIGH_W, 0);
	release_actor(HIGH_W);
	i = tail_retry ? 3 : LATE;
	entered(i, 0);
	release_actor(i);
	NEED(READ_ONCE(payload) == 83);
	clean();
}

static void downgrade_case(void)
{
	struct task_struct *held_writer;
	struct view v;

	test = "downgrade";
	holder(51);
	spawn(0, OP_READ, 51, 0);
	queued(0, true);
	spawn(1, OP_READ, 51, 0);
	queued(1, true);
	spawn(FIRST_W, OP_WRITE, 51, 52);
	queued(FIRST_W, false);
	atomic_dec(&inside_w);
	atomic_inc(&inside_r);
	held_writer = start_runner(&delay_first);
	downgrade_write(&sem);
	entered(0, 0);
	entered(1, 0);
	NEED(!kthread_stop_put(held_writer));
	v = wait_draining(3);
	report("three", v);
	NEED(!v.fifo && atomic_read(&inside_r) == 3);
	release_actor(0);
	release_actor(1);
	spawn(TRY_W, OP_TRY_WRITE, 51, 0);
	entered(TRY_W, -EBUSY);
	join(TRY_W);
	NEED(!completion_done(&actors[FIRST_W].entered));
	atomic_dec(&inside_r);
	up_read(&sem);
	entered(FIRST_W, 0);
	release_actor(FIRST_W);
	NEED(READ_ONCE(payload) == 52);
	clean();
}

static void transfer_case(void)
{
	struct task_struct *held_writer;
	struct view v;

	test = "transfer";
	holder(61);
	spawn(0, OP_XFER, 61, 0);
	queued(0, true);
	spawn(FIRST_W, OP_WRITE, 61, 62);
	queued(FIRST_W, false);
	held_writer = start_runner(&delay_first);
	release_holder();
	entered(0, 0);
	join(0);
	NEED(!kthread_stop_put(held_writer));
	v = wait_draining(1);
	report("after_reader_exit", v);
	NEED(!v.tracked && !v.fifo && !completion_done(&actors[FIRST_W].entered));
	atomic_dec(&inside_r);
	up_read_non_owner(&sem);
	entered(FIRST_W, 0);
	release_actor(FIRST_W);
	NEED(READ_ONCE(payload) == 62);
	clean();
}

static int run_suite(void *unused)
{
	batch_case();
	cancel_before();
	cancel_after();
	downgrade_case();
	transfer_case();
	reserved_case();
	if (reclaim)
		rotation_case();
	pr_info("P63PG done cases=%d reclaim=%d tail=%d reader_pi=%d lockdep=%d\n",
		6 + reclaim, reclaim, tail_retry, IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI), IS_ENABLED(CONFIG_PROVE_LOCKING));
	kthread_complete_and_exit(&suite_done, 0);
}

static int __init progress_init(void)
{
	struct task_struct *p;

	if (!enabled)
		return 0;
	NEED(num_online_cpus() >= 4 && PROJ63_RWSEM_GRANT_BATCH == 4);
	p = kthread_create(run_suite, NULL, "p63pg/control");
	NEED(!IS_ERR(p));
	get_task_struct(p);
	kthread_bind(p, 0);
	wake_up_process(p);
	NEED(wait_for_completion_timeout(&suite_done, 45 * HZ));
	NEED(!kthread_stop_put(p));
	return 0;
}
late_initcall(progress_init);
