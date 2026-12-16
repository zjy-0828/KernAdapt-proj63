// SPDX-License-Identifier: GPL-2.0-only
/*
 * Positive-only V2 witness: selected ordinary downgrade + one FIFO reader.
 * The grant is inferred from exact prequeue order and the normal public
 * acquire under a still-draining writer, not sampled inside publication.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched.h>
#include <linux/sched/prio.h>
#include <linux/sched/task.h>
#include "rtmutex_common.h"

#if defined(CONFIG_PREEMPT_RT) || !defined(CONFIG_PROJ63_RWSEM_PI) || \
	!defined(CONFIG_PROJ63_RWSEM_READER_PI)
#error "Selected downgrade grant witness requires non-RT and both ordinary rwsem PI options"
#endif

#define OBS_LIMIT (2 * HZ)

struct worker {
	struct task_struct *task;
	struct completion ready, entered, done;
	int seen, result;
	bool completed, exited;
};

struct witness_view {
	int count, writer_tree_prio, reader_tree_prio;
	unsigned int live, observed, controller_slot, reader_slot;
	bool controller_owner, writer_owner, writer_top, writer_only, reader_second;
	bool tree_empty, gate_empty, fifo_empty, fifo_reader, grants_empty;
	bool slots_valid, bank_empty;
};

enum phase { WRITER_QUEUED, BOTH_QUEUED, OVERLAP, CONTROLLER_ONLY };

static struct rw_semaphore subject;
static struct proj63_rwsem_reader_bank bank;
static struct worker reader, writer;
static DECLARE_COMPLETION(reader_release);
static bool enabled;
static int payload;

static int __init select_witness(char *arg)
{
	enabled = arg && !strcmp(arg, "1");
	return 1;
}
__setup("proj63.selected_downgrade_grant=", select_witness);

static bool selected_list_empty(const struct list_head *head)
{
	/* The selected dynamic initializer sets both links to the head. */
	return head->next == head && head->prev == head;
}

static bool fifo_has_only_reader(const struct list_head *head)
{
	const struct proj63_queued_reader *q;

	if (!reader.task || !head->next || head->next == head ||
	    head->next != head->prev)
		return false;
	q = list_entry(head->next, struct proj63_queued_reader, entry);
	return q->entry.next == head && q->entry.prev == head &&
	       q->task == reader.task && !q->granted;
}

static bool gate_waiter_is(struct rb_node *node, struct rt_mutex_base *gate,
			   const struct task_struct *task, int *prio)
{
	const struct rt_mutex_waiter *w;

	if (!node || !task)
		return false;
	w = rb_entry(node, struct rt_mutex_waiter, tree.entry);
	if (w->task != task || w->lock != gate)
		return false;
	/* The caller holds the gate wait_lock protecting this sort key. */
	*prio = w->tree.prio;
	return *prio == DEFAULT_PRIO;
}

static struct witness_view snapshot(void)
{
	struct rt_mutex_base *gate = &subject.rwbase.rtmutex;
	struct witness_view v = { .slots_valid = true };
	struct rb_node *first, *second;
	struct task_struct *owner;
	unsigned long flags;
	int i;

	raw_spin_lock_irqsave(&gate->wait_lock, flags);
	owner = rt_mutex_owner(gate);
	first = rb_first_cached(&gate->waiters);
	second = first ? rb_next(first) : NULL;
	v.count = atomic_read(&subject.rwbase.readers);
	v.controller_owner = owner == current;
	v.writer_owner = owner == writer.task;
	v.writer_top = gate_waiter_is(first, gate, writer.task, &v.writer_tree_prio);
	v.writer_only = v.writer_top && !second;
	v.reader_second = gate_waiter_is(second, gate, reader.task, &v.reader_tree_prio) &&
			  !rb_next(second);
	v.tree_empty = !first && RB_EMPTY_ROOT(&gate->waiters.rb_root);
	v.gate_empty = !READ_ONCE(gate->owner) && v.tree_empty;
	v.fifo_empty = selected_list_empty(&bank.progress.reader_waiters);
	v.fifo_reader = fifo_has_only_reader(&bank.progress.reader_waiters);
	v.grants_empty = selected_list_empty(&bank.progress.reader_grants);

	/* Reader registration uses the same gate wait_lock -> register_lock order. */
	raw_spin_lock(&bank.register_lock);
	v.live = bank.live;
	v.observed = bank.observed;
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		struct proj63_rwsem_reader *s = &bank.slots[i];
		struct task_struct *task = READ_ONCE(s->task);
		bool retiring = smp_load_acquire(&s->retiring);

