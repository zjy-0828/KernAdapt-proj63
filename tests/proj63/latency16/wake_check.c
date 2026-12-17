// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, AI-assisted #36/#39 diagnostic in kernel/locking. The count case
 * deliberately widens an exit window. Its times are not latency samples.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/preempt.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/sched/wake_q.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

#if !defined(CONFIG_SMP) || !defined(CONFIG_PROJ63_RWSEM_READER_PI) || \
    !defined(PROJ63_COUNT_WAKE_AVAILABLE) || defined(CONFIG_PREEMPT_RT)
#error "wake_check needs the non-RT SMP selected reader and count-wake implementation"
#endif

enum wake_case { PARK_GUARD, SPIN_TO_COUNT, ANONYMOUS, KILL_BEFORE, KILL_AFTER };
enum wake_role { LOW_READER, HIGH_WRITER, NROLES };

struct wake_actor {
	struct task_struct *task;
	struct completion ready, start, done;
	int role, base, final, rc;
	unsigned long sleeps;
};

static struct wake_actor actors[NROLES];
static struct rw_semaphore subject;
static struct proj63_rwsem_reader_bank bank;
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(release_low);
static atomic_t occupancy, wake_events[3], fault;
static DECLARE_COMPLETION(retire_high);
static bool enabled, cancel_enabled, run_exit, window_open, window_done;
static bool idle_enabled, idle_round;
static bool early, tag_cancel;
static atomic_t early_events;
static DECLARE_COMPLETION(preempted);
static int scenario;
static unsigned int stage;

#define CHECK(x) do { if (!(x)) panic("P63WAKE FAIL case=%d stage=%u line=%d fault=%d events=%d/%d/%d", \
		scenario, stage, __LINE__, atomic_read(&fault), atomic_read(&wake_events[0]), \
		atomic_read(&wake_events[1]), atomic_read(&wake_events[2])); } while (0)

