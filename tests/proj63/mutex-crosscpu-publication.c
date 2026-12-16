// SPDX-License-Identifier: GPL-2.0-only
/*
 * Disposable two-vCPU VM only, with an independent outer watchdog.
 * Built in under kernel/locking. Opt in exactly once: proj63.crosscpu=1.
 * Positive mutex publication check, not a latency or branch-hit probe.
 * The single deadline bounds admission, waits and acceptance. Creation,
 * mutex_lock and final kthread exit cannot themselves be timed out here.
 * No worker or object it can touch lives in init memory or on init's stack.
 */
#include <linux/completion.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/pid.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <linux/string.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

#if !defined(CONFIG_PROJ63_MUTEX_PI) || !defined(CONFIG_PROJ63_MUTEX_LOCAL_PARK)
#error "Requires the ordinary PI mutex local-park configuration"
#endif

static int selected;
static unsigned long deadline;
static DEFINE_MUTEX(target);
static u32 payload[4] __cacheline_aligned_in_smp;
static u32 seen[4], result;
static int before, boost, after, owner_tid, waiter_tid, read_cpu;

struct xp_actor {
	struct task_struct *task;
	struct completion ready, go, done;
	int cpu, fifo, tid, setup;
	bool allow;
};

static struct xp_actor low = { .cpu = 1, .fifo = 20 };
static struct xp_actor high = { .cpu = 0, .fifo = 80 };

static int __init select_crosscpu(char *s)
{
	selected = !selected && !strcmp(s, "1") ? 1 : -1;
	return 1;
}
__setup("proj63.crosscpu=", select_crosscpu);

static bool in_time(void)
{
	return time_before(jiffies, deadline);
}

static bool wait_until(struct completion *c)
{
	unsigned long now = jiffies;

	return time_before(now, deadline) &&
	       wait_for_completion_timeout(c, deadline - now) && in_time();
}

static bool role_ok(struct xp_actor *a)
{
	int prio = 99 - a->fifo;

	return current == a->task && raw_smp_processor_id() == a->cpu &&
	       current->policy == SCHED_FIFO && current->rt_priority == a->fifo &&
	       current->normal_prio == prio && READ_ONCE(current->prio) == prio;
}

/* One observation, no polling. The waiter never escapes wait_lock. */
static bool witness(void)
{
	struct rt_mutex_base *b = &target.rtmutex;
	struct rt_mutex_waiter *w;
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&b->wait_lock, flags);
	w = rt_mutex_top_waiter(b);
	boost = READ_ONCE(current->prio);
	ok = current == low.task && raw_smp_processor_id() == 1 &&
	     (unsigned long)READ_ONCE(b->owner) ==
			((unsigned long)low.task | RT_MUTEX_HAS_WAITERS) &&
	     w && w->lock == b && w->task == high.task &&
	     b->waiters.rb_root.rb_node == &w->tree.entry &&
	     !w->tree.entry.rb_left && !w->tree.entry.rb_right &&
	     w->tree.prio == 19 && current->normal_prio == 79 && boost == 19;
	if (ok) {
		owner_tid = task_pid_nr(current);
		waiter_tid = task_pid_nr(w->task);
	}
	raw_spin_unlock_irqrestore(&b->wait_lock, flags);
	return ok;
}

static noinline u32 work(void)
{
	u32 x = 1, n = 250000;

	while (n--) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r" (x));
	}
	return x;
}

static int publish(void)
{
	int rc = -EINVAL;

	mutex_lock(&target);
	before = READ_ONCE(current->prio);
	high.allow = role_ok(&low) && before == 79 && in_time();
	complete(&high.go);
	if (!high.allow)
		goto out;

	result = work();
	if (!witness()) {
		rc = -ENODATA;
		goto out;
	}
	if (!in_time() || result != 3265584401U)
		goto out;
	WRITE_ONCE(payload[0], 0x13579bdfU);
	WRITE_ONCE(payload[1], 0x2468ace0U);
	WRITE_ONCE(payload[2], 0xc001cafeU);
	WRITE_ONCE(payload[3], 0x5a17b00bU);
	rc = 0;
out:
	mutex_unlock(&target);
	after = READ_ONCE(current->prio);
	if (after != 79 || !role_ok(&low))
		return -EINVAL;
	return rc;
}

static int consume(void)
{
	u32 a, b, c, d;

	mutex_lock(&target);
	a = READ_ONCE(payload[0]);
	b = READ_ONCE(payload[1]);
	c = READ_ONCE(payload[2]);
	d = READ_ONCE(payload[3]);
	read_cpu = raw_smp_processor_id();
	mutex_unlock(&target);

	seen[0] = a;
	seen[1] = b;
	seen[2] = c;
	seen[3] = d;
	return read_cpu == 0 && role_ok(&high) && a == 0x13579bdfU &&
	       b == 0x2468ace0U && c == 0xc001cafeU && d == 0x5a17b00bU ?
	       0 : -EIO;
}

