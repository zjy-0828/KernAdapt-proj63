// SPDX-License-Identifier: GPL-2.0-only
/* Independent boot-only API regression on a statically initialized rwsem. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#ifndef DECLARE_RWSEM_READER_PI
#define DECLARE_RWSEM_READER_PI(name) DECLARE_RWSEM(name)
#endif
static DECLARE_RWSEM_READER_PI(selected_sem);
static DECLARE_RWSEM(default_sem);
static struct rw_semaphore *edge_sem;
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(drop);
static DECLARE_COMPLETION(released);
static DECLARE_COMPLETION(attempt);
static DECLARE_COMPLETION(cancelled);
static DECLARE_COMPLETION(retry);
static DECLARE_COMPLETION(exclusive);
static int scenario;
static int writer_rc;

static void wait_event_done(struct completion *c)
{
	BUG_ON(!wait_for_completion_timeout(c, 8 * HZ));
}

static int read_actor(void *unused)
{
	if (scenario == 0) {
		down_read_non_owner(edge_sem);
	} else if (scenario == 1) {
		down_write(edge_sem);
		downgrade_write(edge_sem);
	} else {
		down_read(edge_sem);
	}
	complete(&held);
	wait_event_done(&drop);
	if (scenario != 0)
		up_read(edge_sem);
	complete(&released);
	return 0;
}

static int write_actor(void *unused)
{
	allow_signal(SIGKILL);
	complete(&attempt);
	writer_rc = down_write_killable(edge_sem);
	BUG_ON(writer_rc != -EINTR);
	flush_signals(current);
	complete(&cancelled);
	wait_event_done(&retry);
	down_write(edge_sem);
	up_write(edge_sem);
	complete(&exclusive);
	return 0;
}

static struct task_struct *start_actor(int (*fn)(void *), int cpu, int fifo)
{
	struct sched_param sp = { .sched_priority = fifo };
	struct task_struct *t = kthread_create(fn, NULL, "p63edge-%d", cpu);

	BUG_ON(IS_ERR(t));
	get_task_struct(t);
	kthread_bind(t, cpu);
	BUG_ON(sched_setscheduler_nocheck(t, SCHED_FIFO, &sp));
	wake_up_process(t);
	return t;
}

static bool edge_enabled;
static int __init enable_edge(char *s)
{
	edge_enabled = s && !strcmp(s, "1");
	return 1;
}
__setup("proj63.reader_edges=", enable_edge);

static int __init reader_edge_test(void)
{
	if (!edge_enabled)
		return 0;

	for (scenario = 0; scenario < 4; scenario++) {
		struct task_struct *r, *w;
		int waiting, restored, expected;
		unsigned long end;

		edge_sem = scenario == 3 ? &default_sem : &selected_sem;
		r = start_actor(read_actor, 1, 10);
		wait_event_done(&held);
		w = start_actor(write_actor, 2, 80);
		wait_event_done(&attempt);
		end = jiffies + 6 * HZ;
		while (!wait_task_inactive(w, TASK_KILLABLE)) {
			BUG_ON(time_after(jiffies, end));
			usleep_range(50, 100);
		}
		waiting = READ_ONCE(r->prio);
		expected = (scenario == 1 || scenario == 2) && IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI) ?
			   READ_ONCE(w->normal_prio) : READ_ONCE(r->normal_prio);
		BUG_ON(waiting != expected);
		BUG_ON(send_sig(SIGKILL, w, 1));
		wait_event_done(&cancelled);
		restored = READ_ONCE(r->prio);
		BUG_ON(restored != READ_ONCE(r->normal_prio) || !rwsem_is_locked(edge_sem));
		/* Exercise the explicit non-owner API with a different releasing task. */
		if (!scenario)
			up_read_non_owner(edge_sem);
		complete(&drop);
		wait_event_done(&released);
		complete(&retry);
		wait_event_done(&exclusive);
		BUG_ON(rwsem_is_locked(edge_sem) || !debug_locks);
		pr_info("P63RE case=%d reader=%d writer=%d waiting=%d restored=%d rc=%d retry=1\n",
			scenario, task_pid_nr(r), task_pid_nr(w), waiting, restored, writer_rc);
		BUG_ON(kthread_stop_put(r));
		BUG_ON(kthread_stop_put(w));
	}
	pr_info("P63RE done=4\n");
	return 0;
}
late_initcall(reader_edge_test);