		if (!task) {
			v.slots_valid &= !s->depth && !retiring && !READ_ONCE(s->guard.owner);
			continue;
		}
		if (task == current && !v.controller_slot)
			v.controller_slot = BIT(i);
		else if (task == reader.task && !v.reader_slot)
			v.reader_slot = BIT(i);
		else
			v.slots_valid = false;
		v.slots_valid &= s->depth == 1 && !retiring &&
				 rt_mutex_owner(&s->guard) == task;
	}
	v.bank_empty = v.slots_valid && !v.controller_slot && !v.reader_slot &&
		       !v.live && !v.observed;
	raw_spin_unlock(&bank.register_lock);
	raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
	return v;
}

static bool wait_phase(enum phase phase, unsigned int leased, struct witness_view *v)
{
	unsigned long deadline = jiffies + OBS_LIMIT;

	do {
		*v = snapshot();
		if (completion_done(&writer.entered))
			return false;
		if (v->grants_empty && v->slots_valid) {
			switch (phase) {
			case WRITER_QUEUED:
				if (v->count == WRITER_BIAS && v->controller_owner &&
				    v->writer_only && v->fifo_empty && v->bank_empty)
					return true;
				break;
			case BOTH_QUEUED:
				if (v->count == WRITER_BIAS && v->controller_owner &&
				    v->writer_top && v->reader_second && v->fifo_reader &&
				    v->bank_empty && !completion_done(&reader.entered) &&
				    READ_ONCE(writer.task->policy) == SCHED_NORMAL &&
				    READ_ONCE(reader.task->policy) == SCHED_NORMAL)
					return true;
				break;
			case OVERLAP:
				if (v->count == 2 && v->writer_owner && v->tree_empty &&
				    v->fifo_empty && v->controller_slot == BIT(0) &&
				    v->live == (v->controller_slot | v->reader_slot) &&
				    v->observed == v->live)
					return true;
				break;
			case CONTROLLER_ONLY:
				if (v->count == 1 && v->writer_owner && v->tree_empty &&
				    v->fifo_empty && v->controller_slot == BIT(0) &&
				    !v->reader_slot && v->live == v->controller_slot &&
				    v->observed == leased)
					return true;
				break;
			}
		}
		usleep_range(100, 200);
	} while (time_before(jiffies, deadline));
	return false;
}

static int read_one(void *unused)
{
	int rc;

	complete(&reader.ready);
	down_read(&subject);
	WRITE_ONCE(reader.seen, READ_ONCE(payload));
	rc = READ_ONCE(reader.seen) == 51 ? 0 : -EINVAL;
	complete(&reader.entered);
	if (!wait_for_completion_timeout(&reader_release, 2 * OBS_LIMIT))
		rc = -ETIMEDOUT;
	up_read(&subject);
	WRITE_ONCE(reader.result, rc);
	kthread_complete_and_exit(&reader.done, rc);
}

static int write_next(void *unused)
{
	int rc = 0;

	complete(&writer.ready);
	down_write(&subject);
	WRITE_ONCE(writer.seen, READ_ONCE(payload));
	if (READ_ONCE(writer.seen) != 51 ||
	    atomic_read(&subject.rwbase.readers) != WRITER_BIAS ||
	    rt_mutex_owner(&subject.rwbase.rtmutex) != current)
		rc = -EINVAL;
	else
		WRITE_ONCE(payload, 52);
	complete(&writer.entered);
	up_write(&subject);
	WRITE_ONCE(writer.result, rc);
	kthread_complete_and_exit(&writer.done, rc);
}

static int create_worker(struct worker *a, int (*run)(void *), const char *name)
{
	struct task_struct *task;

	init_completion(&a->ready);
	init_completion(&a->entered);
	init_completion(&a->done);
	task = kthread_create(run, NULL, "%s", name);
	if (IS_ERR(task))
		return PTR_ERR(task);
	get_task_struct(task);
	a->task = task;
	kthread_bind(task, 1);
	return 0;
}

static int finish_worker(struct worker *a)
{
	unsigned long deadline = jiffies + OBS_LIMIT;

	if (!a->task || a->exited)
		return 0;
	if (!a->completed) {
		if (!wait_for_completion_timeout(&a->done, OBS_LIMIT))
			return -ETIMEDOUT;
		a->completed = true;
	}
	/*
	 * done follows the last fixture operation. The pinned task can then
	 * be checked for exit without an unbounded kthread_stop() wait.
	 */
	do {
		if (READ_ONCE(a->task->exit_state) & (EXIT_DEAD | EXIT_ZOMBIE)) {
			a->exited = true;
			return 0;
		}
		usleep_range(100, 200);
	} while (time_before(jiffies, deadline));
	return -ETIMEDOUT;
}