static int run_actor(void *data)
{
	struct xp_actor *a = data;
	struct sched_param sp = { .sched_priority = a->fifo };
	int rc = -ETIMEDOUT;

	a->tid = task_pid_nr(current);
	a->setup = sched_setscheduler_nocheck(current, SCHED_FIFO, &sp);
	if (!a->setup && !role_ok(a))
		a->setup = -EINVAL;
	complete(&a->ready);
	if (wait_until(&a->go) && a->allow && !a->setup && role_ok(a))
		rc = a == &low ? publish() : consume();
	if (!in_time())
		rc = -ETIMEDOUT;
	kthread_complete_and_exit(&a->done, rc);
}

static int start_actor(struct xp_actor *a)
{
	struct task_struct *p;

	init_completion(&a->ready);
	init_completion(&a->go);
	init_completion(&a->done);
	if (!in_time())
		return -ETIMEDOUT;
	p = kthread_create(run_actor, a, "p63xp-%d", a->cpu);
	if (IS_ERR(p))
		return PTR_ERR(p);
	a->task = get_task_struct(p);
	kthread_bind(p, a->cpu);
	wake_up_process(p);
	if (!wait_until(&a->ready))
		return -ETIMEDOUT;
	return a->setup;
}

static int drain(struct xp_actor *a, int *joined)
{
	unsigned long now = jiffies;

	if (!a->task)
		return 0;
	if (!wait_for_completion_timeout(&a->done,
			time_before(now, deadline) ? deadline - now : 0))
		return -ETIMEDOUT;
	(*joined)++;
	return kthread_stop(a->task);
}

static bool clean(void)
{
	struct rt_mutex_base *b = &target.rtmutex;
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&b->wait_lock, flags);
	ok = !READ_ONCE(b->owner) && !rt_mutex_has_waiters(b) &&
	     !rb_first_cached(&b->waiters);
	raw_spin_unlock_irqrestore(&b->wait_lock, flags);
	return ok;
}

static int __init crosscpu(void)
{
	int rc = -EINVAL, lrc, hrc, joined = 0;
	const char *stage = "profile";

	if (!selected)
		return 0;
	if (selected != 1 || num_online_cpus() != 2 || !cpu_online(0) ||
	    !cpu_online(1) || IS_ENABLED(CONFIG_PREEMPT_RT) ||
	    IS_ENABLED(CONFIG_DEBUG_LOCK_ALLOC) || IS_ENABLED(CONFIG_DEBUG_MUTEXES) ||
	    IS_ENABLED(CONFIG_DEBUG_RT_MUTEXES) || IS_ENABLED(CONFIG_SCHED_CLASS_EXT) ||
	    IS_ENABLED(CONFIG_SCHED_PROXY_EXEC))
		goto hold;

	pr_info("P63XP BEGIN cpus=2 pi=1 lp=1\n");
	deadline = jiffies + 2 * HZ;
	stage = "setup";
	rc = start_actor(&low);
	if (!rc)
		rc = start_actor(&high);
	if (!rc && (!in_time() || low.tid <= 0 || high.tid <= 0 ||
		    low.tid == high.tid))
		rc = -EINVAL;
	low.allow = !rc;
	if (rc && high.task)
		complete(&high.go);
	if (low.task)
		complete(&low.go);

	lrc = drain(&low, &joined);
	hrc = drain(&high, &joined);
	/* Retain both pins on incomplete drain in this single-use guest. */
	if (joined == !!low.task + !!high.task) {
		if (low.task)
			put_task_struct(low.task);
		if (high.task)
			put_task_struct(high.task);
	}
	if (rc)
		goto hold;
	stage = lrc == -ENODATA ? "witness" : "workers";
	rc = lrc ?: hrc;
	if (rc)
		goto hold;
	stage = "final";
	rc = -EINVAL;
	if (joined != 2 || owner_tid != low.tid || waiter_tid != high.tid ||
	    !clean() || !in_time())
		goto hold;
	pr_info("P63XP ROLES ltid=%d htid=%d lcpu=1 hcpu=0 lfifo=20 hfifo=80\n",
		low.tid, high.tid);
	pr_info("P63XP WITNESS owner=%d waiter=%d single=1 before=%d boost=%d after=%d work=%u\n",
		owner_tid, waiter_tid, before, boost, after, result);
	pr_info("P63XP DATA cpu=%d words=%08x,%08x,%08x,%08x bounded=1\n",
		read_cpu, seen[0], seen[1], seen[2], seen[3]);
	pr_info("P63XP END rc=0 joined=2 clean=1\n");
	return 0;
hold:
	pr_err("P63XP HOLD rc=%d stage=%s joined=%d\n", rc, stage, joined);
	return rc;
}
late_initcall_sync(crosscpu);
