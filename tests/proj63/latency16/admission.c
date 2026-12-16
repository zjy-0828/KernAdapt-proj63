// SPDX-License-Identifier: GPL-2.0-only
/* C (09+10+11) only. Copy to kernel/locking for the private waiter types.
 * FIFO H -> admission -> L -> gate -> O [-> guard -> R].
 * Killable K bypasses admission, becomes top on the gate, then cancels.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if defined(CONFIG_PROJ63_RWSEM_PI) && defined(CONFIG_PROJ63_RWSEM_READER_PI)
#include "rtmutex_common.h"

enum role { HOLDER, LOW, HIGH, CANCEL, READER, NROLE };
static const int fifo[] = { 35, 10, 65, 85, 5 };
struct actor {
	struct task_struct *task;
	struct completion acquired, release, done;
	int id, base, final, rc, order;
};

struct instance {
	struct rw_semaphore sem;
	struct proj63_rwsem_reader_bank bank;
};
static struct instance cases[2];
static struct actor actors[NROLE];
static struct rw_semaphore *sem;
static struct proj63_rwsem_progress *progress;
static struct rt_mutex_base *gate, *admission, *guard;
static atomic_t inside, sequence;
static bool enabled;
static int scenario, stage;

#define LIMIT (5 * HZ)
#define CHECK(x) do { if (!(x)) panic("P63ADMIT FAIL case=%d stage=%d line=%d", \
				     scenario, stage, __LINE__); } while (0)

static int __init admit_select(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.admit=", admit_select);

static void await_event(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, LIMIT));
}

static int actor_main(void *arg)
{
	struct actor *a = arg;

	a->base = current->normal_prio;
	CHECK(current->prio == a->base && raw_smp_processor_id() == a->id + 1);
	if (a->id == READER && scenario < 2) {
		down_read(sem);
		CHECK(!atomic_cmpxchg(&inside, 0, 1));
		complete(&a->acquired);
		await_event(&a->release);
		CHECK(atomic_cmpxchg(&inside, 1, 0) == 1);
		up_read(sem);
	} else {
		if (a->id == CANCEL && scenario < 2) {
			allow_signal(SIGKILL);
			a->rc = down_write_killable(sem);
		} else {
			down_write(sem);
		}
		if (!a->rc) {
			CHECK(!atomic_cmpxchg(&inside, 0, 100));
			CHECK(rt_mutex_owner(gate) == current);
			CHECK(atomic_read(&sem->rwbase.readers) == WRITER_BIAS);
			a->order = atomic_inc_return(&sequence);
			complete(&a->acquired);
			await_event(&a->release);
			CHECK(atomic_cmpxchg(&inside, 100, 0) == 100);
			up_write(sem);
		}
	}
	a->final = READ_ONCE(current->prio);
	CHECK(a->final == a->base && !READ_ONCE(current->pi_blocked_on));
	raw_spin_lock_irq(&current->pi_lock);
	CHECK(RB_EMPTY_ROOT(&current->pi_waiters.rb_root));
	raw_spin_unlock_irq(&current->pi_lock);
	complete(&a->done);
	return 0;
}

static void prepare_actor(int id, int priority)
{
	struct sched_param param = { .sched_priority = priority };
	struct actor *a = &actors[id];
	struct task_struct *t;

	*a = (struct actor){ .id = id };
	init_completion(&a->acquired);
	init_completion(&a->release);
	init_completion(&a->done);
	t = kthread_create(actor_main, a, "p63adm/%d", id);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, id + 1);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
}

static void start_actor(int id)
{
	prepare_actor(id, fifo[id]);
	wake_up_process(actors[id].task);
}

static void join_actor(int id)
{
	struct actor *a = &actors[id];

	await_event(&a->done);
	CHECK(a->rc == (id == CANCEL && scenario < 2 ? -EINTR : 0));
	CHECK(!kthread_stop_put(a->task));
}

static void finish_actor(int id)
{
	if (id != CANCEL || scenario >= 2)
		complete(&actors[id].release);
	join_actor(id);
}

/* A stack waiter never escapes its lock. Check both its queue position and
 * the identity of the actual dependency, including the current PI sort key.
 */
