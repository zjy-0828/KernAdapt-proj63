// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt diagnostic, AI-assisted. Built into disposable Linux 6.18 guests.
 * Exercise the selected rwsem shared by the guard handoff candidates.
 * The ordinary sleeping rwsem API permits a completion inside down_read().
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if defined(CONFIG_PROJ63_MUTEX_PI) && defined(CONFIG_PROJ63_RWSEM_PI) && \
	defined(CONFIG_PROJ63_RWSEM_READER_PI) && defined(CONFIG_PROJ63_RWLOCK_PI) && \
	defined(CONFIG_PROJ63_RWLOCK_READER_PI)
#include "rtmutex_common.h"

enum role { R0, R1, ANON, KILLABLE, NEXT, NR_ACTORS };
enum test { CANCEL_FIRST, CANCEL_SECOND, ANON_FIRST, ANON_LAST, RACE, CANCEL_COUNT };
static const int fifo[] = { 10, 15, 20, 80, 60 };

struct actor {
	struct task_struct *task;
	struct completion ready, release, done, retire;
	int id, base, final, rc, order;
};

static struct actor actors[NR_ACTORS];
static struct rw_semaphore subject;
static struct proj63_rwsem_reader_bank bank;
static atomic_t inside = ATOMIC_INIT(0);
static atomic_t writes = ATOMIC_INIT(0);
static bool enabled;
static int scenario, iteration;

#define LIMIT (5 * HZ)
#define VERIFY(x) do { if (!(x)) panic("P63GUARD FAIL case=%d iter=%d line=%d", \
				      scenario, iteration, __LINE__); } while (0)

