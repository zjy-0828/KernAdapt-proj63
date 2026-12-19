// SPDX-License-Identifier: GPL-2.0-only
/*
 * Disposable Linux 6.18 diagnostic only. AI-assisted extension of the
 * KernAdapt rwlock-opt-recheck/late_reader.c and stage3/cancel.c checks.
 * Never mix a typed lock's API with ordinary rwsem operations on that lock.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/debug_locks.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#ifdef CONFIG_PROJ63_RWLOCK_PI
#include <linux/proj63_thread_rwlock.h>
#endif
#include "rtmutex_common.h"
#include "ka15_arm.h"

#define NROUND 1000
#define LIMIT (5 * HZ)
#define REQUIRE(x) do { if (unlikely(!(x))) \
	panic("KA15 FAIL arm=%s round=%d line=%d task=%s check=%s", \
	      KA15_ARM, iteration, __LINE__, current->comm, #x); \
} while (0)

static int iteration;
static char boot_id[64];
static struct rw_semaphore ordinary;
#ifdef PROJ63_RWSEM_GRANT_NS
static struct proj63_rwsem_reader_bank bank;
#endif

#ifdef CONFIG_PROJ63_RWLOCK_PI
static struct proj63_thread_rwlock subject;
#define SUBJECT (&subject.backend.rwbase)
#define primary_init() proj63_thread_rwlock_init(&subject)
#define read_enter() proj63_thread_read_lock(&subject)
#define read_leave() proj63_thread_read_unlock(&subject)
#define write_enter() proj63_thread_write_lock(&subject)
#define write_leave() proj63_thread_write_unlock(&subject)
#else
static struct rw_semaphore subject;
#define SUBJECT (&subject.rwbase)
#define primary_init() init_rwsem(&subject)
#define read_enter() down_read(&subject)
#define read_leave() up_read(&subject)
#define write_enter() down_write(&subject)
#define write_leave() up_write(&subject)
#endif

enum kind { PRIMARY_READ, PRIMARY_WRITE, NEXT_WRITE, SHARED_READ, CANCEL_WRITE };
struct actor {
	struct task_struct *task;
	struct completion go, ready, done;
	int cpu, operation, result;
	bool release, stop;
};
static struct actor reader, writer, successor;
static bool park, paused, resume_reader;
static int observed, visits, selected, fast, grants, payload, shared;
static int positive, delayed, stale, downgraded, cancelled, guard_cancel, retries;
static atomic_t inside;

static void spin_for(bool *flag)
{
	unsigned long deadline = jiffies + LIMIT;

	while (!smp_load_acquire(flag)) {
		REQUIRE(time_before(jiffies, deadline));
		cpu_relax();
	}
}

void ka15_probe(struct rwbase_rt *rwb, int event, struct task_struct *owner);

/* 1 is before wait_lock. 2/3 and 5 only sample under the original raw lock.
 * 4 records a successful fast empty-gate transition in the tested writer.
 */
void ka15_probe(struct rwbase_rt *rwb, int event, struct task_struct *owner)
{
	if (event == 5 && rwb == &ordinary.rwbase) {
		REQUIRE(owner == reader.task);
		grants++;
		return;
	}
	if (rwb != SUBJECT)
		return;
	if (event == 4 && current == successor.task) {
		REQUIRE(atomic_read(&rwb->readers) == WRITER_BIAS);
		fast++;
		return;
	}
	if (current != reader.task)
		return;
	if (event == 1) {
		if (READ_ONCE(park)) {
			smp_store_release(&paused, true);
			spin_for(&resume_reader);
		}
		return;
	}
	REQUIRE(event == 2 || event == 3);
	lockdep_assert_held(&rwb->rtmutex.wait_lock);
	observed = atomic_read(&rwb->readers);
	visits++;
	selected = owner == writer.task ? 1 : owner == successor.task ? 2 : 0;
	REQUIRE(!owner || selected);
	if (park) {
		REQUIRE(rt_mutex_owner(&rwb->rtmutex) == successor.task);
		REQUIRE(READ_ONCE(successor.task->__state) == TASK_RUNNING);
	}
}

