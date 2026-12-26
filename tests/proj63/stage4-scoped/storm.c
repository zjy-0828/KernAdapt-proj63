// SPDX-License-Identifier: GPL-2.0
/* Common lock adapter comes from transfer.c. Each epoch cancels two of
 * three real blocked writers without waiting between the signals.
 */
#define N3 12000
static struct task_struct *observed;
static int ceiling3, count3, bad3;
static struct client3 {
	struct task_struct *task;
	struct completion request, done, quit;
	int started;
} clients[3];

void r3_writeback(struct task_struct *p, int prio);
void r3_writeback(struct task_struct *p, int prio)
{
	/* All updates on this reader and the arm/disarm use its pi_lock. */
	if (READ_ONCE(observed) == p) {
		count3++;
		bad3 += prio > ceiling3;
	}
}

static int storm_writer(void *arg)
{
	int id = (long)arg;
	struct client3 *a = &clients[id];
	struct sched_attr attr = { .size = sizeof(attr),
		.sched_policy = SCHED_FIFO, .sched_priority = 10 + id * 20 };
	int i;

	BUG_ON(sched_setattr_nocheck(current, &attr));
	allow_signal(SIGKILL);
	for (i = 1; i <= N3; i++) {
		int ret;

		wait_for_completion(&a->request);
		smp_store_release(&a->started, i);
		ret = KA_AUDIT_WRITE();
		BUG_ON(ret != -EINTR && ret != -ERESTARTSYS);
		flush_signals(current);
		complete(&a->done);
	}
	complete(&a->quit);
	return 0;
}

static void sync3(int target)
{
	unsigned long stop = jiffies + 2 * HZ;

	while (READ_ONCE(current->prio) != target) {
		BUG_ON(time_after(jiffies, stop));
		cpu_relax();
	}
}

static int __init storm_test(void)
{
	READER token = {};
	u32 random = 630324;
	int i, j, total = 0;

	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	START();
	for (i = 0; i < 3; i++) {
		struct client3 *c = clients + i;

		init_completion(&c->request);
		init_completion(&c->done);
		init_completion(&c->quit);
		c->task = kthread_create(storm_writer, (void *)(long)i, "storm3-%d", i);
		BUG_ON(IS_ERR(c->task));
		kthread_bind(c->task, i + 1);
		wake_up_process(c->task);
	}
	for (i = 1; i <= N3; i++) {
		int first, second, keep, n, bad, best = 120;

		random ^= random << 13;
		random ^= random >> 17;
		random ^= random << 5;
		first = random % 3;
		second = (first + 1 + ((random >> 8) & 1)) % 3;
		keep = 3 - first - second;
		BUG_ON(TAKE(&token));
		for (j = 0; j < 3; j++) {
			int id = (i+j) % 3;
			struct client3 *w = clients + id;
			unsigned long stop = jiffies + 2 * HZ;

			complete(&w->request);
			while (smp_load_acquire(&w->started) != i ||
			       READ_ONCE(w->task->__state) == TASK_RUNNING ||
			       READ_ONCE(w->task->on_cpu)) {
				BUG_ON(time_after(jiffies, stop));
				cpu_relax();
			}
			best = min(best, 89-20*id);
			sync3(best);
		}
		raw_spin_lock_irq(&current->pi_lock);
		ceiling3 = 89-20*keep;
		count3 = bad3 = 0;
		WRITE_ONCE(observed, current);
		raw_spin_unlock_irq(&current->pi_lock);
		BUG_ON(send_sig(SIGKILL, clients[first].task, 1));
		BUG_ON(send_sig(SIGKILL, clients[second].task, 1));
		BUG_ON(!wait_for_completion_timeout(&clients[first].done, 3 * HZ));
		BUG_ON(!wait_for_completion_timeout(&clients[second].done, 3 * HZ));
		sync3(89 - 20 * keep);
		raw_spin_lock_irq(&current->pi_lock);
		WRITE_ONCE(observed, NULL);
		n = count3;
		bad = bad3;
		raw_spin_unlock_irq(&current->pi_lock);
		BUG_ON(send_sig(SIGKILL, clients[keep].task, 1));
		BUG_ON(!wait_for_completion_timeout(&clients[keep].done, 3 * HZ));
		sync3(120);
		DROP(&token);
#ifdef R3_CHECK
		BUG_ON(subject.drain || subject.writer || !list_empty(&subject.active) ||
		       !list_empty(&subject.bids) || rt_prio(subject.bridge) ||
		       token.task || token.group || token.src.key);
#endif
		total += bad != 0;
		pr_info("STORM %d %d %d %d %d %d\n",i,first,second,keep,n,bad);
	}
	for (i = 0; i < 3; i++)
		BUG_ON(!wait_for_completion_timeout(&clients[i].quit, 3 * HZ));
	pr_info("STORM END rounds=%d dips=%d\n",N3,total);
	return 0;
}
late_initcall(storm_test);
