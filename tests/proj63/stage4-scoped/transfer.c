// SPDX-License-Identifier: GPL-2.0
/* KernAdapt, isolated PI writeback audit. No formatting or allocation under pi_lock. */
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/ktime.h>
#include <linux/sched/signal.h>
#include <uapi/linux/sched/types.h>
#include <linux/proj63_group_rwsem.h>
static struct ka_group subject;
#define START() ka_group_init(&subject)
#define READER struct ka_reader
#define TAKE(r) ka_read(&subject,r,false)
#define DROP(r) ka_read_end(&subject,r)
#define KA_AUDIT_WRITE() ka_write(&subject,true)
#define NR3 8
#define LIMIT3 16
struct actor3 {
	struct task_struct *task;
	struct completion ready, go, done;
	int priority;
	bool started;
};
static struct actor3 rd3[NR3], wr3[3];
static struct history3 {
	int count;
	int value[LIMIT3];
	u64 stamp[LIMIT3];
} history[NR3];
static bool enabled3;

void r3_writeback(struct task_struct *p, int prio);
void r3_writeback(struct task_struct *p, int prio)
{
	int i;

	if (!smp_load_acquire(&enabled3))
		return;
	for (i = 0; i < NR3; i++) {
		struct history3 *h;
		int n;

		if (READ_ONCE(rd3[i].task) != p)
			continue;
		h = history + i;
		n = h->count++;
		if (n < LIMIT3) {
			h->value[n] = prio;
			h->stamp[n] = ktime_get_ns();
		}
		break;
	}
}

static void expect3(struct completion *c)
{
	BUG_ON(!wait_for_completion_timeout(c, 3 * HZ));
}

static int actor3_fn(void *arg)
{
	struct actor3 *a = arg;
	READER token = {};

	if (a->priority) {
		struct sched_attr attr = { .size = sizeof(attr),
			.sched_policy = SCHED_FIFO, .sched_priority = a->priority };
		int ret;

		BUG_ON(sched_setattr_nocheck(current, &attr));
		allow_signal(SIGKILL);
		complete(&a->ready);
		wait_for_completion(&a->go);
		smp_store_release(&a->started, true);
		ret = KA_AUDIT_WRITE();
		BUG_ON(ret != -EINTR && ret != -ERESTARTSYS);
	} else {
		BUG_ON(TAKE(&token));
		complete(&a->ready);
		wait_for_completion(&a->go);
		DROP(&token);
		BUG_ON(current->prio != 120);
	}
	complete(&a->done);
	return 0;
}

static void launch3(struct actor3 *a, int prio)
{
	a->priority = prio;
	a->started = false;
	init_completion(&a->go);
	init_completion(&a->ready);
	init_completion(&a->done);
	a->task = kthread_create(actor3_fn, a, "r3pi-%d", prio);
	BUG_ON(IS_ERR(a->task));
	get_task_struct(a->task);
	wake_up_process(a->task);
	expect3(&a->ready);
	if (prio) {
		unsigned long stop = jiffies + 2 * HZ;

		complete(&a->go);
		while (!smp_load_acquire(&a->started) ||
		       READ_ONCE(a->task->__state) == TASK_RUNNING ||
		       READ_ONCE(a->task->on_cpu)) {
			BUG_ON(time_after(jiffies, stop));
			udelay(2);
		}
	}
}

static void await3(int goal)
{
	unsigned long stop = jiffies + 2 * HZ;
	int i;

	for (i = 0; i < NR3; i++)
		while (READ_ONCE(rd3[i].task->prio) != goal) {
			BUG_ON(time_after(jiffies, stop));
			udelay(2);
		}
}

static void cancel3(int i)
{
	BUG_ON(send_sig(SIGKILL, wr3[i].task, 1));
	expect3(&wr3[i].done);
	put_task_struct(wr3[i].task);
}

static void trial3(int rep, int mode)
{
	static const int priorities[][3] = {{1,50,0},{50,1,0},{50,50,0},{1,50,0},{70,1,50}};
	int i, j, start = mode == 4 ? 29 : 49;
	int goal = (mode == 1 || mode == 3) ? 98 : 49;
	u64 begin, done;

	launch3(wr3, priorities[mode][0]);
	await3(99 - priorities[mode][0]);
	launch3(wr3 + 1, priorities[mode][1]);
	if (mode == 4)
		launch3(wr3 + 2, 50);
	await3(start);
	memset(history, 0, sizeof(history));
	begin = ktime_get_ns();
	smp_store_release(&enabled3, true);
	cancel3(mode == 3);
	await3(goal);
	done = ktime_get_ns();
	udelay(20);
	WRITE_ONCE(enabled3, false);
	for (i = 0; i < NR3; i++) {
		struct task_struct *p = rd3[i].task;
		struct history3 *h = history + i;
		int last = start, worst = goal;
		u64 low = 0, excess = 0;

		raw_spin_lock_irq(&p->pi_lock);
		BUG_ON(p->prio != goal || h->count > LIMIT3);
		raw_spin_unlock_irq(&p->pi_lock);
		for (j = 0; j < h->count; j++) {
			last = h->value[j];
			worst = max(worst, last);
			if (last > goal && !low)
				low = h->stamp[j];
			if (last <= goal && low) {
				excess += h->stamp[j] - low;
				low = 0;
			}
		}
		BUG_ON(low || last != goal);
		pr_info("BRIDGE %d %d %d %d %d %d %d %llu %llu\n", rep, mode, i,
			start, goal, h->count, worst, excess, done - begin);
	}
	if (mode == 4) {
		cancel3(2);
		await3(98);
	}
	cancel3(mode == 3 ? 0 : 1);
	await3(120);
}

static int __init run3(void)
{
	int i,j;

	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	START();
	for (i = 0; i < NR3; i++)
		launch3(rd3 + i, 0);
	for (i = 0; i < 64; i++)
		for (j = 0; j < 5; j++)
			trial3(i, j);
	for (i = 0; i < NR3; i++) {
		complete(&rd3[i].go);
		expect3(&rd3[i].done);
		put_task_struct(rd3[i].task);
	}
	pr_info("BRIDGE PASS\n");
	return 0;
}
late_initcall(run3);