static void await(struct completion *event)
{
	REQUIRE(wait_for_completion_timeout(event, LIMIT));
}

static void write_owned(struct rwbase_rt *rwb)
{
	REQUIRE(rt_mutex_owner(&rwb->rtmutex) == current);
	REQUIRE(atomic_read(&rwb->readers) == WRITER_BIAS);
}

static int worker(void *arg)
{
	struct actor *a = arg;
	int base = current->normal_prio;

	if (a == &writer)
		allow_signal(SIGKILL);
	complete(&a->done);
	for (;;) {
		unsigned int before;

		wait_for_completion(&a->go);
		if (READ_ONCE(a->stop))
			return 0;
		before = preempt_count();
		REQUIRE(raw_smp_processor_id() == a->cpu);
		REQUIRE(current->prio == base && !current->pi_blocked_on);
		switch (a->operation) {
		case PRIMARY_READ:
			read_enter();
			REQUIRE(!atomic_cmpxchg(&inside, 0, 1));
			complete(&a->ready);
			spin_for(&a->release);
			REQUIRE(atomic_cmpxchg(&inside, 1, 0) == 1);
			read_leave();
			break;
		case PRIMARY_WRITE:
		case NEXT_WRITE:
			write_enter();
			write_owned(SUBJECT);
			REQUIRE(!atomic_cmpxchg(&inside, 0, 2));
			if (a->operation == NEXT_WRITE) {
				REQUIRE(payload == iteration * 2);
				complete(&a->ready);
				spin_for(&a->release);
			} else {
				payload++;
			}
			REQUIRE(atomic_cmpxchg(&inside, 2, 0) == 2);
			write_leave();
			break;
		case SHARED_READ:
			down_read(&ordinary);
			REQUIRE(READ_ONCE(shared) == iteration);
			complete(&a->ready);
			spin_for(&a->release);
			up_read(&ordinary);
			break;
		case CANCEL_WRITE:
			REQUIRE(!signal_pending(current));
			a->result = down_write_killable(&ordinary);
			REQUIRE(a->result == -EINTR && fatal_signal_pending(current));
			flush_signals(current);
			break;
		default:
			REQUIRE(false);
		}
		REQUIRE(preempt_count() == before);
		REQUIRE(current->prio == base && !current->pi_blocked_on);
		complete(&a->done);
	}
}

static void spawn(struct actor *a, int cpu)
{
	struct task_struct *task;
	struct sched_param p = { .sched_priority = 40 };

	a->cpu = cpu;
	init_completion(&a->go);
	init_completion(&a->ready);
	init_completion(&a->done);
	task = kthread_create(worker, a, "ka15/%d", cpu);
	REQUIRE(!IS_ERR(task));
	a->task = get_task_struct(task);
	kthread_bind(task, cpu);
	if (a == &writer)
		REQUIRE(!sched_setscheduler_nocheck(task, SCHED_FIFO, &p));
	wake_up_process(task);
	await(&a->done);
}

static void stop_actor(struct actor *a)
{
	WRITE_ONCE(a->stop, true);
	complete(&a->go);
	REQUIRE(!kthread_stop_put(a->task));
}

static void start(struct actor *a, enum kind op)
{
	WRITE_ONCE(a->release, false);
	a->operation = op;
	a->result = 0;
	complete(&a->go);
}

static void finish_held(struct actor *a)
{
	smp_store_release(&a->release, true);
	await(&a->done);
}

/* No stack waiter is dereferenced without its own wait_lock. */
static void wait_count(struct rwbase_rt *rwb)
{
	struct rt_mutex_base *g = &rwb->rtmutex;
	struct task_struct *t = writer.task;
	unsigned long flags, until = jiffies + LIMIT;
	bool match;

	for (;;) {
		raw_spin_lock_irqsave(&g->wait_lock, flags);
		match = rt_mutex_owner(g) == t && atomic_read(&rwb->readers) == 1 &&
			!smp_load_acquire(&t->on_cpu) &&
			(READ_ONCE(t->__state) & TASK_UNINTERRUPTIBLE) &&
			!READ_ONCE(t->pi_blocked_on);
		raw_spin_unlock_irqrestore(&g->wait_lock, flags);
		if (match)
			return;
		REQUIRE(time_before(jiffies, until));
		usleep_range(10, 40);
	}
}