static int __init wake_select(char *arg)
{
	enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.wakecheck=", wake_select);

static int __init wake_cancel_select(char *arg)
{
	cancel_enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.wakecancel=", wake_cancel_select);

static int __init wake_idle_select(char *arg)
{
	idle_enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.wakeidle=", wake_idle_select);

static void await_event(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, 5 * HZ));
}

/* Check switch-out, not just the state set by the optimistic spin loop. */
static bool off_cpu_wait(struct task_struct *t)
{
	return !smp_load_acquire(&t->on_cpu) &&
	       (READ_ONCE(t->__state) & TASK_UNINTERRUPTIBLE);
}

static void record_fault(int code)
{
	atomic_cmpxchg(&fault, 0, code);
}

/* CPU 0 delivers SIGKILL to a parked guard waiter. Hold the pending
 * wake until H has returned from the killable operation and unwound PI.
 * The phase 1 path must not touch the semaphore.
 */
static void signal_window(struct task_struct *high)
{
	u64 limit = ktime_get_ns() + 100000000ULL;

	smp_store_release(&window_open, true);
	while (!smp_load_acquire(&window_done)) {
		if (ktime_get_ns() >= limit) {
			record_fault(10);
			return;
		}
		cpu_relax();
	}
	if (READ_ONCE(high->wake_q.next) != WAKE_Q_TAIL ||
	    READ_ONCE(high->pi_blocked_on) || READ_ONCE(high->prio) != high->normal_prio)
		record_fault(11);
}

/* No lock acquisition, sleeping, logging or scheduler calls in the probe.
 * Both task references survive all callbacks, including the post-count hook.
 * The two CPUs may see phase 2 before phase 0; allow either arrival order.
 */
void p63_wake_event(struct rw_semaphore *sem, unsigned int phase);
void p63_wake_event(struct rw_semaphore *sem, unsigned int phase)
{
	struct task_struct *high;
	u64 deadline;

	if (sem != &subject)
		return;
	high = actors[HIGH_WRITER].task;
	if (phase == 4) {
		struct rt_mutex_base *guard = &bank.slots[0].guard;

		if (!tag_cancel)
			return;
		/* Outside both wait locks. H cancels before we choose the
		 * slow unlock. Only the owner may release the empty guard.
		 */
		if (irqs_disabled() || current != actors[LOW_READER].task ||
		    READ_ONCE(guard->owner) == current || rt_mutex_owner(guard) != current ||
		    !off_cpu_wait(high) || !READ_ONCE(high->pi_blocked_on))
			record_fault(13);
		deadline = ktime_get_ns() + 150000000ULL;
		smp_store_release(&window_open, true);
		while (!smp_load_acquire(&window_done)) {
			if (ktime_get_ns() >= deadline) {
				record_fault(14);
				return;
			}
			cpu_relax();
		}
		if (READ_ONCE(high->pi_blocked_on) || READ_ONCE(high->wake_q.next) ||
		    READ_ONCE(current->prio) != current->normal_prio ||
		    rt_mutex_owner(guard) != current || rt_mutex_has_waiters(guard) ||
		    rt_mutex_base_is_locked(&sem->rwbase.rtmutex))
			record_fault(15);
		return;
	}
	if (phase == 3) {
		struct rt_mutex_base *guard = &bank.slots[0].guard;

		/* After decrement, while the donor is still queued. */
		if (!early || !irqs_disabled() || current != actors[LOW_READER].task ||
		    atomic_read(&sem->rwbase.readers) ||
		    rt_mutex_owner(&sem->rwbase.rtmutex) != high ||
		    rt_mutex_owner(guard) != current || !rt_mutex_has_waiters(guard) ||
		    rt_mutex_top_waiter(guard)->task != high ||
		    rt_mutex_top_waiter(guard) != READ_ONCE(high->pi_blocked_on) ||
		    READ_ONCE(current->prio) != high->normal_prio)
			record_fault(12);
		atomic_inc(&early_events);
		return;
	}
	if (phase == 2) {
		if (current != high || !irqs_disabled())
			record_fault(2);
		atomic_inc(&wake_events[2]);
		return;
	}
	if (phase > 2 || current != actors[LOW_READER].task) {
		record_fault(3);
		return;
	}
	/* Only the address comparison above is permitted after physical
	 * release. The outstanding private guard queue must still own H's
	 * wake node, even after a count wake tried to queue H again.
	 */
	if (phase == 1) {
		if (READ_ONCE(high->wake_q.next) != WAKE_Q_TAIL ||
		    (scenario != KILL_BEFORE && !off_cpu_wait(high)) ||
		    atomic_read(&wake_events[0]) != 1)
			record_fault(4);
		if (scenario == KILL_AFTER)
			signal_window(high);
		atomic_inc(&wake_events[1]);
		return;
	}
	if (irqs_disabled() || !preempt_count() ||
	    READ_ONCE(current->prio) != current->normal_prio ||
	    READ_ONCE(high->wake_q.next) != WAKE_Q_TAIL ||
	    atomic_read(&sem->rwbase.readers) != 1)
		record_fault(5);
	atomic_inc(&wake_events[0]);
	if (scenario == PARK_GUARD || scenario >= KILL_BEFORE) {
		if (!off_cpu_wait(high) || !READ_ONCE(high->pi_blocked_on))
			record_fault(6);
		if (scenario == KILL_BEFORE)
			signal_window(high);
		return;
	}
	if (scenario != SPIN_TO_COUNT) {
		record_fault(7);
		return;
	}
	/* H can take the ownerless guard without a wake. Keep the count at
	 * one until H has published the sleep flag and really switched out.
	 * If H parked on the guard instead, let the pending wake drain, then
	 * fail the trial explicitly outside the preemption-disabled section.
	 */
	deadline = ktime_get_ns() + 20000000ULL;
	do {
		if (off_cpu_wait(high)) {
			if (READ_ONCE(high->pi_blocked_on)) {
				record_fault(8);
				return;
			}
			if (atomic_read(&wake_events[2]))
				return;
		}
		cpu_relax();
	} while (ktime_get_ns() < deadline);
	record_fault(9);
}

/*
 * The selected service requires non-sleeping read sections. Park H by
 * preempting L on CPU 1 even after PI, without blocking L on a completion.
 * CPU 0 releases both tasks once H has really switched out.
 */
static int preempt_reader(void *arg)
{
	u64 limit = ktime_get_ns() + 1000000000ULL;

	CHECK(raw_smp_processor_id() == 1 && current->normal_prio == 9);
	complete(&preempted);
	while (!smp_load_acquire(&run_exit)) {
		CHECK(ktime_get_ns() < limit);
		cpu_relax();
	}
	return 0;
}

static int wake_worker(void *arg)
{
	struct wake_actor *a = arg;
	unsigned long switches, until;

	a->base = current->normal_prio;
	CHECK(a->base == (a->role == LOW_READER ? 89 : 19));
	CHECK(raw_smp_processor_id() == (a->role == LOW_READER ? 1 : 3));
	complete(&a->ready);
	await_event(&a->start);
	switches = current->nvcsw;
	if (a->role == LOW_READER) {
		if (scenario == ANONYMOUS)
			CHECK(down_read_trylock(&subject));
		else
			down_read(&subject);
		CHECK(!atomic_cmpxchg(&occupancy, 0, 1));
		switches = current->nvcsw;
		complete(&held);
		if (scenario == SPIN_TO_COUNT || idle_round) {
			until = jiffies + 5 * HZ;
			while (!smp_load_acquire(&run_exit)) {
				CHECK(time_before(jiffies, until));
				cpu_relax();
			}
		} else {
			await_event(&release_low);
		}
		CHECK(atomic_cmpxchg(&occupancy, 1, 0) == 1);
		up_read(&subject);
		if (idle_round)
			CHECK(current->nvcsw == switches);
	} else {
		if (scenario >= KILL_BEFORE) {
			allow_signal(SIGKILL);
			a->rc = down_write_killable(&subject);
			a->sleeps = current->nvcsw - switches;
			CHECK(fatal_signal_pending(current));
			CHECK(READ_ONCE(current->wake_q.next) == (tag_cancel ? NULL : WAKE_Q_TAIL));
			/* The ownerless guard is tried before checking signals.
			 * The initial physical try also wins at zero. At one,
			 * the count loop sees SIGKILL before it can park.
			 */
			CHECK(a->rc == (scenario == KILL_BEFORE ? -EINTR : 0));
			if (a->rc) {
				CHECK(atomic_read(&subject.rwbase.readers) == READER_BIAS + 1);
				CHECK(!rt_mutex_base_is_locked(&subject.rwbase.rtmutex));
				CHECK(!!rt_mutex_base_is_locked(&bank.slots[0].guard) == tag_cancel);
				goto restored;
			}
		} else {
#ifdef P63_PRECOUNT_CHECK
			/* Preserve the original guard-to-count race on a genuine
			 * killable request, which cannot use the new fast path.
			 */
			if (!early && scenario != ANONYMOUS)
				CHECK(!down_write_killable(&subject));
			else
#endif
				down_write(&subject);
			a->sleeps = current->nvcsw - switches;
		}
		CHECK(!atomic_cmpxchg(&occupancy, 0, 100));
		CHECK(rt_mutex_owner(&subject.rwbase.rtmutex) == current);
		CHECK(atomic_read(&subject.rwbase.readers) == WRITER_BIAS);
		if (scenario < KILL_BEFORE && !(early && scenario == SPIN_TO_COUNT))
			CHECK(!READ_ONCE(current->wake_q.next));
		CHECK(atomic_cmpxchg(&occupancy, 100, 0) == 100);
		up_write(&subject);
	}
restored:
	a->final = READ_ONCE(current->prio);
	CHECK(a->final == a->base && !READ_ONCE(current->pi_blocked_on));
	complete(&a->done);
	if (a->role == HIGH_WRITER && scenario >= KILL_BEFORE)
		await_event(&retire_high);
	return 0;
}

static void prepare(int role)
{
	struct wake_actor *a = &actors[role];
	struct sched_param param = { .sched_priority = role == LOW_READER ? 10 : 80 };
	struct task_struct *t;

	*a = (struct wake_actor){ .role = role };
	init_completion(&a->ready);
	init_completion(&a->start);
	init_completion(&a->done);
	t = kthread_create(wake_worker, a, "p63wake/%d", role);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, role == LOW_READER ? 1 : 3);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	await_event(&a->ready);
}

