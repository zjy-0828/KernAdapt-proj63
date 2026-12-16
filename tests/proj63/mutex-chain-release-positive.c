// SPDX-License-Identifier: GPL-2.0-only
/*
 * Single-use, built-in Linux 6.18 VM fixture, proj63.chain_release=1.
 * AI-assisted extraction of the normal release case from KernAdapt-proj63
 * tests/proj63/mutex-vm/proj63_fixture.c (6e59e9a696be). No other cases.
 * The legacy event field ns is a strict ordinal for chain_checks, NOT time.
 * A separate host watchdog must bound the whole disposable guest: creation,
 * lock acquisition, scheduler internals and final thread exit can block.
 * Workers and objects reachable on incomplete drain are never init memory.
 */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/pid.h>
#include <linux/rbtree.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <linux/string.h>
#include <linux/wait.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

#if !defined(CONFIG_PROJ63_MUTEX_PI) || !defined(CONFIG_PROJ63_MUTEX_LOCAL_PARK) || \
	!defined(CONFIG_PROJ63_MUTEX_VM_TEST) || !defined(CONFIG_IKCONFIG) || \
	!defined(CONFIG_SMP) || CONFIG_NR_CPUS != 2 || defined(CONFIG_MODULES)
#error "Requires the built-in two-CPU project PI/local-park VM profile"
#endif

enum { LOCK_A = 3, LOCK_B = 4 };
static DEFINE_MUTEX(chain_a);
static DEFINE_MUTEX(chain_b);
static DECLARE_COMPLETION(release_b);
static DECLARE_COMPLETION(returned_b);
static DECLARE_COMPLETION(acquired_b);
static DECLARE_COMPLETION(finish_l2);
static DECLARE_COMPLETION(release_a);
static atomic_t owner_a, owner_b, violations, event_count;
static unsigned long deadline;
static int selected, edges;

struct actor {
	const char *role;
	int fifo, setup, tid;
	struct task_struct *task;
	struct completion ready, done;
};

static struct actor l2 = { .role = "L2", .fifo = 10 };
static struct actor l1 = { .role = "L1", .fifo = 20 };
static struct actor high = { .role = "H", .fifo = 80 };

struct event {
	const char *name, *role;
	int lock_id, tid, cpu, base, eff, value;
};

static struct event events[20];

static int __init select_release(char *s)
{
	selected = !selected && !strcmp(s, "1") ? 1 : -1;
	return 1;
}
__setup("proj63.chain_release=", select_release);

static bool in_time(void)
{
	return time_before(jiffies, deadline);
}

static bool await_gate(struct completion *gate)
{
	unsigned long now = jiffies;

	return time_before(now, deadline) &&
	       wait_for_completion_timeout(gate, deadline - now) && in_time();
}

static void record_lock(const char *name, struct actor *a, int value,
			int lock_id, int expected)
{
	struct task_struct *p = a->task;
	unsigned int i = atomic_fetch_inc(&event_count);
	struct event *e;

	if (i >= ARRAY_SIZE(events)) {
		atomic_inc(&violations);
		return;
	}
	e = &events[i];
	*e = (struct event) {
		.name = name, .role = a->role, .lock_id = lock_id,
		.tid = task_pid_nr(p), .cpu = task_cpu(p), .value = value,
		.base = READ_ONCE(p->normal_prio), .eff = READ_ONCE(p->prio),
	};
	if (e->tid != a->tid || e->tid <= 0 || e->cpu != 1 ||
	    p->policy != SCHED_FIFO || p->rt_priority != a->fifo ||
	    e->base != 99 - a->fifo || e->eff != expected)
		atomic_inc(&violations);
}

static void owner_update(struct mutex *m, atomic_t *owner, int old, int new)
{
	if (mutex_get_owner(m) != (unsigned long)current ||
	    atomic_cmpxchg(owner, old, new) != old)
		atomic_inc(&violations);
}