static void wait_edge(struct rt_mutex_base *g, struct task_struct *t)
{
	unsigned long flags, until = jiffies + LIMIT;
	bool match;

	for (;;) {
		raw_spin_lock_irqsave(&g->wait_lock, flags);
		match = rt_mutex_owner(g) == current && rt_mutex_has_waiters(g) &&
			rt_mutex_top_waiter(g)->task == t &&
			READ_ONCE(t->pi_blocked_on) == rt_mutex_top_waiter(g);
#ifdef PROJ63_RWSEM_GRANT_NS
		if (match && t == reader.task) {
			struct list_head *list = &bank.progress.reader_waiters;

			match = list_is_singular(list) &&
				list_first_entry(list, struct proj63_queued_reader, entry)->task == t &&
				list_empty(&bank.progress.reader_grants);
		}
		if (match && t == writer.task)
			match = READ_ONCE(current->prio) == t->normal_prio;
#endif
		raw_spin_unlock_irqrestore(&g->wait_lock, flags);
		if (match)
			return;
		REQUIRE(time_before(jiffies, until));
		usleep_range(10, 40);
	}
}

static void idle(struct rt_mutex_base *g)
{
	REQUIRE(!READ_ONCE(g->owner) && !rt_mutex_has_waiters(g));
}

static void clean(struct rwbase_rt *rwb)
{
	REQUIRE(atomic_read(&rwb->readers) == READER_BIAS);
	idle(&rwb->rtmutex);
#ifdef PROJ63_RWSEM_GRANT_NS
	if (rwb == &ordinary.rwbase) {
		int i;

		REQUIRE(list_empty(&bank.progress.reader_waiters));
		REQUIRE(list_empty(&bank.progress.reader_grants));
		for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
			REQUIRE(!bank.slots[i].task && !bank.slots[i].depth);
			idle(&bank.slots[i].guard);
		}
	}
#endif
}

/* Positive control and a forced generation change. The first writer is
 * explicitly nudged only after the last decrement, before wake selection.
 */
static void last_reader(bool late)
{
	park = late;
	paused = resume_reader = false;
	observed = selected = -1;
	visits = 0;
	start(&reader, PRIMARY_READ);
	await(&reader.ready);
	start(&writer, PRIMARY_WRITE);
	wait_count(SUBJECT);
	smp_store_release(&reader.release, true);
	if (late) {
		spin_for(&paused);
		REQUIRE(!atomic_read(&SUBJECT->readers));
		REQUIRE(wake_up_process(writer.task));
		await(&writer.done);
		clean(SUBJECT);
		start(&successor, NEXT_WRITE);
		await(&successor.ready);
		smp_store_release(&resume_reader, true);
		await(&reader.done);
		REQUIRE(observed == WRITER_BIAS && selected == KA15_LEGACY * 2);
		REQUIRE(fast == (KA15_FAST ? iteration : 0));
		stale += selected == 2;
		finish_held(&successor);
		delayed++;
	} else {
		await(&reader.done);
		await(&writer.done);
		REQUIRE(!observed && selected == 1);
		positive++;
	}
	REQUIRE(visits == 1 && !atomic_read(&inside));
	clean(SUBJECT);
}

static void test_downgrade(void)
{
	down_write(&ordinary);
	write_owned(&ordinary.rwbase);
	WRITE_ONCE(shared, iteration);
	start(&reader, SHARED_READ);
	wait_edge(&ordinary.rwbase.rtmutex, reader.task);
	downgrade_write(&ordinary);
	await(&reader.ready);
	REQUIRE(atomic_read(&ordinary.rwbase.readers) == READER_BIAS + 2);
#ifdef PROJ63_RWSEM_GRANT_NS
	{
		struct task_struct *r0 = bank.slots[0].task, *r1 = bank.slots[1].task;

		REQUIRE(grants == iteration);
		REQUIRE((r0 == current && r1 == reader.task) ||
			(r1 == current && r0 == reader.task));
		REQUIRE(rt_mutex_owner(&bank.slots[0].guard) == r0);
		REQUIRE(rt_mutex_owner(&bank.slots[1].guard) == r1);
	}
#endif
	finish_held(&reader);
	REQUIRE(atomic_read(&ordinary.rwbase.readers) == READER_BIAS + 1);
	up_read(&ordinary);
	clean(&ordinary.rwbase);
	downgraded++;
}

