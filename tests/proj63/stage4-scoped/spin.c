// SPDX-License-Identifier: GPL-2.0
/* Guest-only stage 4 atomic context test. Coordinator CPU 0, one CPU/actor. */
static struct ka_spin sl;
static atomic_t release4;
static int spin_nr;
static bool invert;

static int spin_worker(void *arg)
{
	long i = (long)arg;
	struct ka_token token = {};
	struct guest *p = &guests[i];
	bool waiter = i == spin_nr;
	unsigned long until = jiffies + 3 * HZ;
	int before = preempt_count();

	if (waiter)
		sched_set_fifo(current);
	BUG_ON(ka_spin_take(&sl, &token, waiter ^ invert, false));
	BUG_ON(preempt_count() <= before || irqs_disabled());
	if (!waiter) {
		complete(&p->ready);
		while (!atomic_read(&release4)) {
			BUG_ON(time_after(jiffies, until));
			cpu_relax();
		}
	}
	ka_spin_drop(&sl, &token);
	BUG_ON(preempt_count() != before || irqs_disabled());
	BUG_ON(current->prio != (waiter ? 49 : 120));
	complete(&p->done);
	return 0;
}

static void spin_round(int nr, bool reverse)
{
	struct ka_token token = {};
	int i, boosted, tries = 0;

	spin_nr = nr;
	invert = reverse;
	atomic_set(&release4, 0);
	for (i = 0; i <= nr; i++) {
		struct guest *p = &guests[i];

		init_completion(&p->ready);
		init_completion(&p->done);
		p->task = kthread_create(spin_worker, (void *)(long)i, "spin4-%d", i);
		BUG_ON(IS_ERR(p->task));
		kthread_bind(p->task, i + 1);
	}
	for (i = 0; i < nr; i++) {
		wake_up_process(guests[i].task);
		expect_event(&guests[i].ready);
	}
	BUG_ON(ka_spin_take(&sl, &token, true, true) != -EBUSY);
	BUG_ON(token.task || preempt_count() || irqs_disabled());
	wake_up_process(guests[nr].task);
	do {
		boosted = 0;
		for (i = 0; i < nr; i++)
			boosted += READ_ONCE(guests[i].task->prio) == 49;
		if (boosted == nr)
			break;
		udelay(10);
	} while (++tries < 10000);
	atomic_set(&release4, 1);
	for (i = 0; i <= nr; i++)
		expect_event(&guests[i].done);
	BUG_ON(boosted != nr);
	BUG_ON(ka_spin_take(&sl, &token, true, true));
	ka_spin_drop(&sl, &token);
	pr_info("SPIN reverse=%d nr=%d match=%d restored=1\n", reverse, nr, boosted);
}

static int __init run_spin(void)
{
	int nr;

	if (test4 != 2)
		return 0;
	BUG_ON(num_online_cpus() < 10);
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	ka_spin_init(&sl);
	for (nr = 1; nr <= 8; nr *= 2)
		spin_round(nr, false);
	spin_round(1, true);
	pr_info("SPIN PASS\n");
	return 0;
}
late_initcall(run_spin);