static int chain_l2(void)
{
	bool ok;

	mutex_lock(&chain_b);
	owner_update(&chain_b, &owner_b, 0, l2.tid);
	record_lock("held_B", &l2, 0, LOCK_B, 89);
	complete(&l2.ready);
	ok = await_gate(&release_b);
	record_lock("before_B_unlock", &l2, 0, LOCK_B, 19);
	owner_update(&chain_b, &owner_b, l2.tid, 0);
	mutex_unlock(&chain_b);
	record_lock("after_B_unlock", &l2, 0, LOCK_B, 89);
	complete(&returned_b);
	/* The controller must sample a live L2 after B has changed hands. */
	return ok && await_gate(&finish_l2) ? 0 : -ETIMEDOUT;
}

static int chain_l1(void)
{
	bool ok;

	mutex_lock(&chain_a);
	owner_update(&chain_a, &owner_a, 0, l1.tid);
	record_lock("held_A", &l1, 0, LOCK_A, 79);
	if (mutex_get_owner(&chain_b) != (unsigned long)l2.task ||
	    atomic_read(&owner_b) != l2.tid)
		atomic_inc(&violations);
	record_lock("attempt_B", &l1, atomic_read(&owner_b), LOCK_B, 79);
	complete(&l1.ready);
	mutex_lock(&chain_b);
	owner_update(&chain_b, &owner_b, 0, l1.tid);
	record_lock("acquired_B", &l1, 0, LOCK_B, 19);
	complete(&acquired_b);
	ok = await_gate(&release_a);
	owner_update(&chain_b, &owner_b, l1.tid, 0);
	mutex_unlock(&chain_b);
	record_lock("after_B_unlock", &l1, 0, LOCK_B, 19);
	record_lock("before_A_unlock", &l1, 0, LOCK_A, 19);
	owner_update(&chain_a, &owner_a, l1.tid, 0);
	mutex_unlock(&chain_a);
	record_lock("after_A_unlock", &l1, 0, LOCK_A, 79);
	return ok ? 0 : -ETIMEDOUT;
}

static int chain_h(void)
{
	if (mutex_get_owner(&chain_a) != (unsigned long)l1.task ||
	    atomic_read(&owner_a) != l1.tid)
		atomic_inc(&violations);
	record_lock("attempt_A", &high, atomic_read(&owner_a), LOCK_A, 19);
	complete(&high.ready);
	mutex_lock(&chain_a);
	owner_update(&chain_a, &owner_a, 0, high.tid);
	record_lock("acquired_A", &high, 0, LOCK_A, 19);
	owner_update(&chain_a, &owner_a, high.tid, 0);
	mutex_unlock(&chain_a);
	return 0;
}

static int run_actor(void *arg)
{
	struct actor *a = arg;
	struct sched_param param = { .sched_priority = a->fifo };
	int rc;

	a->tid = task_pid_nr(current);
	rc = sched_setscheduler_nocheck(current, SCHED_FIFO, &param);
	if (!rc && (current != a->task || a->tid <= 0 ||
		    raw_smp_processor_id() != 1 || !in_time()))
		rc = -EINVAL;
	a->setup = rc;
	if (rc)
		complete(&a->ready);
	else if (a == &l2)
		rc = chain_l2();
	else if (a == &l1)
		rc = chain_l1();
	else
		rc = chain_h();
	if (!in_time())
		rc = -ETIMEDOUT;
	kthread_complete_and_exit(&a->done, rc);
}

static int spawn_actor(struct actor *a)
{
	struct task_struct *p;

	if (!in_time())
		return -ETIMEDOUT;
	init_completion(&a->ready);
	init_completion(&a->done);
	p = kthread_create(run_actor, a, "p63c-%s", a->role);
	if (IS_ERR(p))
		return PTR_ERR(p);
	a->task = get_task_struct(p);
	kthread_bind(p, 1);
	wake_up_process(p);
	return await_gate(&a->ready) ? a->setup : -ETIMEDOUT;
}

