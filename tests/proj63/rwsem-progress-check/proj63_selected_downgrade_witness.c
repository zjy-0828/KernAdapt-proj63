// SPDX-License-Identifier: GPL-2.0-only
/* Positive-only selected rwsem downgrade observation; no timing. */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include "rtmutex_common.h"

#if !defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_PROJ63_RWSEM_READER_PI)
#error "Selected downgrade witness requires both ordinary rwsem PI options"
#endif

static struct rw_semaphore subject;
static struct proj63_rwsem_reader_bank bank;
static DECLARE_COMPLETION(writer_entered);
static DECLARE_COMPLETION(writer_done);
static int payload;
static int payload_seen;
static bool enabled;

struct downgrade_view {
	int count;
	unsigned int live, observed, named;
	bool controller_owner, next_owner, next_queued;
	bool exact_slot, gate_empty, fifo_empty, bank_empty;
};

static int __init select_downgrade_witness(char *arg)
{
	enabled = arg && !strcmp(arg, "1");
	return 1;
}
__setup("proj63.selected_downgrade=", select_downgrade_witness);

static bool empty_or_uninitialized(const struct list_head *head)
{
	return !head->next || list_empty(head);
}

static struct downgrade_view snapshot(struct task_struct *next)
{
	struct rt_mutex_base *gate = &subject.rwbase.rtmutex;
	struct downgrade_view v = {};
	struct task_struct *owner;
	struct rb_node *node;
	unsigned long flags;
	int i;

	raw_spin_lock_irqsave(&gate->wait_lock, flags);
	owner = rt_mutex_owner(gate);
	node = rb_first_cached(&gate->waiters);
	v.count = atomic_read(&subject.rwbase.readers);
	v.controller_owner = owner == current;
	v.next_owner = owner == next;
	if (node) {
		struct rt_mutex_waiter *w;

		w = rb_entry(node, struct rt_mutex_waiter, tree.entry);
		v.next_queued = w->task == next && w->lock == gate;
	}
	v.gate_empty = !READ_ONCE(gate->owner) && !node &&
		       RB_EMPTY_ROOT(&gate->waiters.rb_root);
	v.fifo_empty = empty_or_uninitialized(&bank.progress.reader_waiters) &&
		       empty_or_uninitialized(&bank.progress.reader_grants);

	/* Same gate wait_lock -> register_lock order as the downgrade. */
	raw_spin_lock(&bank.register_lock);
	v.live = bank.live;
	v.observed = bank.observed;
	v.bank_empty = !v.live && !v.observed;
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		struct proj63_rwsem_reader *s = &bank.slots[i];
		struct task_struct *reader = READ_ONCE(s->task);
		bool retiring = smp_load_acquire(&s->retiring);

		v.bank_empty &= !reader && !s->depth && !retiring &&
				!READ_ONCE(s->guard.owner);
		if (reader != current)
			continue;
		v.named++;
		v.exact_slot |= v.live == BIT(i) && v.observed == BIT(i) &&
				s->depth == 1 && !retiring &&
				rt_mutex_owner(&s->guard) == current;
	}
	raw_spin_unlock(&bank.register_lock);
	raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
	return v;
}

static bool wait_stage(struct task_struct *next, bool downgraded,
		       struct downgrade_view *v)
{
	unsigned long deadline = jiffies + 2 * HZ;

	do {
		*v = snapshot(next);
		if (v->fifo_empty && !completion_done(&writer_entered)) {
			if (!downgraded && v->count == WRITER_BIAS &&
			    v->controller_owner && v->next_queued && v->bank_empty)
				return true;
			if (downgraded && v->count == 1 && v->next_owner &&
			    v->named == 1 && v->exact_slot)
				return true;
		}
		usleep_range(100, 200);
	} while (time_before(jiffies, deadline));
	return false;
}

static int next_writer(void *unused)
{
	int rc = 0;

	down_write(&subject);
	WRITE_ONCE(payload_seen, READ_ONCE(payload));
	if (READ_ONCE(payload_seen) != 51 ||
	    atomic_read(&subject.rwbase.readers) != WRITER_BIAS ||
	    rt_mutex_owner(&subject.rwbase.rtmutex) != current)
		rc = -EINVAL;
	else
		WRITE_ONCE(payload, 52);
	complete(&writer_entered);
	up_write(&subject);
	kthread_complete_and_exit(&writer_done, rc);
}

static int __init run_selected_downgrade_witness(void)
{
	struct task_struct *next;
	struct downgrade_view v, closed;
	const char *stage = "queued";
	bool downgraded = false;
	int rc = -ETIMEDOUT, worker_rc;

	if (!enabled)
		return 0;
	if (!cpu_online(1)) {
		pr_err("P63SD HOLD stage=cpu rc=%d\n", -ENODEV);
		return -ENODEV;
	}
	init_rwsem_reader_pi(&subject, &bank);
	if (subject.reader_pi != bank.slots || subject.read_progress != &bank.progress) {
		pr_err("P63SD HOLD stage=sidecar rc=%d\n", -EINVAL);
		return -EINVAL;
	}
	next = kthread_create(next_writer, NULL, "p63sd/next-writer");
	if (IS_ERR(next)) {
		pr_err("P63SD HOLD stage=create rc=%ld\n", PTR_ERR(next));
		return PTR_ERR(next);
	}
	get_task_struct(next);
	kthread_bind(next, 1);
	down_write(&subject);
	WRITE_ONCE(payload, 51);
	pr_info("P63SD BEGIN\n");
	wake_up_process(next);

	if (!wait_stage(next, false, &v))
		goto release;
	pr_info("P63SD QUEUED count=%d actual_next_writer=1\n", v.count);
	downgrade_write(&subject);
	downgraded = true;
	stage = "drain";
	if (!wait_stage(next, true, &v))
		goto release;
	pr_info("P63SD DRAIN count=%d named=%u live=%x observed=%x depth=1 guard_owner=controller next_entered=0\n",
		v.count, v.named, v.live, v.observed);
	rc = 0;

release:
	if (downgraded)
		up_read(&subject);
	else
		up_write(&subject);
	if (!wait_for_completion_timeout(&writer_done, 2 * HZ)) {
		/* The writer uses only static storage; do not wait indefinitely. */
		put_task_struct(next);
		pr_err("P63SD HOLD stage=join rc=%d\n", -ETIMEDOUT);
		return -ETIMEDOUT;
	}
	closed = snapshot(next);
	worker_rc = kthread_stop_put(next);
	if (rc) {
		pr_err("P63SD HOLD stage=%s rc=%d count=%d named=%u live=%x observed=%x\n",
		       stage, rc, v.count, v.named, v.live, v.observed);
		return rc;
	}
	if (worker_rc || !completion_done(&writer_entered) ||
	    READ_ONCE(payload_seen) != 51 || READ_ONCE(payload) != 52 ||
	    closed.count != (int)READER_BIAS ||
	    !closed.gate_empty || !closed.fifo_empty || !closed.bank_empty) {
		pr_err("P63SD HOLD stage=cleanup rc=%d worker=%d count=%d gate=%d fifo=%d bank=%d\n",
		       -EINVAL, worker_rc, closed.count, closed.gate_empty,
		       closed.fifo_empty, closed.bank_empty);
		return -EINVAL;
	}
	pr_info("P63SD PASS saw=51 committed=52 count=%d gate_empty=1 fifo_empty=1 bank_empty=1\n",
		closed.count);
	return 0;
}
late_initcall(run_selected_downgrade_witness);
