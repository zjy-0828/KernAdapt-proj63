// SPDX-License-Identifier: GPL-2.0-only
/* Disposable four-CPU guest: the public try-read API can be transferred
 * by existing callers. A killable writer must wait without donating to it.
 */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

static DECLARE_RWSEM_READER_PI(sem);
static struct rw_semaphore nested;
static struct proj63_rwsem_reader_bank nested_bank;
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(attempt);
static DECLARE_COMPLETION(unwound);
static DECLARE_COMPLETION(release_reader);
static DECLARE_COMPLETION(released);
static int result;
static bool enabled;

static int __init select_test(char *arg)
{
	enabled = arg && !strcmp(arg, "1");
	return 1;
}
__setup("proj63.tryanon=", select_test);

static void gate(struct completion *c)
{
	if (!wait_for_completion_timeout(c, 5 * HZ))
		panic("P63RA timeout in %s", current->comm);
}

static int reader_fn(void *unused)
{
	BUG_ON(!down_read_trylock(&sem));
	complete(&held);
	gate(&release_reader);
	up_read(&sem);
	complete(&released);
	return 0;
}

static int writer_fn(void *unused)
{
	allow_signal(SIGKILL);
	complete(&attempt);
	result = down_write_killable(&sem);
	if (!result)
		up_write(&sem);
	flush_signals(current);
	complete(&unwound);
	return 0;
}

static struct task_struct *launch(int (*fn)(void *), int cpu, int prio)
{
	struct sched_param param = { .sched_priority = prio };
	struct task_struct *t = kthread_create(fn, NULL, "p63ra-%d", prio);

	BUG_ON(IS_ERR(t));
	get_task_struct(t);
	kthread_bind(t, cpu);
	BUG_ON(sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	return t;
}

static int __init run_tryanon(void)
{
	struct task_struct *r, *w;
	unsigned long until;
	int base, waiting, after, slots;

	if (!enabled)
		return 0;
	BUG_ON(num_online_cpus() != 4 || !sem.reader_pi);
	r = launch(reader_fn, 1, 10);
	gate(&held);
	w = launch(writer_fn, 2, 80);
	gate(&attempt);
	until = jiffies + 5 * HZ;
	while (!rwsem_is_contended(&sem) || !wait_task_inactive(w, TASK_KILLABLE)) {
		if (time_after_eq(jiffies, until))
			panic("P63RA writer did not block");
		usleep_range(100, 250);
	}
	base = READ_ONCE(r->normal_prio);
	waiting = READ_ONCE(r->prio);
	slots = !!READ_ONCE(sem.reader_pi[0].task) + !!READ_ONCE(sem.reader_pi[1].task);
	BUG_ON(base != 89 || waiting != base || slots || READ_ONCE(w->pi_blocked_on));
	BUG_ON(send_sig(SIGKILL, w, 1));
	gate(&unwound);
	after = READ_ONCE(r->prio);
	BUG_ON(result != -EINTR || after != base || down_write_trylock(&sem));
	complete(&release_reader);
	gate(&released);
	BUG_ON(!down_write_trylock(&sem));
	up_write(&sem);
	pr_info("P63RA_TRY reader=%d writer=%d base=%d waiting=%d after=%d slots=%d killable=1 rc=%d write_after=1\n",
		task_pid_nr(r), task_pid_nr(w), base, waiting, after, slots, result);
	put_task_struct(r);
	put_task_struct(w);

	/* Genuine nesting across distinct instances. Both successful public
	 * blocking reads publish their own bank while held by this task.
	 */
	init_rwsem_reader_pi(&nested, &nested_bank);
	down_read(&sem);
	down_read_nested(&nested, 1);
	BUG_ON(READ_ONCE(sem.reader_pi[0].task) != current ||
	       READ_ONCE(nested.reader_pi[0].task) != current);
	up_read(&nested);
	BUG_ON(nested.reader_pi[0].task || READ_ONCE(sem.reader_pi[0].task) != current);
	up_read(&sem);
	BUG_ON(sem.reader_pi[0].task || rwsem_is_locked(&sem) || rwsem_is_locked(&nested));
	pr_info("P63RA_DISTINCT_NESTED tracked=2 separate=1 clean=1\n");
	return 0;
}
late_initcall(run_tryanon);
