// SPDX-License-Identifier: GPL-2.0
/*
 * Two actual write APIs, one reservation protocol, two independent objects.
 * Only normal blocking entry and signal-aware cancellation are exercised.
 * No reservation is manufactured by changing a deadline or taking a helper
 * directly. A high-priority writer holds each gate while a lower-priority
 * writer naturally enters the existing admission protocol.
 */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/proj63_group_rwsem.h>
#include <uapi/linux/sched/types.h>

#if !defined(CONFIG_PROJ63_GROUP_PI) || !defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_BUG)
#error "reservation acceptance requires GROUP, Q RWSEM PI and BUG"
#endif

enum resv_target { RESV_Q, RESV_GROUP, RESV_TARGETS };

static struct rw_semaphore resv_q;
static struct proj63_rwsem_progress resv_q_progress;
static struct ka_group resv_group;

struct resv_snapshot {
	s64 a, b;
	u64 recent;
	unsigned int held;
};

struct resv_actor {
	enum resv_target target;
	int priority;
	bool killable;
	int rc;
	struct task_struct *task;
	struct completion ready, acquired, release, done;
};

static struct proj63_rwsem_progress *resv_progress(int target)
{
	return target == RESV_Q ? &resv_q_progress : &resv_group.progress;
}

static struct resv_snapshot resv_sample(int target)
{
	struct proj63_rwsem_progress *p = resv_progress(target);
	struct resv_snapshot s;

	s.a = atomic64_read_acquire(&p->writer_expires);
	s.b = atomic64_read_acquire(&p->spare_expires);
	s.recent = atomic64_read_acquire(&p->writer_recent);
	s.held = (rt_mutex_base_is_locked(&p->writer_admission) ? 1 : 0) |
		 (rt_mutex_base_is_locked(&p->writer_spare) ? 2 : 0);
	return s;
}

static unsigned int resv_deadline_mask(struct resv_snapshot s)
{
	return (s.a > 0 ? 1 : 0) | (s.b > 0 ? 2 : 0);
}

static bool resv_equal(struct resv_snapshot a, struct resv_snapshot b)
{
	return a.a == b.a && a.b == b.b && a.held == b.held &&
	       a.recent == b.recent;
}

static void resv_clear(struct resv_snapshot s)
{
	BUG_ON(s.a || s.b || s.held);
}

static void resv_held(struct resv_snapshot s)
{
	BUG_ON(s.a < 0 || s.b < 0 ||
	       (s.held != 1 && s.held != 2) ||
	       resv_deadline_mask(s) != s.held);
}

static void resv_expect(struct completion *event)
{
	BUG_ON(!wait_for_completion_timeout(event, 5 * HZ));
}

static int resv_worker(void *arg)
{
	struct resv_actor *a = arg;
	struct sched_attr attr = {
		.size = sizeof(attr), .sched_policy = SCHED_FIFO,
		.sched_priority = a->priority,
	};
	int rc = 0;

	BUG_ON(sched_setattr_nocheck(current, &attr));
	if (a->killable)
		allow_signal(SIGKILL);
	complete(&a->ready);

	if (a->target == RESV_Q) {
		if (a->killable)
			rc = down_write_killable(&resv_q);
		else
			down_write(&resv_q);
	} else {
		rc = ka_write(&resv_group, a->killable);
	}
	WRITE_ONCE(a->rc, rc);
	if (!rc) {
		complete(&a->acquired);
		wait_for_completion(&a->release);
		if (a->target == RESV_Q)
			up_write(&resv_q);
		else
			ka_write_end(&resv_group);
	}
	complete(&a->done);
	return 0;
}

static void resv_start(struct resv_actor *a, enum resv_target target,
		       int priority, bool killable)
{
	a->target = target;
	a->priority = priority;
	a->killable = killable;
	a->rc = -EINPROGRESS;
	init_completion(&a->ready);
	init_completion(&a->acquired);
	init_completion(&a->release);
	init_completion(&a->done);
	a->task = kthread_create(resv_worker, a, "resv-%d-%d", target, priority);
	BUG_ON(IS_ERR(a->task));
	get_task_struct(a->task);
	wake_up_process(a->task);
	resv_expect(&a->ready);
}

static bool resv_pi_waiting(struct task_struct *t)
{
	unsigned long flags;
	bool waiting;

	raw_spin_lock_irqsave(&t->pi_lock, flags);
	waiting = t->pi_blocked_on != NULL;
	raw_spin_unlock_irqrestore(&t->pi_lock, flags);
	return waiting;
}

/*
 * Each gate has a parked exclusive holder and at most one pending request.
 * The holder has strictly higher priority. A non-killable request must
 * reserve exactly one slot before sleeping on its gate. The killable path
 * must be waiting on PI without claiming either slot. Three successive
 * samples avoid treating a transient deadline or waiter setup as evidence.
 */
static void resv_await_pending(struct resv_actor *a, bool reserve)
{
	unsigned long until = jiffies + 5 * HZ;
	int stable = 0;

	while (stable < 3) {
		struct resv_snapshot s = resv_sample(a->target);
		bool ok;

		BUG_ON(completion_done(&a->acquired) ||
		       completion_done(&a->done));
		ok = resv_pi_waiting(a->task) &&
		     (reserve ?
		      (s.held == 1 || s.held == 2) &&
		      s.a >= 0 && s.b >= 0 &&
		      s.held == resv_deadline_mask(s) :
		      !s.a && !s.b && !s.held);
		stable = ok ? stable + 1 : 0;
		BUG_ON(time_after(jiffies, until));
		if (stable < 3)
			usleep_range(1000, 2000);
	}
}

static void resv_finish(struct resv_actor *a)
{
	complete(&a->release);
	resv_expect(&a->done);
	BUG_ON(READ_ONCE(a->rc));
	put_task_struct(a->task);
}

