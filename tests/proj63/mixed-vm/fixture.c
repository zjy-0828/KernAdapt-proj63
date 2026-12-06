// SPDX-License-Identifier: GPL-2.0-only
/* Measure inheritance along two real, ordinary locks in an isolated guest. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

static DEFINE_MUTEX(outer_mutex);
static DECLARE_RWSEM(inner_rwsem);
static DECLARE_RWSEM(outer_rwsem);
static DEFINE_MUTEX(inner_mutex);

struct resource {
	struct mutex *mutex;
	struct rw_semaphore *sem;
};

struct actor {
	const char *role;
	struct task_struct *task;
	struct completion step, ack;
};

struct chain {
	const char *name;
	struct resource d1, d2;
	struct actor l2, l1, h;
	bool cancel;
	atomic_t sequence;
};

static struct chain run;
static bool enabled;

static int __init mixed_select(char *value)
{
	enabled = !strcmp(value, "1");
	return 1;
}
__setup("proj63.mixed=", mixed_select);

static void gate(struct completion *c)
{
	if (!wait_for_completion_timeout(c, 10 * HZ))
		panic("P63M timeout case=%s task=%s", run.name, current->comm);
}

static void event(struct actor *a, const char *name, int rc)
{
	pr_info("P63M_ACT case=%s role=%s event=%s tid=%d cpu=%d base=%d eff=%d seq=%d rc=%d\n",
		run.name, a->role, name, task_pid_nr(current), task_cpu(current),
		READ_ONCE(current->normal_prio), READ_ONCE(current->prio),
		atomic_inc_return(&run.sequence), rc);
}

static void *address(struct resource *r)
{
	return r->mutex ? (void *)r->mutex : (void *)r->sem;
}

static bool reader_held(struct resource *r)
{
	return r->sem && rwsem_is_locked(r->sem) && is_rwsem_reader_owned(r->sem);
}

/* For readers the native sem may cache a pointer to a single reader.
 * Report only real current exclusive owners in o1 and o2, in all four arms.
 */
static int writer_pid(struct resource *r)
{
	struct task_struct *owner;

	if (r->mutex)
		owner = (struct task_struct *)mutex_get_owner(r->mutex);
	else if (!rwsem_is_locked(r->sem) || reader_held(r))
		return 0;
	else
		owner = rwsem_owner(r->sem);
	return owner ? task_pid_nr(owner) : 0;
}

static void snapshot(const char *phase)
{
	struct task_struct *l2 = run.l2.task, *l1 = run.l1.task, *h = run.h.task;

	pr_info("P63M case=%s phase=%s cpu=%d b2=%d e2=%d b1=%d e1=%d bh=%d eh=%d bl1=%lx blh=%lx o2=%d o1=%d hread=%d\n",
		run.name, phase, task_cpu(current), READ_ONCE(l2->normal_prio),
		READ_ONCE(l2->prio), READ_ONCE(l1->normal_prio), READ_ONCE(l1->prio),
		READ_ONCE(h->normal_prio), READ_ONCE(h->prio), READ_ONCE(l1->blocker),
		READ_ONCE(h->blocker), writer_pid(&run.d2), writer_pid(&run.d1),
		reader_held(&run.d1));
}

static void take_write(struct resource *r)
{
	if (r->mutex)
		mutex_lock(r->mutex);
	else
		down_write(r->sem);
}

static void drop_write(struct resource *r)
{
	if (r->mutex)
		mutex_unlock(r->mutex);
	else
		up_write(r->sem);
}

static void entered(struct actor *a, const char *name)
{
	event(a, name, 0);
	complete(&a->ack);
}

static void owner2(struct actor *a)
{
	take_write(&run.d2);
	entered(a, "enter_d2");
	gate(&a->step);
	event(a, "leave_d2", 0);
	drop_write(&run.d2);
	entered(a, "drop_d2");
}

static void owner1(struct actor *a)
{
	take_write(&run.d1);
	entered(a, "enter_d1");
	gate(&a->step);
	entered(a, "wait_d2");
	take_write(&run.d2);
	entered(a, "enter_d2");
	gate(&a->step);
	event(a, "leave_d2", 0);
	drop_write(&run.d2);
	entered(a, "drop_d2");
	gate(&a->step);
	event(a, "leave_d1", 0);
	drop_write(&run.d1);
	entered(a, "drop_d1");
}

static void high(struct actor *a)
{
	int rc = 0;

	if (run.cancel)
		allow_signal(SIGUSR1);
	entered(a, "wait_d1");
	if (run.cancel)
		rc = mutex_lock_interruptible(run.d1.mutex);
	else if (run.d1.mutex)
		mutex_lock(run.d1.mutex);
	else
		down_read(run.d1.sem);
	if (run.cancel) {
		if (rc != -EINTR)
			panic("P63M expected cancellation, got %d", rc);
		flush_signals(current);
		event(a, "cancel_eintr", rc);
		complete(&a->ack);
		return;
	}
	entered(a, "enter_d1");
	gate(&a->step);
	event(a, "leave_d1", 0);
	if (run.d1.mutex)
		mutex_unlock(run.d1.mutex);
	else
		up_read(run.d1.sem);
	entered(a, "drop_d1");
}

