// SPDX-License-Identifier: GPL-2.0-only
/* Derived C only. Cancel a killable writer on the first registered reader. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include "../sched/sched.h"
#include "rtmutex_common.h"

static struct rw_semaphore sem;
static struct proj63_rwsem_reader_bank bank;
struct reader {
	struct task_struct *task;
	struct completion held, done;
	int release, before, after;
};
static struct reader readers[2];
static struct task_struct *writer;
static DECLARE_COMPLETION(writer_done);
static int writer_rc, entered, started;

static int read_fn(void *arg)
{
	struct reader *r = arg;
	unsigned long end = jiffies + 15 * HZ;

	down_read(&sem);
	r->before = READ_ONCE(current->prio);
	complete(&r->held);
	while (!smp_load_acquire(&r->release)) {
		BUG_ON(time_after(jiffies, end));
		cond_resched();
	}
	up_read(&sem);
	r->after = READ_ONCE(current->prio);
	complete(&r->done);
	return 0;
}

static int write_fn(void *unused)
{
	allow_signal(SIGKILL);
	writer_rc = down_write_killable(&sem);
	if (writer_rc == 0) {
		entered = 1;
		up_write(&sem);
	}
	flush_signals(current);
	complete(&writer_done);
	return 0;
}

static struct task_struct *start(int (*fn)(void *), void *arg, int cpu,
				 int fifo, const char *name)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *t = kthread_create(fn, arg, "%s", name);

	BUG_ON(IS_ERR(t));
	get_task_struct(t);
	kthread_bind(t, cpu);
	BUG_ON(sched_setscheduler_nocheck(t, fifo ? SCHED_FIFO : SCHED_NORMAL, &param));
	return t;
}

static struct rt_mutex_base *blocked(struct task_struct *p)
{
	unsigned long flags;
	struct rt_mutex_base *ret = NULL;
	raw_spin_lock_irqsave(&p->pi_lock, flags);
	if (p->pi_blocked_on && p->pi_blocked_on->task == p)
		ret = p->pi_blocked_on->lock;
	raw_spin_unlock_irqrestore(&p->pi_lock, flags);
	return ret;
}

static int run(const char *v, const struct kernel_param *kp)
{
	unsigned long end;
	int i, donated, restored;
	unsigned int before_ext, after_ext;
	u64 held_ns, donation_ns, signal_ns, restore_ns, release_ns;

	if (!sysfs_streq(v, "1") || current->nr_cpus_allowed != 1 ||
	    !cpumask_test_cpu(0, current->cpus_ptr) || !cpu_online(5))
		return -EINVAL;
	if (xchg(&started, 1))
		return -EBUSY;
	init_rwsem_reader_pi(&sem, &bank);
	for (i = 0; i < ARRAY_SIZE(readers); i++) {
		struct reader *r = &readers[i];
		init_completion(&r->held);
		init_completion(&r->done);
		r->task = start(read_fn, r, 1+i, 0, i ? "p63cancel/r1" : "p63cancel/r0");
		wake_up_process(r->task);
		BUG_ON(!wait_for_completion_timeout(&r->held, 5*HZ));
		BUG_ON(r->before != 120 || READ_ONCE(bank.slots[i].task) != r->task ||
		       rt_mutex_owner(&bank.slots[i].guard) != r->task);
	}
	before_ext = READ_ONCE(readers[0].task->sched_class) == &ext_sched_class;
	held_ns = ktime_get_ns();
	writer = start(write_fn, NULL, 3, 80, "p63cancel/w");
	pr_info("P63CAN_HELD sem=%px r0=%d r1=%d writer=%d guard=%px base=%d ext=%u ns=%llu\n",
		&sem, readers[0].task->pid, readers[1].task->pid, writer->pid,
		&bank.slots[0].guard, readers[0].before, before_ext, held_ns);
	wake_up_process(writer);
	end = jiffies + 5 * HZ;
	do {
		donated = READ_ONCE(readers[0].task->prio);
		if (blocked(writer) == &bank.slots[0].guard && donated == 19 &&
		    rt_mutex_owner(&sem.rwbase.rtmutex) == writer &&
		    READ_ONCE(readers[0].task->sched_class) == &rt_sched_class)
			break;
		BUG_ON(time_after(jiffies, end));
		usleep_range(100, 200);
	} while (1);
	donation_ns = ktime_get_ns();
	BUG_ON(READ_ONCE(readers[1].task->prio) != 120 || entered);
	pr_info("P63CAN_DONATED sem=%px writer=%d r0=%d priority=%d other=%d rt=1 wait_guard=%px ns=%llu\n",
		&sem, writer->pid, readers[0].task->pid, donated, READ_ONCE(readers[1].task->prio),
		blocked(writer), donation_ns);
	msleep(30);
	signal_ns = ktime_get_ns();
	BUG_ON(send_sig(SIGKILL, writer, 1));
	BUG_ON(!wait_for_completion_timeout(&writer_done, 5*HZ));
	restored = READ_ONCE(readers[0].task->prio);
	after_ext = READ_ONCE(readers[0].task->sched_class) == &ext_sched_class;
	BUG_ON(writer_rc != -EINTR || entered || blocked(writer) ||
	       restored != 120 || before_ext != after_ext ||
	       READ_ONCE(readers[1].task->prio) != 120 ||
	       rt_mutex_owner(&sem.rwbase.rtmutex));
	for (i = 0; i < ARRAY_SIZE(readers); i++)
		BUG_ON(READ_ONCE(bank.slots[i].task) != readers[i].task ||
		       rt_mutex_owner(&bank.slots[i].guard) != readers[i].task);
	restore_ns = ktime_get_ns();
	pr_info("P63CAN_CANCEL sem=%px rc=%d entered=%d restored=%d ext=%u held=2 gate_clear=1 edge_clear=1 signal_ns=%llu ns=%llu\n",
		&sem, writer_rc, entered, restored, after_ext, signal_ns, restore_ns);
	for (i = 0; i < ARRAY_SIZE(readers); i++) {
		smp_store_release(&readers[i].release, 1);
		BUG_ON(!wait_for_completion_timeout(&readers[i].done, 5*HZ));
		BUG_ON(readers[i].after != 120 || READ_ONCE(bank.slots[i].task) ||
		       rt_mutex_owner(&bank.slots[i].guard));
		BUG_ON(kthread_stop_put(readers[i].task));
	}
	BUG_ON(kthread_stop_put(writer));
	BUG_ON(rwsem_is_locked(&sem) || !list_empty(&bank.progress.reader_waiters) ||
	       !list_empty(&bank.progress.reader_grants));
	BUG_ON(!down_write_trylock(&sem));
	up_write(&sem);
	release_ns = ktime_get_ns();
	pr_info("P63CAN_DONE sem=%px drained=2 restored=2 reacquire=1 ns=%llu\n", &sem, release_ns);
	return 0;
}
static const struct kernel_param_ops ops = { .set = run };
module_param_cb(run, &ops, NULL, 0200);
