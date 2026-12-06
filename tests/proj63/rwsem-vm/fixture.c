// SPDX-License-Identifier: GPL-2.0-only
/* Non-RT, two-CPU, disposable guest. Workers set FIFO priority once at birth.
 * Holder identities and occupancy come only from successful public lock calls.
 */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

enum operation { OP_READ, OP_WRITE, OP_INTR_READ, OP_KILL_WRITE, OP_DOWNGRADE, OP_NONOWNER_GET, OP_NONOWNER_PUT };
struct actor {
	const char *role;
	enum operation op;
	struct task_struct *task;
	struct completion start, ready, release, converted, done;
};
static struct rw_semaphore lock;
static atomic_t readers, writers, violations;
static const char *scenario;
static bool enabled;

static int __init select_test(char *value)
{
	enabled = !strcmp(value, "1");
	return 1;
}
__setup("proj63.rwsem=", select_test);

static void event(struct actor *a, const char *name, int value)
{
	struct task_struct *p = a->task;
	pr_info("P63RW case=%s event=%s role=%s tid=%d cpu=%d base=%d eff=%d readers=%d writers=%d value=%d\n",
		scenario, name, a->role, task_pid_nr(p), task_cpu(p),
		READ_ONCE(p->normal_prio), READ_ONCE(p->prio), atomic_read(&readers),
		atomic_read(&writers), value);
}

static void gate(struct completion *c)
{
	if (!wait_for_completion_timeout(c, 5 * HZ))
		panic("P63RW timeout case=%s", scenario);
}

static void enter(bool write)
{
	if (write) {
		if (atomic_inc_return(&writers) != 1 || atomic_read(&readers))
			atomic_inc(&violations);
	} else {
		atomic_inc(&readers);
		if (atomic_read(&writers))
			atomic_inc(&violations);
	}
}

static bool is_writer(enum operation op)
{
	return op == OP_WRITE || op == OP_KILL_WRITE || op == OP_DOWNGRADE;
}

static int worker(void *arg)
{
	struct actor *a = arg;
	int rc = 0;
	bool write = is_writer(a->op);

	if (a->op == OP_INTR_READ)
		allow_signal(SIGUSR1);
	if (a->op == OP_KILL_WRITE)
		allow_signal(SIGKILL);
	event(a, "attempt", 0);
	complete(&a->start);
	switch (a->op) {
	case OP_READ: down_read(&lock); break;
	case OP_WRITE: case OP_DOWNGRADE: down_write(&lock); break;
	case OP_INTR_READ: rc = down_read_interruptible(&lock); break;
	case OP_KILL_WRITE: rc = down_write_killable(&lock); break;
	case OP_NONOWNER_GET: down_read_non_owner(&lock); break;
	case OP_NONOWNER_PUT:
		atomic_dec(&readers);
		up_read_non_owner(&lock);
		event(a, "nonowner_put", 0);
		goto out;
	}
	if (rc) {
		event(a, "interrupted", rc);
		goto out;
	}
	enter(write);
	event(a, "entered", 0);
	complete(&a->ready);
	if (a->op == OP_NONOWNER_GET)
		goto out;
	gate(&a->release);
	if (a->op == OP_DOWNGRADE) {
		/* The caller holds write exclusively while switching its own ledger. */
		atomic_dec(&writers);
		atomic_inc(&readers);
		downgrade_write(&lock);
		write = false;
		event(a, "downgraded", 0);
		complete(&a->converted);
		gate(&a->release);
	}
	event(a, "leaving", 0);
	if (write) {
		atomic_dec(&writers);
		up_write(&lock);
	} else {
		atomic_dec(&readers);
		up_read(&lock);
	}
	event(a, "released", 0);
out:
	complete(&a->done);
	return rc;
}

static void spawn(struct actor *a, const char *role, int fifo, enum operation op)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *p;
	a->role = role;
	a->op = op;
	init_completion(&a->start);
	init_completion(&a->ready);
	init_completion(&a->converted);
	init_completion(&a->release);
	init_completion(&a->done);
	p = kthread_create(worker, a, "p63rw-%s", role);
	if (IS_ERR(p))
		panic("P63RW create %s", role);
	a->task = get_task_struct(p);
	kthread_bind(p, 1);
	if (sched_setscheduler_nocheck(p, SCHED_FIFO, &param))
		panic("P63RW priority %s", role);
	wake_up_process(p);
	gate(&a->start);
}

static void join(struct actor *a, int expected)
{
	gate(&a->done);
	if (kthread_stop_put(a->task) != expected)
		atomic_inc(&violations);
}

static void release(struct actor *a)
{
	complete(&a->release);
	join(a, 0);
}

static void blocked(struct actor *a, unsigned int state)
{
	unsigned long limit = jiffies + 5 * HZ;
	while (!wait_task_inactive(a->task, state)) {
		if (time_after_eq(jiffies, limit))
			panic("P63RW no blocked %s", a->role);
		usleep_range(50, 100);
	}
#ifdef CONFIG_DETECT_HUNG_TASK_BLOCKER
	/* Upstream records a hung-task blocker only for uninterruptible sleeps. */
	if (READ_ONCE(a->task->blocker) !=
	    (state == TASK_UNINTERRUPTIBLE ? (unsigned long)&lock |
	     (is_writer(a->op) ? BLOCKER_TYPE_RWSEM_WRITER : BLOCKER_TYPE_RWSEM_READER) : 0))
		atomic_inc(&violations);
#endif
	if (!rwsem_is_contended(&lock))
		atomic_inc(&violations);
	event(a, "blocked", state);
}

