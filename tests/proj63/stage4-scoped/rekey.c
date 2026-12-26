// SPDX-License-Identifier: GPL-2.0
/* Append to guest.py output. Once both writers are queued there is no
 * membership change to wake parked spinners before each rekey is seen.
 */
static int rekey_order, rekey_seq[2];
static int rekey_actor(void *arg)
{
	long id = (long)arg;
	struct ka_token tok = {};
	struct sched_attr sa = { .size = sizeof(sa), .sched_policy = SCHED_FIFO,
				.sched_priority = id ? 30 : 10 };
	int before = preempt_count();

	BUG_ON(sched_setattr_nocheck(current, &sa));
	BUG_ON(ka_spin_take(&sl, &tok, true, false));
	BUG_ON(preemptible() || irqs_disabled());
	rekey_seq[rekey_order++] = id;
	ka_spin_drop(&sl, &tok);
	BUG_ON(preempt_count() != before || irqs_disabled());
	BUG_ON(current->prio != current->normal_prio);
	complete(&guests[id].done);
	return 0;
}

static void rekey_wait(int prio)
{
	int i;

	for (i = 0; i < 100000; i++) {
		if (READ_ONCE(guests[2].task->prio) == prio)
			return;
		udelay(5);
	}
	BUG();
}

static int __init rekey_test(void)
{
	int round;

	if (test4 != 12)
		return 0;
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	ka_spin_init(&sl);
	for (round = 0; round < 128; round++) {
		struct sched_attr sa = { .size = sizeof(sa), .sched_policy = SCHED_RR };
		int i;

		rekey_order = 0;
		spin_nr = 1;
		invert = false;
		atomic_set(&release4, 0);
		for (i = 2; i >= 0; i--) {
			struct guest *p = &guests[i];
			init_completion(&p->ready);
			init_completion(&p->done);
			p->task = kthread_create(i == 2 ? spin_worker : rekey_actor,
						(void *)(long)i, "rekey%d", i);
			BUG_ON(IS_ERR(p->task));
			kthread_bind(p->task, i + 1);
			wake_up_process(p->task);
			if (i == 2)
				expect_event(&p->ready);
			else if (i == 1)
				rekey_wait(69);
			else {
				int count;
				unsigned long stop = jiffies + HZ;
				do {
					raw_spin_lock(&sl.state);
					count = list_count_nodes(&sl.queue);
					raw_spin_unlock(&sl.state);
					BUG_ON(time_after(jiffies, stop));
				} while (count != 2);
			}
		}
		for (i = 0; i < 3 + (round & 1); i++) {
			sa.sched_priority = i & 1 ? 10 : 60;
			BUG_ON(sched_setattr_nocheck(guests[0].task, &sa));
			rekey_wait(i & 1 ? 69 : 39);
		}
		atomic_set(&release4, 1);
		for (i = 0; i < 3; i++)
			expect_event(&guests[i].done);
		BUG_ON(rekey_order != 2 || rekey_seq[0] != (round & 1) ||
		       rekey_seq[1] != 1 - (round & 1));
		pr_info("REKEY %d %d %d\n", round, rekey_seq[0], rekey_seq[1]);
	}
	pr_info("REKEY PASS\n");
	return 0;
}
late_initcall(rekey_test);