static void test_cancel(bool guard)
{
	int base = current->normal_prio;

	if (guard)
		down_read(&ordinary);
	else
		REQUIRE(down_read_trylock(&ordinary));
	start(&writer, CANCEL_WRITE);
	if (!guard) {
		wait_count(&ordinary.rwbase);
	} else {
#ifdef PROJ63_RWSEM_GRANT_NS
		wait_edge(&bank.slots[0].guard, writer.task);
		REQUIRE(rt_mutex_owner(&ordinary.rwbase.rtmutex) == writer.task);
		REQUIRE(atomic_read(&ordinary.rwbase.readers) == 1);
#else
		REQUIRE(false);
#endif
	}
	REQUIRE(!send_sig(SIGKILL, writer.task, 1));
	await(&writer.done);
	REQUIRE(writer.result == -EINTR && !signal_pending(writer.task));
	REQUIRE(atomic_read(&ordinary.rwbase.readers) == READER_BIAS + 1);
	REQUIRE(current->prio == base);
	idle(&ordinary.rwbase.rtmutex);
	up_read(&ordinary);
	clean(&ordinary.rwbase);
	if (guard)
		guard_cancel++;
	else
		cancelled++;
}

static int __init select_ka15(char *arg)
{
	REQUIRE(arg && strscpy(boot_id, arg, sizeof(boot_id)) > 0);
	return 1;
}
__setup("ka15=", select_ka15);

static int __init run_ka15(void)
{
	cpumask_t saved;

	if (!boot_id[0])
		return 0;
	REQUIRE(num_online_cpus() == 4 && cpu_online(0) && cpu_online(1) &&
		cpu_online(2) && cpu_online(3));
	cpumask_copy(&saved, current->cpus_ptr);
	REQUIRE(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	primary_init();
#ifdef PROJ63_RWSEM_GRANT_NS
	init_rwsem_reader_pi(&ordinary, &bank);
#else
	init_rwsem(&ordinary);
#endif
	spawn(&reader, 1);
	spawn(&writer, 2);
	spawn(&successor, 3);
	pr_info("KA15 BEGIN arm=%s id=%s rt=%d typed=%d reader=%d observe=%d cpus=4 r=%d w=%d next=%d\n",
		KA15_ARM, boot_id, IS_ENABLED(CONFIG_PREEMPT_RT),
		IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI),
		IS_ENABLED(CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE),
		reader.task->pid, writer.task->pid, successor.task->pid);
	for (iteration = 1; iteration <= NROUND; iteration++) {
		last_reader(false);
		last_reader(true);
		test_downgrade();
		test_cancel(false);
#ifdef PROJ63_RWSEM_GRANT_NS
		test_cancel(true);
#endif
		REQUIRE(down_write_trylock(&ordinary));
		write_owned(&ordinary.rwbase);
		up_write(&ordinary);
		clean(&ordinary.rwbase);
		retries++;
		REQUIRE(debug_locks);
		if (!(iteration % 100))
			pr_info("KA15 STEP n=%d positive=%d delayed=%d stale_target=%d fast=%d downgrade=%d grant=%d cancel=%d guard_cancel=%d retry=%d payload=%d\n",
				iteration, positive, delayed, stale, fast, downgraded, grants,
				cancelled, guard_cancel, retries, payload);
	}
	stop_actor(&reader);
	stop_actor(&writer);
	stop_actor(&successor);
	REQUIRE(!set_cpus_allowed_ptr(current, &saved));
	pr_info("KA15 END arm=%s id=%s rounds=%d clean=1 lockdep=%d\n",
		KA15_ARM, boot_id, NROUND, debug_locks);
	return 0;
}
late_initcall(run_ka15);