static int worker(void *arg)
{
	struct actor *a = arg;

	/* Every actor first parks here, with its configured FIFO base. */
	complete(&a->ack);
	gate(&a->step);
	if (a == &run.l2)
		owner2(a);
	else if (a == &run.l1)
		owner1(a);
	else
		high(a);
	/* All three task_structs are still live for the final external sample. */
	gate(&a->step);
	entered(a, "done");
	return 0;
}

static void create(struct actor *a, const char *role, int fifo)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *p;

	a->role = role;
	init_completion(&a->step);
	init_completion(&a->ack);
	p = kthread_create(worker, a, "p63mix-%s", role);
	if (IS_ERR(p))
		panic("P63M create %s", role);
	a->task = get_task_struct(p);
	kthread_bind(p, 1);
	if (sched_setscheduler_nocheck(p, SCHED_FIFO, &param))
		panic("P63M set FIFO %s", role);
}

static void advance(struct actor *a)
{
	complete(&a->step);
	gate(&a->ack);
}

static void finish(struct actor *a)
{
	advance(a);
	if (kthread_stop_put(a->task))
		panic("P63M join %s", a->role);
}

static void blocked(struct actor *a, struct resource *r, unsigned long type,
		    unsigned int state)
{
	unsigned long limit = jiffies + 5 * HZ;
	unsigned long expected = (unsigned long)address(r) | type;

	while (!wait_task_inactive(a->task, state) ||
	       READ_ONCE(a->task->blocker) != expected) {
		if (time_after_eq(jiffies, limit))
			panic("P63M missing blocked edge case=%s role=%s actual=%lx expected=%lx",
			      run.name, a->role, READ_ONCE(a->task->blocker), expected);
		usleep_range(100, 200);
	}
}

static void run_case(const char *name, bool reverse, bool cancel)
{
	run.name = name;
	run.cancel = cancel;
	run.d1 = reverse ? (struct resource){ .sem = &outer_rwsem } :
			   (struct resource){ .mutex = &outer_mutex };
	run.d2 = reverse ? (struct resource){ .mutex = &inner_mutex } :
			   (struct resource){ .sem = &inner_rwsem };
	atomic_set(&run.sequence, 0);
	create(&run.l2, "L2", 10);
	create(&run.l1, "L1", 40);
	create(&run.h, "H", 80);
	wake_up_process(run.l2.task);
	wake_up_process(run.l1.task);
	wake_up_process(run.h.task);
	gate(&run.l2.ack);
	gate(&run.l1.ack);
	gate(&run.h.ack);

	pr_info("P63M_BEGIN case=%s m=%d r=%d d1=%lx d2=%lx t2=%d t1=%d th=%d cpu=%d\n",
		name, IS_ENABLED(CONFIG_PROJ63_MUTEX_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
		(unsigned long)address(&run.d1), (unsigned long)address(&run.d2),
		task_pid_nr(run.l2.task), task_pid_nr(run.l1.task),
		task_pid_nr(run.h.task), task_cpu(current));
	advance(&run.l2);
	advance(&run.l1);
	snapshot("base");
	advance(&run.l1);
	blocked(&run.l1, &run.d2, reverse ? BLOCKER_TYPE_MUTEX : BLOCKER_TYPE_RWSEM_WRITER,
		TASK_UNINTERRUPTIBLE);
	snapshot("middle");
	advance(&run.h);
	blocked(&run.h, &run.d1, reverse ? BLOCKER_TYPE_RWSEM_READER : BLOCKER_TYPE_MUTEX,
		cancel ? TASK_INTERRUPTIBLE : TASK_UNINTERRUPTIBLE);
	snapshot("chain");

	if (cancel) {
		if (send_sig(SIGUSR1, run.h.task, 1))
			panic("P63M signal H");
		gate(&run.h.ack);
		snapshot("cancelled");
	}
	advance(&run.l2);
	gate(&run.l1.ack);
	snapshot("transfer");
	advance(&run.l1);
	snapshot("outer_only");
	advance(&run.l1);
	if (!cancel)
		gate(&run.h.ack);
	snapshot("released");
	if (!cancel)
		advance(&run.h);
	snapshot("idle");
	finish(&run.h);
	finish(&run.l1);
	finish(&run.l2);
	if (mutex_is_locked(reverse ? &inner_mutex : &outer_mutex) ||
	    rwsem_is_locked(reverse ? &outer_rwsem : &inner_rwsem) || !debug_locks)
		panic("P63M stale lock or disabled lockdep");
	pr_info("P63M_END case=%s violations=0\n", name);
}

static int __init mixed_fixture(void)
{
	if (!enabled)
		return 0;
	if (num_online_cpus() != 2 || set_cpus_allowed_ptr(current, cpumask_of(0)))
		panic("P63M requires two CPUs");
	run_case("mutex_rwsem", false, false);
	run_case("rwsem_mutex", true, false);
	run_case("cancel", false, true);
	return 0;
}
late_initcall(mixed_fixture);
