// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, AI-assisted. Diagnostic only. No hooks on the shipping path. */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

static struct rw_semaphore obj;
static struct proj63_rwsem_reader_bank bank;
static struct task_struct *r, *w;
static int rounds, site, iter, base;
static bool entered, leaving, stop_workers, candidate;
static DECLARE_COMPLETION(start_r);
static DECLARE_COMPLETION(start_w);
static DECLARE_COMPLETION(hit);
static DECLARE_COMPLETION(resume_hook);
static DECLARE_COMPLETION(scanned);
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(drop);
static DECLARE_COMPLETION(done_r);
static DECLARE_COMPLETION(done_w);

#define REQUIRE(x) do { if (!(x)) panic("KA_LATE FAIL site=%d i=%d line=%d", \
					site, iter, __LINE__); } while (0)
static void take(struct completion *c)
{
	REQUIRE(wait_for_completion_timeout(c, 5 * HZ));
}

static int __init setup_late(char *s)
{
	return !kstrtoint(s, 10, &rounds);
}
__setup("ka_late=", setup_late);

/* Slots 1..4 are reader sites. 5 is before writer scan. 6 is after it. */
void ka_late_hook(struct rw_semaphore *sem, int point);
void ka_late_hook(struct rw_semaphore *sem, int point)
{
	if (sem != &obj)
		return;
	if (point == 6) {
		if (site <= 3)
			complete(&scanned);
		return;
	}
	if (point == site) {
		complete(&hit);
		take(&resume_hook);
	}
}

static int reader(void *unused)
{
	base = current->normal_prio;
	for (;;) {
		wait_for_completion(&start_r);
		if (READ_ONCE(stop_workers))
			return 0;
		down_read(&obj);
		complete(&held);
		take(&drop);
		WRITE_ONCE(leaving, true);
		up_read(&obj);
		REQUIRE(current->prio == base && !current->pi_blocked_on);
		complete(&done_r);
	}
}

static int writer(void *unused)
{
	for (;;) {
		wait_for_completion(&start_w);
		if (READ_ONCE(stop_workers))
			return 0;
		down_write(&obj);
		WRITE_ONCE(entered, true);
		REQUIRE(READ_ONCE(leaving) && rt_mutex_owner(&obj.rwbase.rtmutex) == current);
		REQUIRE(atomic_read(&obj.rwbase.readers) == WRITER_BIAS);
		up_write(&obj);
		REQUIRE(current->prio == current->normal_prio && !current->pi_blocked_on);
		complete(&done_w);
	}
}

static void wait_pi(void)
{
	struct rt_mutex_base *g = &bank.slots[0].guard;
	unsigned long flags, limit = jiffies + 5 * HZ;
	bool ok;

	do {
		raw_spin_lock_irqsave(&g->wait_lock, flags);
		ok = rt_mutex_owner(g) == r && rt_mutex_has_waiters(g) &&
		     rt_mutex_top_waiter(g)->task == w && READ_ONCE(r->prio) == w->normal_prio;
		raw_spin_unlock_irqrestore(&g->wait_lock, flags);
		if (ok)
			return;
		usleep_range(10, 30);
	} while (time_before(jiffies, limit));
	REQUIRE(false);
}

static int __init run_late(void)
{
	struct sched_param p = { .sched_priority = 80 };
	int late, anon, donated, i;

	if (!rounds)
		return 0;
#ifdef KA_CLAIM_CHECK
	candidate = true;
#endif
	REQUIRE(num_online_cpus() >= 4 && rounds > 0 && rounds <= 10000);
	init_rwsem_reader_pi(&obj, &bank);
	r = kthread_create(reader, NULL, "ka-reader");
	w = kthread_create(writer, NULL, "ka-writer");
	REQUIRE(!IS_ERR(r) && !IS_ERR(w));
	kthread_bind(r, 1);
	kthread_bind(w, 2);
	REQUIRE(!sched_setscheduler_nocheck(w, SCHED_FIFO, &p));
	wake_up_process(r);
	wake_up_process(w);
	pr_info("KA_LATE start candidate=%d cpus=%u sem=%px guard=%px reader=%d writer=%d\n",
		candidate, num_online_cpus(), &obj, &bank.slots[0].guard, r->pid, w->pid);
	for (site = 1; site <= 5; site++) {
		late = anon = donated = 0;
		for (iter = 0; iter < rounds; iter++) {
			entered = leaving = false;
			complete(&start_r);
			if (site == 5) {
				take(&held);
				complete(&start_w);
				take(&hit);
				complete(&resume_hook);
				wait_pi();
			} else {
				take(&hit);
				complete(&start_w);
				if (site <= 3)
					take(&scanned);
				else
					wait_pi();
				complete(&resume_hook);
				take(&held);
			}
			REQUIRE(!READ_ONCE(entered) && !READ_ONCE(leaving));
			REQUIRE(atomic_read(&obj.rwbase.readers) == 1);
			REQUIRE(rt_mutex_owner(&obj.rwbase.rtmutex) == w);
			REQUIRE(!bank.slots[1].task && !rt_mutex_owner(&bank.slots[1].guard));
			if (bank.slots[0].task) {
				REQUIRE(bank.slots[0].task == r && bank.slots[0].depth == 1);
				REQUIRE(rt_mutex_owner(&bank.slots[0].guard) == r);
				if (site <= 3) {
					REQUIRE(READ_ONCE(r->prio) == base);
					late++;
				} else {
					REQUIRE(READ_ONCE(r->prio) == w->normal_prio);
					donated++;
				}
			} else {
				REQUIRE(!rt_mutex_owner(&bank.slots[0].guard));
				REQUIRE(READ_ONCE(r->prio) == base);
				anon++;
			}
			if (!iter)
				pr_info("KA_LATE trace site=%d generation=1 count=1 owner=%d prio=%d base=%d writer_prio=%d entered=0\n",
					site, bank.slots[0].task ? r->pid : 0, r->prio, base, w->prio);
			complete(&drop);
			take(&done_r);
			take(&done_w);
			REQUIRE(entered && !rt_mutex_owner(&obj.rwbase.rtmutex));
			REQUIRE(atomic_read(&obj.rwbase.readers) == READER_BIAS);
			for (i = 0; i < 2; i++)
				REQUIRE(!bank.slots[i].task && !bank.slots[i].depth &&
					!rt_mutex_owner(&bank.slots[i].guard));
			REQUIRE(!bank.progress.sleeping_for_count);
		}
		pr_info("KA_LATE site=%d n=%d late=%d anon=%d pi=%d restored=%d\n",
			site, rounds, late, anon, donated, rounds);
		REQUIRE(donated == (site >= 4 ? rounds : 0));
		REQUIRE(late == (!candidate && (site == 2 || site == 3) ? rounds : 0));
	}
	WRITE_ONCE(stop_workers, true);
	complete(&start_r);
	complete(&start_w);
	pr_info("KA_LATE END candidate=%d\n", candidate);
	return 0;
}
late_initcall(run_late);
