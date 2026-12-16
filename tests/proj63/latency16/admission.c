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
	if (a->id == READER) {
		down_read(sem);
		CHECK(!atomic_cmpxchg(&inside, 0, 1));
		complete(&a->acquired);
		await_event(&a->release);
		CHECK(atomic_cmpxchg(&inside, 1, 0) == 1);
		up_read(sem);
	} else {
		if (a->id == CANCEL) {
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

static void start_actor(int id)
{
	struct sched_param param = { .sched_priority = fifo[id] };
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
	wake_up_process(t);
}

static void finish_actor(int id)
{
	struct actor *a = &actors[id];

	if (id != CANCEL)
		complete(&a->release);
	await_event(&a->done);
	CHECK(a->rc == (id == CANCEL ? -EINTR : 0));
	CHECK(!kthread_stop_put(a->task));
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
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63ADMIT PASS\n");
	return 0;
}
late_initcall(admit_init);
#endif