static void edge(struct rt_mutex_base *lock, int owner, int top, int donor)
{
	struct task_struct *t = actors[top].task;
	struct task_struct *o = actors[owner].task;
	int expected = actors[donor].task->normal_prio;
	unsigned long until = jiffies + LIMIT, flags;
	bool match;

	for (;;) {
		CHECK(time_before(jiffies, until));
		raw_spin_lock_irqsave(&lock->wait_lock, flags);
		match = rt_mutex_owner(lock) == o && rt_mutex_has_waiters(lock) &&
			rt_mutex_top_waiter(lock)->task == t &&
			rt_mutex_top_waiter(lock)->tree.prio == READ_ONCE(t->prio) &&
			rt_mutex_top_waiter(lock) == READ_ONCE(t->pi_blocked_on) &&
			READ_ONCE(o->prio) == expected;
		raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
		if (match)
			return;
		usleep_range(50, 150);
	}
}

static void snapshot(int donor)
{
	edge(admission, LOW, HIGH, HIGH);
	edge(gate, HOLDER, donor == CANCEL ? CANCEL : LOW, donor);
	if (scenario)
		edge(guard, READER, HOLDER, donor);
	CHECK(atomic_read(&sequence) == !scenario);
	CHECK(atomic_read(&sem->rwbase.readers) == (scenario ? 1 : WRITER_BIAS));
	pr_info("P63ADMIT chain case=%d stage=%d gate_top=%d low=%d holder=%d reader=%d\n",
		scenario, stage, donor == CANCEL ? CANCEL : LOW,
		READ_ONCE(actors[LOW].task->prio), READ_ONCE(actors[HOLDER].task->prio),
		scenario ? READ_ONCE(actors[READER].task->prio) : -1);
}

static void quiescent(void)
{
	int i;

	CHECK(!atomic_read(&inside));
	CHECK(atomic_read(&sem->rwbase.readers) == READER_BIAS);
	CHECK(!atomic64_read(&progress->writer_expires));
#ifdef PROJ63_WRITER_PAIR
	CHECK(!atomic64_read(&progress->spare_expires));
	CHECK(!rt_mutex_base_is_locked(&progress->writer_spare) &&
	      !rt_mutex_has_waiters(&progress->writer_spare));
#endif
	CHECK(!rt_mutex_base_is_locked(admission) && !rt_mutex_has_waiters(admission));
	CHECK(!rt_mutex_base_is_locked(gate) && !rt_mutex_has_waiters(gate));
	CHECK(list_empty(&progress->reader_waiters) && list_empty(&progress->reader_grants));
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		struct proj63_rwsem_reader *s = &sem->reader_pi[i];

		CHECK(!s->task && !s->depth);
		CHECK(!rt_mutex_base_is_locked(&s->guard) && !rt_mutex_has_waiters(&s->guard));
	}
}