static void wait_for_path(void)
{
	struct task_struct *l = actors[LOW_READER].task;
	struct task_struct *h = actors[HIGH_WRITER].task;
	struct rt_mutex_base *gate = &subject.rwbase.rtmutex;
	struct rt_mutex_base *guard = &bank.slots[0].guard;
	struct rt_mutex_base *lock = scenario == ANONYMOUS ? gate : guard;
	unsigned long flags;
	u64 limit = ktime_get_ns() + 250000000ULL;
	bool hit;

	do {
		raw_spin_lock_irqsave(&lock->wait_lock, flags);
		hit = rt_mutex_owner(gate) == h && atomic_read(&subject.rwbase.readers) == 1;
		if (scenario == ANONYMOUS) {
			hit = hit && bank.progress.sleeping_for_count && off_cpu_wait(h) &&
			      !READ_ONCE(h->pi_blocked_on) && READ_ONCE(l->prio) == l->normal_prio &&
			      atomic_read(&wake_events[2]) && !rt_mutex_base_is_locked(guard);
		} else {
			hit = hit && rt_mutex_owner(guard) == l && rt_mutex_has_waiters(guard) &&
			      rt_mutex_top_waiter(guard)->task == h &&
			      rt_mutex_top_waiter(guard) == READ_ONCE(h->pi_blocked_on) &&
			      READ_ONCE(l->prio) == h->normal_prio;
			if (scenario != SPIN_TO_COUNT)
				hit = hit && off_cpu_wait(h);
			else
				hit = hit && READ_ONCE(h->on_cpu) && READ_ONCE(l->on_cpu);
		}
		raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
		if (hit)
			return;
		if (scenario == SPIN_TO_COUNT && off_cpu_wait(h) && READ_ONCE(h->pi_blocked_on))
			break;
		usleep_range(50, 100);
	} while (ktime_get_ns() < limit);
	CHECK(false);
}

