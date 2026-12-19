// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt guest regression, AI-assisted. Public lock operations only.
 * Two distinct pairs avoid introducing a test-only ABBA lockdep order.
 * Compare tests/proj63/mixed-vm/fixture.c and latency16/guard.c.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

static DEFINE_MUTEX(outer_m);
static DEFINE_MUTEX(inner_m);
static DECLARE_RWSEM(outer_s);
static DECLARE_RWSEM(inner_s);
static struct proj63_thread_rwlock_reader typed;
enum { LOW, MID, HIGH, COUNT };
enum { MS, SM, TYPED };
static struct role {
	struct completion start, held, go, done;
	struct task_struct *task;
} roles[COUNT];
static int seconds = -1, path;
static unsigned int epoch;
static bool leave_read, exiting;
static const int bases[] = { 89, 59, 19 };
#define VERIFY(x) do { if (!(x)) panic("KA_JOINT FAIL round=%u path=%d line=%d", \
					epoch, path, __LINE__); } while (0)

static int __init pick_joint(char *value)
{
	return !kstrtoint(value, 10, &seconds);
}
__setup("ka_joint=", pick_joint);

static void await(struct completion *event)
{
	VERIFY(wait_for_completion_timeout(event, 5 * HZ));
}

static void inner(bool get)
{
	if (path == MS) {
		if (get)
			down_write(&inner_s);
		else
			up_write(&inner_s);
	} else {
		if (get)
			mutex_lock(&inner_m);
		else
			mutex_unlock(&inner_m);
	}
}

static int run_actor(void *arg)
{
	struct role *a = arg;
	int i = a - roles;

	if (i == HIGH)
		allow_signal(SIGKILL);
	for (;;) {
		wait_for_completion(&a->start);
		if (READ_ONCE(exiting))
			return 0;
		VERIFY(current->normal_prio == bases[i] && current->prio == bases[i]);
		if (path == TYPED) {
			if (i == LOW) {
				unsigned long limit = jiffies + 5 * HZ;

				proj63_thread_reader_read_lock(&typed);
				complete(&a->held);
				while (!smp_load_acquire(&leave_read)) {
					VERIFY(time_before(jiffies, limit));
					cpu_relax();
				}
				proj63_thread_reader_read_unlock(&typed);
			} else {
				proj63_thread_reader_write_lock(&typed);
				VERIFY(READ_ONCE(leave_read));
				proj63_thread_reader_write_unlock(&typed);
			}
		} else if (i == LOW) {
			inner(true);
			complete(&a->held);
			await(&a->go);
			inner(false);
		} else if (i == MID) {
			if (path == MS)
				mutex_lock(&outer_m);
			else
				down_write(&outer_s);
			complete(&a->held);
			inner(true);
			inner(false);
			if (path == MS)
				mutex_unlock(&outer_m);
			else
				up_write(&outer_s);
		} else {
			int rc = path == MS ? mutex_lock_killable(&outer_m) :
					      down_write_killable(&outer_s);

			VERIFY(rc == -EINTR);
			flush_signals(current);
		}
		VERIFY(current->prio == bases[i] && !READ_ONCE(current->pi_blocked_on));
		complete(&a->done);
	}
}

static void edge(struct rt_mutex_base *lock, int owner, int waiter, int prio)
{
	unsigned long flags, limit = jiffies + 5 * HZ;
	struct task_struct *o = roles[owner].task, *w = roles[waiter].task;
	bool match;

	do {
		raw_spin_lock_irqsave(&lock->wait_lock, flags);
		match = rt_mutex_owner(lock) == o && rt_mutex_has_waiters(lock) &&
			rt_mutex_top_waiter(lock)->task == w &&
			READ_ONCE(w->pi_blocked_on) == rt_mutex_top_waiter(lock) &&
			READ_ONCE(o->prio) == prio;
		raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
		if (match)
			return;
		usleep_range(15, 35);
	} while (time_before(jiffies, limit));
	VERIFY(false);
}

