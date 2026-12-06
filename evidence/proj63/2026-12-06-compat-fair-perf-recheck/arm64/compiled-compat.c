// SPDX-License-Identifier: GPL-2.0-only
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>

static DEFINE_MUTEX(mx);
static DECLARE_RWSEM(rs);
#ifndef CONFIG_PREEMPT_RT
static struct proj63_thread_rwlock tr;
#endif
static DECLARE_COMPLETION(go);
struct worker { int id; struct completion done; struct task_struct *task; };
static struct worker workers[4];
static int guarded[3];
static atomic_t writers[3], readers[3];
static void check(bool ok) { if (!ok) panic("P63COMPAT invariant"); }

static void exercise(int id, int kind, bool write)
{
	int n;
	if (!kind)
		mutex_lock(&mx);
	else if (kind == 1) {
		if (write) down_write(&rs); else down_read(&rs);
	}
#ifndef CONFIG_PREEMPT_RT
	else {
		if (write) proj63_thread_write_lock(&tr); else proj63_thread_read_lock(&tr);
	}
#endif
	if (write) {
		check(atomic_inc_return(&writers[kind]) == 1);
		check(!atomic_read(&readers[kind]));
		n = READ_ONCE(guarded[kind]);
		udelay(2);
		WRITE_ONCE(guarded[kind], n+1);
		atomic_dec(&writers[kind]);
	} else {
		atomic_inc(&readers[kind]);
		check(!atomic_read(&writers[kind]));
		n = READ_ONCE(guarded[kind]);
		udelay(2);
		check(READ_ONCE(guarded[kind]) == n);
		atomic_dec(&readers[kind]);
	}
	if (!kind)
		mutex_unlock(&mx);
	else if (kind == 1) {
		if (write) up_write(&rs); else up_read(&rs);
	}
#ifndef CONFIG_PREEMPT_RT
	else {
		if (write) proj63_thread_write_unlock(&tr); else proj63_thread_read_unlock(&tr);
	}
#endif
}
static int run(void *arg)
{
	struct worker *w = arg;
	int i;
	wait_for_completion(&go);
	for (i=0; i<192; i++) {
		exercise(w->id, 0, true);
		exercise(w->id, 1, w->id < 2);
		if (!IS_ENABLED(CONFIG_PREEMPT_RT))
			exercise(w->id, 2, w->id < 2);
		cond_resched();
	}
	complete(&w->done);
	return 0;
}
static int __init compat(void)
{
	int i;
#ifndef CONFIG_PREEMPT_RT
	proj63_thread_rwlock_init(&tr);
#endif
	for (i=0; i<4; i++) {
		struct worker *w = &workers[i];
		w->id = i;
		init_completion(&w->done);
		w->task = kthread_create(run, w, "p63compat%d",i);
		check(!IS_ERR(w->task));
		get_task_struct(w->task);
		kthread_bind(w->task, i%num_online_cpus());
		wake_up_process(w->task);
	}
	complete_all(&go);
	for (i=0; i<4; i++) {
		check(wait_for_completion_timeout(&workers[i].done, 15*HZ));
		check(!kthread_stop_put(workers[i].task));
	}
	check(guarded[0]==768 && guarded[1]==384);
	check(guarded[2] == (IS_ENABLED(CONFIG_PREEMPT_RT) ? 0 : 384));
	check(debug_locks);
	pr_info("P63COMPAT mutex=%d rwsem=%d thread_rwlock=%d rt=%d mpi=%d spi=%d tpi=%d gpi=%d prove=%d cpus=%u readers_per_test=2 PASS\n",
		guarded[0], guarded[1], guarded[2], IS_ENABLED(CONFIG_PREEMPT_RT),
		IS_ENABLED(CONFIG_PROJ63_MUTEX_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
		IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI), IS_ENABLED(CONFIG_PROJ63_READER_GROUP_PI),
		IS_ENABLED(CONFIG_PROVE_LOCKING),num_online_cpus());
	return 0;
}
late_initcall(compat);