/* Called under task_call_func's scheduler locks, never under wait_lock. */
static int asleep(struct task_struct *p, void *unused)
{
	return READ_ONCE(p->__state) == TASK_UNINTERRUPTIBLE &&
	       !p->on_rq && !p->on_cpu && p->pi_blocked_on != NULL;
}

/*
 * The owner retains this lock behind a closed release gate. First
 * establish an actual off-runqueue sleep, then check the sole waiter under
 * that lock's wait_lock. Never retain a waiter or nest these observations.
 */
static bool edge(struct mutex *m, struct actor *owner, struct actor *waiter,
		 int prio)
{
	struct rt_mutex_base *b = &m->rtmutex;
	struct rt_mutex_waiter *w;
	struct rb_node *node;
	unsigned long flags;
	bool ok;

	while (in_time() && !task_call_func(waiter->task, asleep, NULL))
		usleep_range(50, 100);
	if (!in_time())
		return false;
	raw_spin_lock_irqsave(&b->wait_lock, flags);
	node = rb_first_cached(&b->waiters);
	w = rb_entry_safe(node, struct rt_mutex_waiter, tree.entry);
	ok = (unsigned long)READ_ONCE(b->owner) ==
			((unsigned long)owner->task | RT_MUTEX_HAS_WAITERS) &&
	     w && b->waiters.rb_root.rb_node == node &&
	     !node->rb_left && !node->rb_right && w->lock == b &&
	     w->task == waiter->task && w->tree.prio == prio &&
	     READ_ONCE(owner->task->prio) == prio &&
	     READ_ONCE(waiter->task->prio) == prio;
	raw_spin_unlock_irqrestore(&b->wait_lock, flags);
	if (ok)
		edges++;
	return ok && in_time();
}

static int run_chain(const char **stage)
{
	int rc;

	*stage = "L2";
	rc = spawn_actor(&l2);
	if (rc)
		return rc;
	*stage = "L1";
	rc = spawn_actor(&l1);
	if (rc)
		return rc;
	*stage = "first";
	if (l1.tid == l2.tid || !edge(&chain_b, &l2, &l1, 79))
		return -ENODATA;
	record_lock("blocked_B", &l1, TASK_UNINTERRUPTIBLE, LOCK_B, 79);
	record_lock("first_donation", &l2, l1.tid, LOCK_B, 79);

	*stage = "H";
	rc = spawn_actor(&high);
	if (rc)
		return rc;
	*stage = "full";
	if (high.tid == l1.tid || high.tid == l2.tid ||
	    !edge(&chain_a, &l1, &high, 19))
		return -ENODATA;
	record_lock("blocked_A", &high, TASK_UNINTERRUPTIBLE, LOCK_A, 19);
	if (!edge(&chain_b, &l2, &l1, 19))
		return -ENODATA;
	record_lock("chain_wait_B", &l1, TASK_UNINTERRUPTIBLE, LOCK_B, 19);
	record_lock("full_chain", &l1, high.tid, LOCK_A, 19);
	record_lock("full_chain", &l2, l1.tid, LOCK_B, 19);

	*stage = "handoff";
	complete(&release_b);
	if (!await_gate(&acquired_b) || !await_gate(&returned_b))
		return -ETIMEDOUT;
	if (atomic_read(&owner_a) != l1.tid || atomic_read(&owner_b) != l1.tid ||
	    mutex_get_owner(&chain_b) != (unsigned long)l1.task ||
	    !edge(&chain_a, &l1, &high, 19))
		return -ENODATA;
	record_lock("still_waiting_A", &high, TASK_UNINTERRUPTIBLE, LOCK_A, 19);
	record_lock("post_B_release", &l2, l1.tid, LOCK_B, 89);
	record_lock("post_B_release", &l1, high.tid, LOCK_A, 19);
	return 0;
}