static void run_case(int which)
{
	struct task_struct *blocker = NULL;
	int i;

	scenario = which;
	stage = 0;
	reinit_completion(&held);
	reinit_completion(&release_low);
	run_exit = false;
	window_open = window_done = false;
	reinit_completion(&retire_high);
	atomic_set(&fault, 0);
	atomic_set(&early_events, 0);
	for (i = 0; i < 3; i++)
		atomic_set(&wake_events[i], 0);
	if (idle_round && which != SPIN_TO_COUNT) {
		struct sched_param param = { .sched_priority = 90 };

		reinit_completion(&preempted);
		blocker = kthread_create(preempt_reader, NULL, "p63wake/preempt");
		CHECK(!IS_ERR(blocker));
		get_task_struct(blocker);
		kthread_bind(blocker, 1);
		CHECK(!sched_setscheduler_nocheck(blocker, SCHED_FIFO, &param));
	}
	prepare(LOW_READER);
	prepare(HIGH_WRITER);
	complete(&actors[LOW_READER].start);
	await_event(&held);
	CHECK(atomic_read(&occupancy) == 1);
	CHECK(!!bank.slots[0].task == (which != ANONYMOUS));
	if (which != ANONYMOUS)
		CHECK(bank.slots[0].task == actors[LOW_READER].task);
	if (blocker) {
		wake_up_process(blocker);
		await_event(&preempted);
	}
	stage = 1;
	complete(&actors[HIGH_WRITER].start);
	wait_for_path();
	CHECK(!READ_ONCE(actors[HIGH_WRITER].task->wake_q.next));
	stage = 2;
	if (which == SPIN_TO_COUNT || idle_round)
		smp_store_release(&run_exit, true);
	else
		complete(&release_low);
	if (which >= KILL_BEFORE) {
		struct task_struct *h = actors[HIGH_WRITER].task;
		u64 limit = ktime_get_ns() + 250000000ULL;

		while (!smp_load_acquire(&window_open)) {
			CHECK(ktime_get_ns() < limit);
			cpu_relax();
		}
		CHECK(off_cpu_wait(h) && READ_ONCE(h->pi_blocked_on));
		CHECK(READ_ONCE(h->wake_q.next) == (tag_cancel ? NULL : WAKE_Q_TAIL));
		CHECK(!send_sig(SIGKILL, h, 1));
		await_event(&actors[HIGH_WRITER].done);
		smp_store_release(&window_done, true);
	}
	await_event(&actors[LOW_READER].done);
	CHECK(!atomic_read(&fault));
	CHECK(atomic_read(&early_events) == early);
	CHECK(atomic_read(&wake_events[0]) == (!early && !tag_cancel && which != ANONYMOUS));
	CHECK(atomic_read(&wake_events[1]) == (!early && !tag_cancel && which != ANONYMOUS));
	CHECK(!!atomic_read(&wake_events[2]) ==
	      (!early && (which == SPIN_TO_COUNT || which == ANONYMOUS)));
	if (which >= KILL_BEFORE) {
		CHECK(!READ_ONCE(actors[HIGH_WRITER].task->wake_q.next));
		complete(&retire_high);
	} else {
		await_event(&actors[HIGH_WRITER].done);
	}
	/* A spinner may return before the guard wake has finished.
	 * Check the queue after both return, with both references held.
	 */
	CHECK(!READ_ONCE(actors[HIGH_WRITER].task->wake_q.next));
	if (early && which == SPIN_TO_COUNT)
		CHECK(!actors[HIGH_WRITER].sleeps);
	else
		CHECK(actors[HIGH_WRITER].sleeps > 0);
	for (i = 0; i < NROLES; i++)
		CHECK(!kthread_stop_put(actors[i].task));
	if (blocker)
		CHECK(!kthread_stop_put(blocker));
	stage = 3;
	CHECK(!atomic_read(&occupancy));
	CHECK(!bank.progress.sleeping_for_count && !atomic64_read(&bank.progress.writer_expires));
	CHECK(!rt_mutex_base_is_locked(&subject.rwbase.rtmutex));
	CHECK(!rt_mutex_has_waiters(&subject.rwbase.rtmutex));
	CHECK(atomic_read(&subject.rwbase.readers) == READER_BIAS);
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		CHECK(!bank.slots[i].task && !bank.slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&bank.slots[i].guard));
		CHECK(!rt_mutex_has_waiters(&bank.slots[i].guard));
	}
	CHECK(down_write_trylock(&subject));
	up_write(&subject);
	if (tag_cancel) {
		pr_info("P63TAG stale=1 rc=%d restored=1 reusable=1\n", actors[HIGH_WRITER].rc);
		return;
	}
	if (early) {
		pr_info("P63PRECOUNT case=%d idle=%d writer_nv=%lu early=1 count_wait=0 restored=1 reusable=1\n",
			which, idle_round, actors[HIGH_WRITER].sleeps);
		return;
	}
	if (which >= KILL_BEFORE) {
		pr_info("P63WAKECANCEL case=%d phase=%d pending=1 rc=%d drained=1 writer_nv=%lu restored=1 reusable=1\n",
			which, which == KILL_AFTER, actors[HIGH_WRITER].rc,
			actors[HIGH_WRITER].sleeps);
		return;
	}
	pr_info("P63WAKE case=%d guard_wake=%d after_count=%d count_wait=%d writer_nv=%lu restored=1 reusable=1\n",
		which, atomic_read(&wake_events[0]), atomic_read(&wake_events[1]),
		atomic_read(&wake_events[2]), actors[HIGH_WRITER].sleeps);
}