static void run_case(int which)
{
	struct instance *inst = &cases[which];
	unsigned long until;
	s64 expires;

	scenario = which;
	stage = 0;
	atomic_set(&sequence, 0);
	sem = &inst->sem;
	init_rwsem_reader_pi(sem, &inst->bank);
	progress = sem->read_progress;
	CHECK(progress && progress->writer_admission_ready);
	gate = &sem->rwbase.rtmutex;
	admission = &progress->writer_admission;
	guard = &inst->bank.slots[0].guard;
	quiescent();
	if (scenario) {
		start_actor(READER);
		await_event(&actors[READER].acquired);
	}
	start_actor(HOLDER);
	if (scenario)
		edge(guard, READER, HOLDER, HOLDER);
	else
		await_event(&actors[HOLDER].acquired);

	stage = 1;
	start_actor(LOW);
	edge(gate, HOLDER, LOW, HOLDER);
	CHECK(rt_mutex_owner(admission) == actors[LOW].task);
	expires = atomic64_read_acquire(&progress->writer_expires);
	CHECK(expires > 0);
	until = jiffies + LIMIT;
	while ((s64)ktime_get_ns() < expires) {
		CHECK(time_before(jiffies, until));
		usleep_range(50, 150);
	}

	stage = 2;
	start_actor(HIGH);
	snapshot(HIGH);
	stage = 3;
	start_actor(CANCEL);
	snapshot(CANCEL);
	CHECK(!send_sig(SIGKILL, actors[CANCEL].task, 1));
	finish_actor(CANCEL);
	CHECK(!actors[CANCEL].order);
	stage = 4;
	snapshot(HIGH);
	CHECK(atomic64_read(&progress->writer_expires) == expires);

	stage = 5;
	if (scenario) {
		finish_actor(READER);
		await_event(&actors[HOLDER].acquired);
		edge(gate, HOLDER, LOW, HIGH);
	}
	finish_actor(HOLDER);
	await_event(&actors[LOW].acquired);
	CHECK(!atomic64_read(&progress->writer_expires));
	edge(gate, LOW, HIGH, HIGH);
	finish_actor(LOW);
	await_event(&actors[HIGH].acquired);
	finish_actor(HIGH);
	CHECK(actors[HOLDER].order == 1 && actors[LOW].order == 2 &&
	      actors[HIGH].order == 3 && atomic_read(&sequence) == 3);
	stage = 6;
	quiescent();
	down_read(sem);
	up_read(sem);
	CHECK(down_write_trylock(sem));
	up_write(sem);
	quiescent();
	pr_info("P63ADMIT case=%d cancel=%d order=1,2,3 restored=1 reusable=1\n",
		scenario, actors[CANCEL].rc);
}

#ifdef PROJ63_WRITER_PAIR
/*
 * READER is the otherwise idle CPU5 in these writer-only cases. All
 * slow writers are created before the first 2 ms reservation starts.
 */
enum pair_mode { LOW_FIRST, MID_FIRST, SPARE_ONLY, SPARE_OLDER, NPAIR };
static struct instance paired[NPAIR];

static bool pair_queued(int owner, int upper)
{
	struct task_struct *mid = actors[upper].task, *low = actors[LOW].task;
	struct rt_mutex_waiter *top, *next;
	struct rb_node *node;
	unsigned long flags;
	bool ok = false;

	raw_spin_lock_irqsave(&gate->wait_lock, flags);
	if (rt_mutex_owner(gate) != actors[owner].task || !rt_mutex_has_waiters(gate))
		goto out;
	top = rt_mutex_top_waiter(gate);
	node = rb_next(&top->tree.entry);
	if (!node || rb_next(node))
		goto out;
	next = rb_entry(node, struct rt_mutex_waiter, tree.entry);
	ok = top->task == mid && next->task == low &&
		top == READ_ONCE(mid->pi_blocked_on) && next == READ_ONCE(low->pi_blocked_on) &&
		top->tree.prio == (upper == READER ? 74 : 79) && next->tree.prio == 89;
out:
	raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
	return ok;
}

/*
 * FIFO25 now holds A, FIFO10 holds B, both waiting at the gate.
 * Release the holder before either deadline. FIFO25 wins on priority,
 * dropping A but not the gate. In the reuse case CPU4 is a normal
 * FIFO20 writer, not the killable actor of the cancellation tests.
 */