static int drain(struct actor *a, int *joined)
{
	unsigned long now = jiffies, limit = deadline + HZ;
	int rc;

	if (!a->task)
		return 0;
	if (!wait_for_completion_timeout(&a->done,
			time_before(now, limit) ? limit - now : 0))
		return -ETIMEDOUT;
	rc = kthread_stop(a->task);
	(*joined)++;
	return rc;
}

static bool clean(struct mutex *m)
{
	struct rt_mutex_base *b = &m->rtmutex;
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&b->wait_lock, flags);
	ok = !READ_ONCE(b->owner) && !rt_mutex_has_waiters(b) &&
	     !rb_first_cached(&b->waiters);
	raw_spin_unlock_irqrestore(&b->wait_lock, flags);
	return ok;
}

static int __init chain_release(void)
{
	const char *stage = "profile";
	int rc = -EINVAL, joined = 0, r2, r1, rh, i;
	cpumask_t saved;

	if (!selected)
		return 0;
	if (selected != 1 || num_online_cpus() != 2 || !cpu_online(0) ||
	    !cpu_online(1) || IS_ENABLED(CONFIG_PREEMPT_RT) ||
	    IS_ENABLED(CONFIG_DEBUG_LOCK_ALLOC) || IS_ENABLED(CONFIG_DEBUG_MUTEXES) ||
	    IS_ENABLED(CONFIG_DEBUG_RT_MUTEXES) || IS_ENABLED(CONFIG_SCHED_CLASS_EXT) ||
	    IS_ENABLED(CONFIG_SCHED_PROXY_EXEC))
		goto hold;
	cpumask_copy(&saved, current->cpus_ptr);
	stage = "affinity";
	rc = set_cpus_allowed_ptr(current, cpumask_of(0));
	if (rc)
		goto hold;

	pr_info("P63C BEGIN cpus=2 pi=1 lp=1 ns=ordinal\n");
	pr_info("P63 begin case=chain_release lock_id=3\n");
	deadline = jiffies + 5 * HZ;
	rc = raw_smp_processor_id() == 0 ? run_chain(&stage) : -EINVAL;
	if (rc)
		complete_all(&release_b);
	complete_all(&finish_l2);
	complete_all(&release_a);
	r2 = drain(&l2, &joined);
	r1 = drain(&l1, &joined);
	rh = drain(&high, &joined);
	/* Keep all pins if a late worker could still refer to another actor. */
	if (joined == !!l2.task + !!l1.task + !!high.task) {
		if (l2.task)
			put_task_struct(l2.task);
		if (l1.task)
			put_task_struct(l1.task);
		if (high.task)
			put_task_struct(high.task);
	}
	if (!rc) {
		stage = "drain";
		rc = r2 ?: r1 ?: rh;
	}
	if (set_cpus_allowed_ptr(current, &saved)) {
		stage = "restore";
		rc = -EINVAL;
	}
	if (rc)
		goto hold;
	stage = "final";
	rc = -EINVAL;
	if (joined != 3 || edges != 4 || atomic_read(&violations) ||
	    atomic_read(&event_count) != ARRAY_SIZE(events) ||
	    atomic_read(&owner_a) || atomic_read(&owner_b) ||
	    !clean(&chain_a) || !clean(&chain_b) || !in_time())
		goto hold;

	for (i = 0; i < ARRAY_SIZE(events); i++) {
		const struct event *e = &events[i];

		pr_info("P63 event case=chain_release lock_id=%d role=%s tid=%d cpu=%d name=%s ns=%d base=%d eff=%d value=%d\n",
			e->lock_id, e->role, e->tid, e->cpu, e->name, i + 1,
			e->base, e->eff, e->value);
	}
	pr_info("P63 end case=chain_release violations=0 in_lock=0\n");
	pr_info("P63C END rc=0 joined=3 clean=1 edges=4\n");
	return 0;
hold:
	pr_err("P63C HOLD rc=%d stage=%s joined=%d\n", rc, stage, joined);
	return rc;
}
late_initcall_sync(chain_release);
