// SPDX-License-Identifier: GPL-2.0-only
/* Test-only scheduling gates, compiled exclusively in the lean diagnostic VM. */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/pid.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/task.h>
#include <linux/sched.h>
#include <linux/smp.h>

static struct proj63_thread_rwlock gate;
static struct task_struct *reader_task, *writer_task, *next_task;
static atomic_t drop, delayed, resume, release_next;
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(reader_done);
static DECLARE_COMPLETION(writer_done);
static DECLARE_COMPLETION(next_held);
static DECLARE_COMPLETION(next_done);
static int parked_case, observed_count, selected, accesses, payload;

static void spin_until(atomic_t *flag)
{
	unsigned long until = jiffies + 6 * HZ;

	while (!atomic_read_acquire(flag)) {
		BUG_ON(time_after(jiffies, until));
		cpu_relax();
	}
}

void proj63_diag_before_last(struct rwbase_rt *rwb);
void proj63_diag_after_select(struct rwbase_rt *rwb, struct task_struct *owner);

void proj63_diag_before_last(struct rwbase_rt *rwb)
{
	if (rwb != &gate.backend.rwbase || current != reader_task || !parked_case)
		return;
	atomic_set_release(&delayed, 1);
	spin_until(&resume);
}

/* Inside the real wait_lock, after the production code selected its wake recipient. */
void proj63_diag_after_select(struct rwbase_rt *rwb, struct task_struct *owner)
{
	if (rwb != &gate.backend.rwbase || current != reader_task)
		return;
	observed_count = atomic_read(&rwb->readers);
	selected = owner ? task_pid_nr(owner) : 0;
	accesses++;
}

static int reader(void *unused)
{
	proj63_thread_read_lock(&gate);
	complete(&held);
	spin_until(&drop);
	proj63_thread_read_unlock(&gate);
	complete(&reader_done);
	return 0;
}

static int first_writer(void *unused)
{
	proj63_thread_write_lock(&gate);
	payload++;
	proj63_thread_write_unlock(&gate);
	complete(&writer_done);
	return 0;
}

static int next_writer(void *unused)
{
	proj63_thread_write_lock(&gate);
	complete(&next_held);
	spin_until(&release_next);
	proj63_thread_write_unlock(&gate);
	complete(&next_done);
	return 0;
}

static struct task_struct *make_actor(int (*fn)(void *), const char *name, int cpu)
{
	struct task_struct *t = kthread_create(fn, NULL, "%s", name);

	BUG_ON(IS_ERR(t));
	get_task_struct(t);
	kthread_bind(t, cpu);
	return t;
}

static void join_event(struct completion *c)
{
	BUG_ON(!wait_for_completion_timeout(c, 6 * HZ));
}

static void one_round(int round, bool late)
{
	unsigned long until = jiffies + 6 * HZ;
	int next_tid = 0, writer_tid;

	parked_case = late;
	accesses = 0;
	selected = -1;
	reinit_completion(&held);
	reinit_completion(&reader_done);
	reinit_completion(&writer_done);
	reinit_completion(&next_held);
	reinit_completion(&next_done);
	atomic_set(&drop, 0);
	atomic_set(&delayed, 0);
	atomic_set(&resume, 0);
	atomic_set(&release_next, 0);
	reader_task = make_actor(reader, "gate-reader", 1);
	writer_task = make_actor(first_writer, "gate-first", 2);
	writer_tid = task_pid_nr(writer_task);
	wake_up_process(reader_task);
	join_event(&held);
	wake_up_process(writer_task);
	while (atomic_read(&gate.backend.rwbase.readers) != 1 ||
	       !wait_task_inactive(writer_task, TASK_UNINTERRUPTIBLE)) {
		BUG_ON(time_after(jiffies, until));
		usleep_range(100, 200);
	}
	atomic_set_release(&drop, 1);
	if (late) {
		spin_until(&delayed);
		BUG_ON(!wake_up_process(writer_task));
		join_event(&writer_done);
		next_task = make_actor(next_writer, "gate-next", 3);
		next_tid = task_pid_nr(next_task);
		wake_up_process(next_task);
		join_event(&next_held);
		atomic_set_release(&resume, 1);
	}
	join_event(&reader_done);
	if (late) {
		/* A different, live writer still owns the gate at inspection. */
		BUG_ON(selected || observed_count != WRITER_BIAS);
		atomic_set_release(&release_next, 1);
		join_event(&next_done);
		BUG_ON(kthread_stop_put(next_task));
	} else {
		join_event(&writer_done);
		BUG_ON(selected != writer_tid || observed_count);
	}
	BUG_ON(accesses != 1 || payload != round);
	pr_info("P63_STALE round=%d late=%d writer=%d next=%d count=%d selected=%d payload=%d\n",
		round, late, writer_tid, next_tid, observed_count, selected, payload);
	BUG_ON(kthread_stop_put(reader_task));
	BUG_ON(kthread_stop_put(writer_task));
}

static int __init run_diag(void)
{
	int i;

	BUG_ON(num_online_cpus() != 4);
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	proj63_thread_rwlock_init(&gate);
	for (i = 1; i <= 16; i++)
		one_round(i, !(i & 1));
	pr_info("P63_STALE done ordinary=8 delayed=8\n");
	return 0;
}
late_initcall(run_diag);