static void sample_writer(struct actor *owner, const char *name)
{
	int expected = 1;
#ifdef CONFIG_DETECT_HUNG_TASK_BLOCKER
	expected = rwsem_owner(&lock) == owner->task && !is_rwsem_reader_owned(&lock);
	if (!expected)
		atomic_inc(&violations);
#endif
	event(owner, name, expected);
}

static void try_conflicts(struct actor *owner)
{
	int mask = 0;
	if (rwsem_is_contended(&lock))
		atomic_inc(&violations);
	if (down_read_trylock(&lock)) {
		mask |= 1;
		up_read(&lock);
	}
	if (down_write_trylock(&lock)) {
		mask |= 2;
		up_write(&lock);
	}
	event(owner, "try_mask", mask);
	if (mask)
		atomic_inc(&violations);
}

static void start_case(const char *name)
{
	scenario = name;
	atomic_set(&violations, 0);
	if (atomic_read(&writers) || atomic_read(&readers) || rwsem_is_locked(&lock))
		panic("P63RW stale occupancy");
}

static void end_case(void)
{
	if (atomic_read(&writers) || atomic_read(&readers) || rwsem_is_locked(&lock))
		atomic_inc(&violations);
	pr_info("P63RW_END case=%s violations=%d\n", scenario, atomic_read(&violations));
}

static void writer_case(enum operation op)
{
	struct actor l, h;
	start_case(op == OP_READ ? "writer_reader" : "writer_writer");
	spawn(&l, "L", 20, OP_WRITE);
	gate(&l.ready);
	try_conflicts(&l);
	spawn(&h, "H", 80, op);
	blocked(&h, TASK_UNINTERRUPTIBLE);
	sample_writer(&l, "with_high");
	release(&l);
	gate(&h.ready);
	release(&h);
	end_case();
}

static void cancel_case(void)
{
	struct actor l, m, h;
	start_case("cancel");
	spawn(&l, "L", 20, OP_WRITE);
	gate(&l.ready);
	spawn(&m, "M", 60, OP_KILL_WRITE);
	blocked(&m, TASK_KILLABLE);
	sample_writer(&l, "with_mid");
	spawn(&h, "H", 80, OP_INTR_READ);
	blocked(&h, TASK_INTERRUPTIBLE);
	sample_writer(&l, "with_high");
	if (send_sig(SIGUSR1, h.task, 1))
		panic("P63RW send high");
	join(&h, -EINTR);
	sample_writer(&l, "after_high_cancel");
	if (send_sig(SIGKILL, m.task, 1))
		panic("P63RW send mid");
	join(&m, -EINTR);
	sample_writer(&l, "after_mid_cancel");
	release(&l);
	end_case();
}

static void reader_case(void)
{
	struct actor r1, r2, w;
	start_case("readers");
	spawn(&r1, "R1", 20, OP_READ);
	gate(&r1.ready);
	spawn(&r2, "R2", 40, OP_READ);
	gate(&r2.ready);
	spawn(&w, "W", 80, OP_WRITE);
	blocked(&w, TASK_UNINTERRUPTIBLE);
	event(&r1, "with_writer", 0);
	event(&r2, "with_writer", 0);
#ifdef CONFIG_DETECT_HUNG_TASK_BLOCKER
	if (!is_rwsem_reader_owned(&lock) ||
	    (IS_ENABLED(CONFIG_PROJ63_RWSEM_PI) && rwsem_owner(&lock)))
		atomic_inc(&violations);
#endif
	release(&r2);
	event(&r1, "last_reader", 0);
	release(&r1);
	gate(&w.ready);
	release(&w);
	end_case();
}

static void downgrade_case(void)
{
	struct actor l, h, w;
	start_case("downgrade");
	spawn(&l, "L", 20, OP_DOWNGRADE);
	gate(&l.ready);
	spawn(&h, "H", 80, OP_READ);
	blocked(&h, TASK_UNINTERRUPTIBLE);
	sample_writer(&l, "with_high");
	complete(&l.release);
	gate(&l.converted);
	gate(&h.ready);
	spawn(&w, "W", 60, OP_WRITE);
	blocked(&w, TASK_UNINTERRUPTIBLE);
	event(&l, "shared", 0);
	event(&h, "shared", 0);
	release(&h);
	release(&l);
	gate(&w.ready);
	release(&w);
	end_case();
}

static void nonowner_case(void)
{
	struct actor r, w, other;
	start_case("nonowner");
	spawn(&r, "R1", 20, OP_NONOWNER_GET);
	join(&r, 0);
	spawn(&w, "W", 80, OP_WRITE);
	blocked(&w, TASK_UNINTERRUPTIBLE);
	spawn(&other, "R2", 40, OP_NONOWNER_PUT);
	join(&other, 0);
	gate(&w.ready);
	release(&w);
	end_case();
}

static int __init rwsem_fixture(void)
{
	if (!enabled)
		return 0;
	if (num_online_cpus() != 2 || set_cpus_allowed_ptr(current, cpumask_of(0)))
		panic("P63RW requires two CPUs");
	init_rwsem(&lock);
	pr_info("P63RW_BEGIN pi=%d\n", IS_ENABLED(CONFIG_PROJ63_RWSEM_PI));
	writer_case(OP_READ);
	writer_case(OP_WRITE);
	cancel_case();
	reader_case();
	downgrade_case();
	nonowner_case();
	return 0;
}
late_initcall(rwsem_fixture);
