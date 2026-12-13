// SPDX-License-Identifier: GPL-2.0-only
/* Disposable measurement fixture. Only the three roles use the lock under test. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/rwsem.h>
#include <linux/timekeeping.h>
#include <uapi/linux/sched/types.h>
#include "../sched/sched.h"

static DECLARE_RWSEM(subject);
static bool high_is_reader;
static struct completion held, release_owner, writer_request, medium_running;
static struct task_struct *owner, *waiter, *medium;
static int go, started;
static u64 owner_work_start, owner_before_unlock, medium_end, request_ns, acquired_ns;
static int after_prio, after_class;
static u32 owner_check, medium_check;

enum actual_class { CLASS_OTHER, CLASS_FAIR, CLASS_EXT, CLASS_RT, CLASS_DL };

static enum actual_class read_class(struct task_struct *p)
{
	const struct sched_class *c = READ_ONCE(p->sched_class);

	if (c == &fair_sched_class)
		return CLASS_FAIR;
	if (c == &ext_sched_class)
		return CLASS_EXT;
	if (c == &rt_sched_class)
		return CLASS_RT;
	if (c == &dl_sched_class)
		return CLASS_DL;
	return CLASS_OTHER;
}

static void await_gate(struct completion *gate)
{
	if (!wait_for_completion_timeout(gate, 10 * HZ))
		panic("P63ROUTE timeout at %pS", __builtin_return_address(0));
}

static noinline u32 fixed_work(unsigned int steps)
{
	u32 v = 7;

	while (steps--) {
		v = 1664525U * v + 1013904223U;
		barrier_data(v);
	}
	return v;
}

static int low(void *unused)
{
	down_write(&subject);
	complete(&held);
	await_gate(&release_owner);
	owner_work_start = ktime_get_ns();
	owner_check = fixed_work(100000);
	owner_before_unlock = ktime_get_ns();
	up_write(&subject);
	after_prio = READ_ONCE(current->prio);
	after_class = read_class(current);
	return 0;
}

static int high(void *unused)
{
	request_ns = ktime_get_ns();
	complete(&writer_request);
	if (high_is_reader) down_read(&subject); else down_write(&subject);
	acquired_ns = ktime_get_ns();
	if (high_is_reader) up_read(&subject); else up_write(&subject);
	return 0;
}

static int middle(void *unused)
{
	u64 until = ktime_get_ns() + NSEC_PER_SEC;

	complete(&medium_running);
	while (!smp_load_acquire(&go)) {
		if (ktime_get_ns() > until)
			panic("P63ROUTE medium gate");
		cpu_relax();
	}
	medium_check = fixed_work(2000000);
	medium_end = ktime_get_ns();
	return 0;
}

static struct task_struct *actor(int (*fn)(void *), const char *name, int cpu, int fifo)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *p = kthread_create(fn, NULL, "p63route/%s", name);
	BUG_ON(IS_ERR(p));
	get_task_struct(p);
	kthread_bind(p, cpu);
	BUG_ON(sched_setscheduler_nocheck(p, fifo ? SCHED_FIFO : SCHED_NORMAL, &param));
	wake_up_process(p);
	return p;
}

static void one_trial(int n)
{
	int before_prio, before_class, waiting_prio, waiting_class, basic, active;
	u64 until, release;
	pid_t oid, hid;

	high_is_reader = !!(n & 1);
	init_completion(&held);
	init_completion(&release_owner);
	init_completion(&writer_request);
	init_completion(&medium_running);
	WRITE_ONCE(go, 0);
	medium_end = acquired_ns = owner_work_start = owner_before_unlock = 0;
	owner = actor(low, "L", 1, 0);
	await_gate(&held);
	before_prio = READ_ONCE(owner->prio);
	before_class = read_class(owner);
	basic = READ_ONCE(owner->normal_prio);
	oid = owner->pid;
	waiter = actor(high, "H", 2, 80);
	hid = waiter->pid;
	await_gate(&writer_request);
	until = ktime_get_ns() + 2ULL*NSEC_PER_SEC;
	do {
		active = !READ_ONCE(waiter->on_rq) &&
			 (READ_ONCE(waiter->__state) & TASK_UNINTERRUPTIBLE);
		if (active)
			break;
		usleep_range(20, 50);
	} while (ktime_get_ns() < until);
	BUG_ON(!active);
	waiting_prio = READ_ONCE(owner->prio);
	waiting_class = read_class(owner);
	medium = actor(middle, "M", 1, 40);
	await_gate(&medium_running);
	release = ktime_get_ns();
	complete(&release_owner);
	smp_store_release(&go, 1);
	BUG_ON(kthread_stop_put(owner));
	BUG_ON(kthread_stop_put(waiter));
	BUG_ON(kthread_stop_put(medium));
	BUG_ON(!acquired_ns || !medium_end || !owner_before_unlock);
	pr_info("P63RW_FIFO trial=%d pi=%d sem=%px mode=%d low=%d high=%d base=%d before=%d class_before=%d waiting=%d class_wait=%d after=%d class_after=%d ns_req=%llu ns_release=%llu ns_low=%llu ns_unlock=%llu ns_acquire=%llu ns_medium_end=%llu low_chk=%u med_chk=%u\n",
		n, IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), &subject, high_is_reader, oid, hid, basic, before_prio,
		before_class, waiting_prio, waiting_class, after_prio, after_class, request_ns,
		release, owner_work_start, owner_before_unlock, acquired_ns, medium_end,
		owner_check, medium_check);
}

static int route_run(const char *v, const struct kernel_param *kp)
{
	int i;

	if (!sysfs_streq(v, "1") || xchg(&started, 1))
		return -EINVAL;
	if (!cpu_online(1) || !cpu_online(2))
		return -ENODEV;
	for (i = 0; i < 8; i++)
		one_trial(i);
	pr_info("P63RW_FIFO_DONE trials=8\n");
	return 0;
}
static const struct kernel_param_ops route_ops = { .set = route_run };
module_param_cb(run, &route_ops, NULL, 0200);