static void resv_cancel(struct resv_actor *a, int trial)
{
	/* Both holders remain parked; acquisition cannot win this race. */
	BUG_ON(send_sig(SIGKILL, a->task, 1));
	resv_expect(&a->done);
	BUG_ON(completion_done(&a->acquired) || READ_ONCE(a->rc) != -EINTR);
	pr_info("RESERVATION_CANCEL trial=%d target=%d rc=%d\n",
		trial, a->target, READ_ONCE(a->rc));
	put_task_struct(a->task);
}

static void resv_record(int trial, int step, struct resv_snapshot s[RESV_TARGETS])
{
	s[RESV_Q] = resv_sample(RESV_Q);
	s[RESV_GROUP] = resv_sample(RESV_GROUP);
	pr_info("RESERVATION trial=%d step=%d q_a=%lld q_b=%lld q_held=%u q_recent=%llu g_a=%lld g_b=%lld g_held=%u g_recent=%llu\n",
		trial, step,
		(long long)s[RESV_Q].a, (long long)s[RESV_Q].b,
		s[RESV_Q].held, (unsigned long long)s[RESV_Q].recent,
		(long long)s[RESV_GROUP].a, (long long)s[RESV_GROUP].b,
		s[RESV_GROUP].held, (unsigned long long)s[RESV_GROUP].recent);
}

static void __init resv_trial(int first)
{
	/* Trials run serially and wait for every actor before reuse. */
	static struct resv_actor holder[RESV_TARGETS] __initdata;
	static struct resv_actor writer[RESV_TARGETS] __initdata;
	static struct resv_actor cancel __initdata;
	static struct resv_snapshot s[8][RESV_TARGETS] __initdata;
	int peer = first ^ 1, t;
	bool own, separate, ready;

	/* Q's ordinary dynamic sidecar and GROUP's embedded sidecar. */
	proj63_init_rwsem_progress_only(&resv_q, &resv_q_progress);
	ka_group_init(&resv_group);
	own = resv_q.read_progress == &resv_q_progress;
	separate = resv_q.read_progress != &resv_group.progress &&
		&resv_q_progress.writer_admission != &resv_group.progress.writer_admission &&
		&resv_q_progress.writer_admission != &resv_group.progress.writer_spare &&
		&resv_q_progress.writer_spare != &resv_group.progress.writer_admission &&
		&resv_q_progress.writer_spare != &resv_group.progress.writer_spare;
	ready = resv_q_progress.writer_admission_ready &&
		resv_group.progress.writer_admission_ready;
	BUG_ON(!own || !separate || !ready);
	pr_info("RESERVATION_LAYOUT trial=%d q_own=%d separate=%d ready=%d\n",
		first, own, separate, ready);

	for (t = 0; t < RESV_TARGETS; t++) {
		resv_start(&holder[t], t, 70, false);
		resv_expect(&holder[t].acquired);
	}
	resv_record(first, 0, s[0]);
	resv_clear(s[0][first]);
	resv_clear(s[0][peer]);

	resv_start(&writer[first], first, 20, false);
	resv_await_pending(&writer[first], true);
	resv_record(first, 1, s[1]);
	resv_held(s[1][first]);
	BUG_ON(!resv_equal(s[1][peer], s[0][peer]));

	/* Cancel a normal signal-aware waiter on the other gate. It must
	 * neither reserve on its own object nor disturb its peer's slot.
	 */
	resv_start(&cancel, peer, 20, true);
	resv_await_pending(&cancel, false);
	resv_record(first, 2, s[2]);
	for (t = 0; t < RESV_TARGETS; t++)
		BUG_ON(!resv_equal(s[2][t], s[1][t]));
	resv_cancel(&cancel, first);
	resv_record(first, 3, s[3]);
	for (t = 0; t < RESV_TARGETS; t++)
		BUG_ON(!resv_equal(s[3][t], s[2][t]));

	resv_start(&writer[peer], peer, 20, false);
	resv_await_pending(&writer[peer], true);
	resv_record(first, 4, s[4]);
	resv_held(s[4][peer]);
	BUG_ON(!resv_equal(s[4][first], s[3][first]));

	/* Keep the newly acquired write lock parked after successful return:
	 * the reservation has to be retired by entry, not by write unlock.
	 */
	resv_finish(&holder[first]);
	resv_expect(&writer[first].acquired);
	resv_record(first, 5, s[5]);
	resv_clear(s[5][first]);
	BUG_ON(s[5][first].recent != s[4][first].recent ||
	       !resv_equal(s[5][peer], s[4][peer]));
	resv_finish(&writer[first]);

	resv_finish(&holder[peer]);
	resv_expect(&writer[peer].acquired);
	resv_record(first, 6, s[6]);
	resv_clear(s[6][peer]);
	BUG_ON(s[6][peer].recent != s[5][peer].recent ||
	       !resv_equal(s[6][first], s[5][first]));
	resv_finish(&writer[peer]);

	/* Both objects are now quiescent and independently reusable. */
	BUG_ON(!down_write_trylock(&resv_q));
	up_write(&resv_q);
	BUG_ON(!ka_try_write(&resv_group));
	ka_write_end(&resv_group);
	resv_record(first, 7, s[7]);
	for (t = 0; t < RESV_TARGETS; t++)
		BUG_ON(!resv_equal(s[7][t], s[6][t]));
}

static int __init resv_init(void)
{
#ifdef KA_MULTI_TEST
	if (test4 != 16)
		return 0;
#endif
	resv_trial(RESV_Q);
	resv_trial(RESV_GROUP);
	pr_info("RESERVATION PASS trials=2\n");
	return 0;
}
late_initcall(resv_init);