static int __init run_selected_downgrade_grant_witness(void)
{
	struct witness_view v = {};
	const char *phase = "setup";
	unsigned int leased;
	bool downgraded = false, released_reader = false;
	int rc, read_finish, write_finish;

	if (!enabled)
		return 0;
	if (!cpu_online(1)) {
		rc = -ENODEV;
		goto hold;
	}
	init_rwsem_reader_pi(&subject, &bank);
	if (subject.reader_pi != bank.slots || subject.read_progress != &bank.progress) {
		rc = -EINVAL;
		goto hold;
	}
	rc = create_worker(&writer, write_next, "p63sdg/writer");
	if (rc)
		goto hold;

	down_write(&subject);
	WRITE_ONCE(payload, 51);
	pr_info("P63SDG BEGIN\n");
	wake_up_process(writer.task);
	phase = "writer_queue";
	rc = -ETIMEDOUT;
	if (!wait_for_completion_timeout(&writer.ready, OBS_LIMIT) ||
	    !wait_phase(WRITER_QUEUED, 0, &v))
		goto release;

	phase = "reader_create";
	rc = create_worker(&reader, read_one, "p63sdg/reader");
	if (rc)
		goto release;
	wake_up_process(reader.task);
	phase = "both_queue";
	rc = -ETIMEDOUT;
	if (!wait_for_completion_timeout(&reader.ready, OBS_LIMIT) ||
	    !wait_phase(BOTH_QUEUED, 0, &v))
		goto release;
	pr_info("P63SDG QUEUED count=%d writer_top=1 reader_tree=1 reader_fifo=1 grants=0 writer_tree_prio=%d reader_tree_prio=%d\n",
		v.count, v.writer_tree_prio, v.reader_tree_prio);

	downgrade_write(&subject);
	downgraded = true;
	phase = "overlap";
	if (!wait_for_completion_timeout(&reader.entered, OBS_LIMIT) ||
	    !wait_phase(OVERLAP, 0, &v))
		goto release;
	if (READ_ONCE(reader.seen) != 51 || READ_ONCE(payload) != 51) {
		rc = -EINVAL;
		goto release;
	}
	leased = v.observed;
	pr_info("P63SDG OVERLAP count=2 writer_gate=1 writer_entered=0 controller_slot=1 reader_named=%u fifo=0 grants=0 saw=51 grant=source_inferred\n",
		(unsigned int)!!v.reader_slot);

	complete(&reader_release);
	released_reader = true;
	phase = "controller_only";
	if (finish_worker(&reader) || !wait_phase(CONTROLLER_ONLY, leased, &v))
		goto release;
	if (READ_ONCE(reader.result)) {
		rc = READ_ONCE(reader.result);
		goto release;
	}
	pr_info("P63SDG DRAIN count=1 writer_gate=1 writer_entered=0 controller_slot=1\n");
	rc = 0;

release:
	if (reader.task && !released_reader)
		complete(&reader_release);
	if (downgraded)
		up_read(&subject);
	else
		up_write(&subject);
	read_finish = finish_worker(&reader);
	write_finish = finish_worker(&writer);
	if (read_finish || write_finish) {
		phase = "exit";
		rc = -ETIMEDOUT;
	}
	if (!rc) {
		phase = "cleanup";
		v = snapshot();
		if (READ_ONCE(reader.result) || READ_ONCE(writer.result) ||
		    !reader.exited || !writer.exited || !completion_done(&writer.entered) ||
		    READ_ONCE(reader.seen) != 51 || READ_ONCE(writer.seen) != 51 ||
		    READ_ONCE(payload) != 52 || v.count != (int)READER_BIAS ||
		    !v.gate_empty || !v.fifo_empty || !v.grants_empty || !v.bank_empty)
			rc = -EINVAL;
	}
	/* Both actors and everything they can access are static even on HOLD. */
	if (reader.task)
		put_task_struct(reader.task);
	put_task_struct(writer.task);
	if (!rc) {
		pr_info("P63SDG PASS reader_saw=51 writer_saw=51 committed=52 count=%d gate_empty=1 fifo_empty=1 bank_empty=1 exited=2\n",
			v.count);
		return 0;
	}
hold:
	pr_err("P63SDG HOLD stage=%s rc=%d count=%d live=%x observed=%x\n",
	       phase, rc, v.count, v.live, v.observed);
	return rc;
}
late_initcall(run_selected_downgrade_grant_witness);