static int __init select_guard(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.guard=", select_guard);

static void await_event(struct completion *c)
{
	VERIFY(wait_for_completion_timeout(c, LIMIT));
}

static int actor_main(void *arg)
{
	struct actor *a = arg;

	a->base = current->normal_prio;
	VERIFY(current->prio == a->base && raw_smp_processor_id() == a->id + 1);
	if (a->id <= ANON) {
		down_read(&subject);
		VERIFY(atomic_inc_return(&inside) == a->id + 1);
		complete(&a->ready);
		await_event(&a->release);
		VERIFY(atomic_dec_return(&inside) >= 0);
		up_read(&subject);
	} else {
		if (a->id == KILLABLE) {
			allow_signal(SIGKILL);
			a->rc = down_write_killable(&subject);
		} else {
			down_write(&subject);
		}
		if (!a->rc) {
			VERIFY(atomic_cmpxchg(&inside, 0, 100) == 0);
			VERIFY(atomic_read(&subject.rwbase.readers) == WRITER_BIAS);
			VERIFY(rt_mutex_owner(&subject.rwbase.rtmutex) == current);
			a->order = atomic_inc_return(&writes);
			VERIFY(atomic_cmpxchg(&inside, 100, 0) == 100);
			up_write(&subject);
		}
	}
	a->final = READ_ONCE(current->prio);
	VERIFY(a->final == a->base && !READ_ONCE(current->pi_blocked_on));
	complete(&a->done);
	/* Keep even a racing winner alive until the signal has been sent. */
	await_event(&a->retire);
	return 0;
}

static void start_actor(int id)
{
	struct sched_param param = { .sched_priority = fifo[id] };
	struct actor *a = &actors[id];
	struct task_struct *t;

	*a = (struct actor){ .id = id };
	init_completion(&a->ready);
	init_completion(&a->release);
	init_completion(&a->done);
	init_completion(&a->retire);
	t = kthread_create(actor_main, a, "p63guard/%d", id);
	VERIFY(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, id + 1);
	VERIFY(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	if (id <= ANON)
		await_event(&a->ready);
}

/* Do not retain or dereference a stack waiter outside its tree lock. */
static void queued(struct rt_mutex_base *lock, int owner, int waiter, int count)
{
	unsigned long until = jiffies + LIMIT;
	struct task_struct *o = actors[owner].task;
	struct task_struct *w = actors[waiter].task;
	struct task_struct *gate = lock == &subject.rwbase.rtmutex ? o : w;
	unsigned long flags;
	bool match;

	for (;;) {
		VERIFY(time_before(jiffies, until));
		if (raw_spin_trylock_irqsave(&lock->wait_lock, flags)) {
			match = rt_mutex_owner(lock) == o &&
				rt_mutex_has_waiters(lock) &&
				rt_mutex_top_waiter(lock)->task == w &&
				rt_mutex_owner(&subject.rwbase.rtmutex) == gate &&
				atomic_read(&subject.rwbase.readers) == count;
			if (lock != &subject.rwbase.rtmutex)
				match = match && READ_ONCE(o->prio) == w->normal_prio &&
					READ_ONCE(o->prio) < o->normal_prio;
			raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
			if (match)
				return;
		}
		usleep_range(50, 150);
	}
}

static void release_reader(int id)
{
	complete(&actors[id].release);
	await_event(&actors[id].done);
}

#if defined(PROJ63_COUNT_WAKE_AVAILABLE) && defined(CONFIG_SMP)
/* A published flag alone is not evidence of an actual sleep. The only
 * remaining reference is ANON, held until the coordinator releases it.
 */
static void await_count_sleep(int id)
{
	struct rt_mutex_base *gate = &subject.rwbase.rtmutex;
	struct task_struct *w = actors[id].task;
	unsigned long flags, until = jiffies + LIMIT;
	bool match;

	for (;;) {
		VERIFY(time_before(jiffies, until));
		if (raw_spin_trylock_irqsave(&gate->wait_lock, flags)) {
			match = rt_mutex_owner(gate) == w &&
				atomic_read(&subject.rwbase.readers) == 1 &&
				bank.progress.sleeping_for_count &&
				!smp_load_acquire(&w->on_cpu) &&
				(READ_ONCE(w->__state) & TASK_UNINTERRUPTIBLE) &&
				!READ_ONCE(w->pi_blocked_on);
			raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
			if (match)
				return;
		}
		usleep_range(50, 150);
	}
}

static void verify_count_clear(void)
{
	struct rt_mutex_base *gate = &subject.rwbase.rtmutex;
	unsigned long flags;
	bool sleeping;

	raw_spin_lock_irqsave(&gate->wait_lock, flags);
	sleeping = bank.progress.sleeping_for_count;
	raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
	VERIFY(!sleeping);
}
#endif

static void check_guard(int id, int writer, int count)
{
	queued(&bank.slots[id].guard, id, writer, count);
#if defined(PROJ63_COUNT_WAKE_AVAILABLE) && defined(CONFIG_SMP)
	verify_count_clear();
#endif
	VERIFY(READ_ONCE(actors[ANON].task->prio) == actors[ANON].base);
	VERIFY(!atomic_read(&writes));
}

static void cancel_writer(void)
{
	VERIFY(!send_sig(SIGKILL, actors[KILLABLE].task, 1));
	await_event(&actors[KILLABLE].done);
	VERIFY(actors[KILLABLE].rc == -EINTR && !actors[KILLABLE].order);
}

static int run_case(int which)
{
	bool anon_last = which == ANON_LAST || which == CANCEL_COUNT;
	int i, rc;

	scenario = which;
	atomic_set(&writes, 0);
	for (i = R0; i <= ANON; i++)
		start_actor(i);
	for (i = 0; i < 2; i++) {
		VERIFY(READ_ONCE(bank.slots[i].task) == actors[i].task);
		VERIFY(rt_mutex_owner(&bank.slots[i].guard) == actors[i].task);
	}
	VERIFY(atomic_read(&subject.rwbase.readers) == READER_BIAS + 3);
	start_actor(KILLABLE);
	check_guard(R0, KILLABLE, 3);
	VERIFY(READ_ONCE(actors[R1].task->prio) == actors[R1].base);
	start_actor(NEXT);
	queued(&subject.rwbase.rtmutex, KILLABLE, NEXT, 3);

	if (which == CANCEL_FIRST) {
		cancel_writer();
		check_guard(R0, NEXT, 3);
	}
	if (!anon_last)
		release_reader(ANON);
	release_reader(R0);
	check_guard(R1, which == CANCEL_FIRST ? NEXT : KILLABLE,
		    anon_last ? 2 : 1);
	if (which == CANCEL_SECOND) {
		cancel_writer();
		check_guard(R1, NEXT, 1);
	}

	if (which == RACE) {
		/* No forced winner: signal and last release can both win. */
		complete(&actors[R1].release);
		VERIFY(!send_sig(SIGKILL, actors[KILLABLE].task, 1));
		await_event(&actors[R1].done);
	} else {
		release_reader(R1);
	}
	if (anon_last) {
		VERIFY(atomic_read(&subject.rwbase.readers) == 1);
		VERIFY(atomic_read(&inside) == 1 && !atomic_read(&writes));
		VERIFY(READ_ONCE(actors[ANON].task->prio) == actors[ANON].base);
#if defined(PROJ63_COUNT_WAKE_AVAILABLE) && defined(CONFIG_SMP)
		await_count_sleep(KILLABLE);
		if (which == CANCEL_COUNT) {
			cancel_writer();
			/* The next owner must re-publish and really park before
			 * the last anonymous release supplies its only wakeup.
			 */
			await_count_sleep(NEXT);
			VERIFY(!atomic_read(&writes) && atomic_read(&inside) == 1);
		}
#endif
		release_reader(ANON);
	}
	if (which != CANCEL_FIRST && which != CANCEL_SECOND && which != CANCEL_COUNT)
		await_event(&actors[KILLABLE].done);
	await_event(&actors[NEXT].done);
	rc = actors[KILLABLE].rc;
	VERIFY(!rc || rc == -EINTR);
	if (which == ANON_FIRST || which == ANON_LAST)
		VERIFY(!rc);
	VERIFY(actors[KILLABLE].order == (rc ? 0 : 1));
	VERIFY(actors[NEXT].order == (rc ? 1 : 2));
	VERIFY(atomic_read(&writes) == actors[NEXT].order && !atomic_read(&inside));
	VERIFY(atomic_read(&subject.rwbase.readers) == READER_BIAS);
	VERIFY(!rt_mutex_base_is_locked(&subject.rwbase.rtmutex));
#if defined(PROJ63_COUNT_WAKE_AVAILABLE) && defined(CONFIG_SMP)
	verify_count_clear();
#endif
	for (i = 0; i < 2; i++) {
		VERIFY(!bank.slots[i].task && !bank.slots[i].depth);
		VERIFY(!rt_mutex_base_is_locked(&bank.slots[i].guard));
	}
	for (i = 0; i < NR_ACTORS; i++) {
		complete(&actors[i].retire);
		VERIFY(!kthread_stop_put(actors[i].task));
	}
	return rc;
}

static int __init guard_test(void)
{
	cpumask_t saved;
	int i, cancelled = 0;

	if (!enabled)
		return 0;
	VERIFY(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		VERIFY(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	VERIFY(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&subject, &bank);
	for (i = CANCEL_FIRST; i <= ANON_LAST; i++) {
		int rc = run_case(i);

		pr_info("P63GUARD case=%d rc=%d next=%d restored=1 exclusive=1\n",
			i, rc, actors[NEXT].order);
	}
#if defined(PROJ63_COUNT_WAKE_AVAILABLE) && defined(CONFIG_SMP)
	VERIFY(run_case(CANCEL_COUNT) == -EINTR);
	pr_info("P63GUARD count anon_last=1 cancel_sleep=1 next_sleep=1 next=%d clear=1\n",
		actors[NEXT].order);
#endif
	for (iteration = 0; iteration < 32; iteration++)
		cancelled += run_case(RACE) == -EINTR;
	VERIFY(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63GUARD race cancel=%d acquire=%d\n", cancelled, 32 - cancelled);
	pr_info("P63GUARD PASS\n");
	return 0;
}
late_initcall(guard_test);
#endif