static bool spare_case(bool reuse, s64 b, s64 initial_margin)
{
	struct rt_mutex_base *spare = &progress->writer_spare;
	unsigned long until = jiffies + LIMIT;
	s64 a = 0, margin = 0;
	int last = reuse ? CANCEL : LOW;

	stage = 5;
	complete(&actors[HOLDER].release);
	await_event(&actors[READER].acquired);
	CHECK(!atomic64_read(&progress->writer_expires) && !rt_mutex_base_is_locked(admission));
	CHECK(atomic64_read(&progress->spare_expires) == b &&
	      rt_mutex_owner(spare) == actors[LOW].task);
	if (reuse) {
		/* Defer joining the old holder until both real queues are observed. */
		wake_up_process(actors[CANCEL].task);
		for (;;) {
			CHECK(time_before(jiffies, until));
			a = atomic64_read_acquire(&progress->writer_expires);
			if (a && rt_mutex_owner(admission) == actors[CANCEL].task &&
			    pair_queued(READER, CANCEL)) {
				margin = b - (s64)ktime_get_ns();
				if (margin > 0)
					break;
			}
			if ((s64)ktime_get_ns() >= b) {
				pr_info("P63ADMIT spare reuse=1 window=0 stage=refill a_ns=%lld b_ns=%lld\n",
					a, b);
				/* A late CPU4 could be waiting on B instead of the gate. */
				complete(&actors[LOW].release);
				complete(&actors[CANCEL].release);
				finish_actor(READER);
				join_actor(HOLDER);
				join_actor(LOW);
				join_actor(CANCEL);
				quiescent();
				return false;
			}
			cpu_relax();
		}
		CHECK(b < a);
	}
	join_actor(HOLDER);
	edge(gate, READER, last, READER);
	while ((s64)ktime_get_ns() < (reuse ? a : b)) {
		CHECK(time_before(jiffies, until));
		usleep_range(50, 150);
	}

	stage = 6;
	start_actor(HIGH);
	edge(spare, LOW, HIGH, HIGH);
	edge(gate, READER, LOW, HIGH);
	CHECK(atomic64_read(&progress->spare_expires) == b &&
	      atomic64_read(&progress->writer_expires) == a);
	if (reuse) {
		CHECK(rt_mutex_owner(admission) == actors[CANCEL].task &&
		      !rt_mutex_has_waiters(admission));
		CHECK(READ_ONCE(actors[CANCEL].task->prio) == actors[CANCEL].base);
	} else {
		CHECK(!rt_mutex_base_is_locked(admission));
	}

	stage = 7;
	finish_actor(READER);
	await_event(&actors[LOW].acquired);
	CHECK(!atomic64_read(&progress->spare_expires));
	if (reuse) {
		edge(admission, CANCEL, HIGH, HIGH);
		edge(gate, LOW, CANCEL, HIGH);
		CHECK(atomic64_read(&progress->writer_expires) == a);
		finish_actor(LOW);
		await_event(&actors[CANCEL].acquired);
	}
	stage = 8;
	edge(gate, last, HIGH, HIGH);
	CHECK(!rt_mutex_base_is_locked(spare) && !rt_mutex_has_waiters(spare));
	CHECK(!atomic64_read(&progress->writer_expires) && !rt_mutex_base_is_locked(admission));
	finish_actor(last);
	await_event(&actors[HIGH].acquired);
	finish_actor(HIGH);
	CHECK(actors[HOLDER].order == 1 && actors[READER].order == 2 &&
	      actors[LOW].order == 3 && (!reuse || actors[CANCEL].order == 4) &&
	      actors[HIGH].order == 4 + reuse && atomic_read(&sequence) == 4 + reuse);
	quiescent();
	CHECK(down_write_trylock(sem));
	up_write(sem);
	quiescent();
	pr_info("P63ADMIT spare reuse=%d window=1 initial_margin_ns=%lld refill_margin_ns=%lld a_ns=%lld b_ns=%lld pi=%s order=%s restored=1 reusable=1\n",
		reuse, initial_margin, margin, a, b, reuse ? "B,A,gate" : "B,gate",
		reuse ? "35,25,10,20,65" : "35,25,10,65");
	return true;
}