static void cross(int direction, bool verbose)
{
	struct rt_mutex_base *a = direction == MS ? &outer_m.rtmutex : &outer_s.rwbase.rtmutex;
	struct rt_mutex_base *b = direction == MS ? &inner_s.rwbase.rtmutex : &inner_m.rtmutex;
	int first, second, last;
	struct task_struct *l = roles[LOW].task, *m = roles[MID].task, *h = roles[HIGH].task;

	path = direction;
	complete(&roles[LOW].start);
	await(&roles[LOW].held);
	complete(&roles[MID].start);
	await(&roles[MID].held);
	edge(b, LOW, MID, 59);
	complete(&roles[HIGH].start);
	edge(a, MID, HIGH, 19);
	edge(b, LOW, MID, 19);
	first = READ_ONCE(l->prio);
	VERIFY(first == 19 && READ_ONCE(m->prio) == 19);
	VERIFY(!send_sig(SIGKILL, h, 1));
	await(&roles[HIGH].done);
	edge(b, LOW, MID, 59);
	second = READ_ONCE(l->prio);
	VERIFY(second == 59 && READ_ONCE(m->prio) == 59);
	VERIFY(rt_mutex_owner(a) == m && !rt_mutex_has_waiters(a));
	complete(&roles[LOW].go);
	await(&roles[LOW].done);
	await(&roles[MID].done);
	last = READ_ONCE(l->prio);
	VERIFY(last == 89 && !READ_ONCE(a->owner) && !READ_ONCE(b->owner));
	VERIFY(!rt_mutex_has_waiters(a) && !rt_mutex_has_waiters(b));
	VERIFY(!rwsem_is_locked(direction == MS ? &inner_s : &outer_s));
	if (verbose)
		pr_info("KA_JOINT path=%s round=%u a=%px b=%px low=%d mid=%d high=%d rc=-4 l2=%d,%d,%d clean=1\n",
			path == MS ? "MS" : "SM", epoch, a, b, l->pid, m->pid, h->pid,
			first, second, last);
}

static void cycle(bool verbose)
{
	struct proj63_rwsem_reader *r = typed.bank.slots;

	epoch++;
	cross(MS, verbose);
	cross(SM, verbose);
	path = TYPED;
	WRITE_ONCE(leave_read, false);
	complete(&roles[LOW].start);
	await(&roles[LOW].held);
	complete(&roles[HIGH].start);
	edge(&r->guard, LOW, HIGH, 19);
	VERIFY(READ_ONCE(r->task) == roles[LOW].task);
	VERIFY(rt_mutex_owner(&typed.backend.rwbase.rtmutex) == roles[HIGH].task);
	smp_store_release(&leave_read, true);
	await(&roles[LOW].done);
	await(&roles[HIGH].done);
	VERIFY(!r->task && !r->depth && !READ_ONCE(r->guard.owner));
	VERIFY(!rwsem_is_locked(&typed.backend) && debug_locks);
	if (verbose)
		pr_info("KA_JOINT path=typed round=%u owner=%d donor=%d restored=%d clean=1\n",
			epoch, roles[LOW].task->pid, roles[HIGH].task->pid, roles[LOW].task->prio);
}

static int __init run_joint(void)
{
	u64 start, next, elapsed = 0;
	int i;

	if (seconds < 0)
		return 0;
	VERIFY(seconds <= 3600 && num_online_cpus() >= 4);
	VERIFY(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	proj63_thread_rwlock_reader_init(&typed);
	for (i = 0; i < COUNT; i++) {
		struct role *a = &roles[i];
		struct sched_param p = { .sched_priority = 99 - bases[i] };

		init_completion(&a->start);
		init_completion(&a->held);
		init_completion(&a->go);
		init_completion(&a->done);
		a->task = kthread_create(run_actor, a, "ka_joint/%d", i);
		VERIFY(!IS_ERR(a->task));
		get_task_struct(a->task);
		kthread_bind(a->task, i + 1);
		VERIFY(!sched_setscheduler_nocheck(a->task, SCHED_FIFO, &p));
		wake_up_process(a->task);
	}
	start = ktime_get_ns();
	next = 0;
	pr_info("KA_JOINT BEGIN seconds=%d cpus=%u lockdep=%d\n",
		seconds, num_online_cpus(), IS_ENABLED(CONFIG_PROVE_LOCKING));
	do {
		bool verbose = elapsed >= next;

		cycle(verbose);
		elapsed = ktime_get_ns() - start;
		if (verbose) {
			pr_info("KA_JOINT tick round=%u elapsed_ns=%llu\n", epoch, elapsed);
			next += 30ULL * NSEC_PER_SEC;
		}
		if (seconds)
			msleep(10);
	} while (elapsed < (u64)seconds * NSEC_PER_SEC || epoch < 100);
	WRITE_ONCE(exiting, true);
	for (i = 0; i < COUNT; i++) {
		complete(&roles[i].start);
		VERIFY(!kthread_stop_put(roles[i].task));
	}
	pr_info("KA_JOINT END rounds=%u elapsed_ns=%llu restored=1\n", epoch, elapsed);
	return 0;
}
late_initcall(run_joint);