static void check_precount(void)
{
#ifdef P63_PRECOUNT_CHECK
	early = true;
	run_case(PARK_GUARD);
	run_case(SPIN_TO_COUNT);
	early = false;
#endif
}

static int __init wake_check_init(void)
{
	cpumask_t saved;
	int i;

	if (!enabled && !idle_enabled)
		return 0;
	CHECK(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&subject, &bank);
	run_case(PARK_GUARD);
	run_case(SPIN_TO_COUNT);
	run_case(ANONYMOUS);
	if (cancel_enabled || idle_enabled) {
		run_case(KILL_BEFORE);
		run_case(KILL_AFTER);
		pr_info("P63WAKECANCEL PASS\n");
	}
#ifdef P63_TAG_CHECK
	tag_cancel = true;
	run_case(KILL_BEFORE);
	tag_cancel = false;
#endif
	check_precount();
	if (idle_enabled) {
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
		CHECK(!bank.progress.assist);
		CHECK(!proj63_rwsem_assist_start(&subject, &bank, 2));
		CHECK(bank.progress.assist);
		idle_round = true;
		pr_info("P63WAKEIDLE BEGIN cpu=2\n");
		for (i = PARK_GUARD; i <= KILL_AFTER; i++)
			run_case(i);
		check_precount();
		idle_round = false;
		CHECK(!proj63_rwsem_assist_stop(&subject, &bank));
		CHECK(!bank.progress.assist);
#else
		panic("P63WAKEIDLE requires selected rwsem assist");
#endif
	}
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	if (idle_enabled)
		pr_info("P63WAKEIDLE PASS jobs=0 cases=5\n");
	pr_info("P63WAKE PASS\n");
	return 0;
}
late_initcall(wake_check_init);