static bool pair_case(enum pair_mode mode)
{
	bool reverse = mode != LOW_FIRST;
	struct instance *inst = &paired[mode];
	int first = reverse ? READER : LOW, second = reverse ? LOW : READER;
	struct rt_mutex_base *spare;
	unsigned long until;
	s64 e1, e2, now;

	scenario = 2 + mode;
	stage = 0;
	atomic_set(&sequence, 0);
	sem = &inst->sem;
	init_rwsem_reader_pi(sem, &inst->bank);
	progress = sem->read_progress;
	CHECK(progress && progress->writer_admission_ready);
	gate = &sem->rwbase.rtmutex;
	admission = &progress->writer_admission;
	spare = &progress->writer_spare;
	quiescent();
	prepare_actor(LOW, 10);
	prepare_actor(READER, 25);
	if (mode == SPARE_OLDER)
		prepare_actor(CANCEL, 20);
	start_actor(HOLDER);
	await_event(&actors[HOLDER].acquired);

	stage = 1;
	wake_up_process(actors[first].task);
	edge(gate, HOLDER, first, HOLDER);
	CHECK(rt_mutex_owner(admission) == actors[first].task);
	e1 = atomic64_read_acquire(&progress->writer_expires);
	CHECK(e1 > 0);
	wake_up_process(actors[second].task);
	until = jiffies + LIMIT;
	for (;;) {
		CHECK(time_before(jiffies, until));
		e2 = atomic64_read_acquire(&progress->spare_expires);
		if (e2 && pair_queued(HOLDER, READER) && rt_mutex_owner(spare) == actors[second].task &&
		    rt_mutex_owner(admission) == actors[first].task) {
			now = ktime_get_ns();
			if (now < e1 && now < e2)
				break;
		}
		now = ktime_get_ns();
		if (now >= e1) {
			if (mode == SPARE_ONLY || mode == SPARE_OLDER)
				pr_info("P63ADMIT spare reuse=%d window=0 stage=initial over_ns=%lld\n",
					mode == SPARE_OLDER, now - e1);
			else
				pr_info("P63ADMIT pair first=%d second=%d window=0 over_ns=%lld spare=%d queued=%d\n",
					reverse ? 25 : 10, reverse ? 10 : 25, now - e1,
					!!e2, pair_queued(HOLDER, READER));
			/* Either slow writer may get the gate first after a miss. */
			complete(&actors[first].release);
			complete(&actors[second].release);
			finish_actor(HOLDER);
			join_actor(first);
			join_actor(second);
			if (mode == SPARE_OLDER) {
				wake_up_process(actors[CANCEL].task);
				finish_actor(CANCEL);
			}
			quiescent();
			return false;
		}
		cpu_relax();
	}
	CHECK(e1 < e2);
	if (mode == SPARE_ONLY || mode == SPARE_OLDER)
		return spare_case(mode == SPARE_OLDER, e2, e1 - now);
	while ((s64)ktime_get_ns() < e2) {
		CHECK(time_before(jiffies, until));
		usleep_range(50, 150);
	}
	stage = 2;
	start_actor(HIGH);
	edge(admission, first, HIGH, HIGH);
	edge(gate, HOLDER, first, HIGH);
	CHECK(rt_mutex_owner(spare) == actors[second].task && !rt_mutex_has_waiters(spare));
	CHECK(READ_ONCE(actors[second].task->prio) == actors[second].base);
	CHECK(atomic64_read(&progress->writer_expires) == e1 &&
	      atomic64_read(&progress->spare_expires) == e2);

	stage = 3;
	finish_actor(HOLDER);
	await_event(&actors[first].acquired);
	edge(spare, second, HIGH, HIGH);
	edge(gate, first, second, HIGH);
	CHECK(!atomic64_read(&progress->writer_expires) && !rt_mutex_base_is_locked(admission));
	CHECK(atomic64_read(&progress->spare_expires) == e2);

	stage = 4;
	finish_actor(first);
	await_event(&actors[second].acquired);
	edge(gate, second, HIGH, HIGH);
	CHECK(!atomic64_read(&progress->spare_expires) && !rt_mutex_base_is_locked(spare));
	finish_actor(second);
	await_event(&actors[HIGH].acquired);
	finish_actor(HIGH);
	CHECK(actors[HOLDER].order == 1 && actors[first].order == 2 &&
	      actors[second].order == 3 && actors[HIGH].order == 4 &&
	      atomic_read(&sequence) == 4);
	quiescent();
	CHECK(down_write_trylock(sem));
	up_write(sem);
	quiescent();
	pr_info("P63ADMIT pair first=%d second=%d window=1 margin_ns=%lld gap_ns=%lld queued=2 pi=1,2,gate order=1,2,3,4 restored=1 reusable=1\n",
		reverse ? 25 : 10, reverse ? 10 : 25, e1 - now, e2 - e1);
	return true;
}
#endif

static int __init admit_init(void)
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
	run_case(0);
	run_case(1);
#ifdef PROJ63_WRITER_PAIR
	{
		bool complete_windows = true;

		for (i = 0; i < NPAIR; i++)
			if (!pair_case(i))
				complete_windows = false;
		CHECK(complete_windows);
	}
#endif
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63ADMIT PASS\n");
	return 0;
}
late_initcall(admit_init);
#endif
