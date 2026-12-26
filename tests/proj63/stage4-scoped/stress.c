// SPDX-License-Identifier: GPL-2.0
/* Deterministic mixed read/write stress. Each operation is one acquisition. */
static atomic_t occupancy;
static u32 payload, mirror;
static DECLARE_COMPLETION(go4);
static bool stress_spin;

static int mix4(void *arg)
{
	long i = (long)arg;
	struct ka_token t = {};
	struct ka_reader r = {};
	u32 seed = 0x6254be31 ^ i;
	int j;

	wait_for_completion(&go4);
	for (j = 0; j < 25000; j++) {
		bool writer;
		int count;

		seed ^= seed << 13;
		seed ^= seed >> 17;
		seed ^= seed << 5;
		writer = (seed & 3) == 0;
		if (stress_spin)
			BUG_ON(ka_spin_take(&sl, &t, writer, false));
		else if (writer)
			BUG_ON(ka_write(&group4, false));
		else
			BUG_ON(ka_read(&group4, &r, false));
		count = atomic_add_return(writer ? 100 : 1, &occupancy);
		BUG_ON(writer ? count != 100 : count > 4);
		if (writer) {
			WRITE_ONCE(payload, seed);
			cpu_relax();
			WRITE_ONCE(mirror, ~seed);
		} else {
			BUG_ON(READ_ONCE(payload) != ~READ_ONCE(mirror));
		}
		atomic_sub(writer ? 100 : 1, &occupancy);
		if (stress_spin)
			ka_spin_drop(&sl, &t);
		else if (writer)
			ka_write_end(&group4);
		else
			ka_read_end(&group4, &r);
		BUG_ON(preempt_count() || irqs_disabled() || current->prio != 120);
		cond_resched();
	}
	complete(&guests[i].done);
	return 0;
}

static int __init stress4(void)
{
	int i, mode4;

	if (test4 != 7)
		return 0;
	ka_group_init(&group4);
	ka_spin_init(&sl);
	for (mode4 = 0; mode4 <= 1; mode4++) {
		stress_spin = mode4;
		reinit_completion(&go4);
		payload = 0;
		mirror = ~0U;
		for (i = 0; i < 4; i++) {
			struct guest *p = &guests[i];

			init_completion(&p->done);
			p->task = kthread_create(mix4, (void *)(long)i, "mix4-%d", i);
			BUG_ON(IS_ERR(p->task));
			kthread_bind(p->task, i + 1);
			wake_up_process(p->task);
		}
		complete_all(&go4);
		for (i = 0; i < 4; i++)
			BUG_ON(!wait_for_completion_timeout(&guests[i].done, 60 * HZ));
		BUG_ON(atomic_read(&occupancy));
		pr_info("STRESS spin=%d operations=100000 PASS\n", mode4);
	}
	return 0;
}
late_initcall(stress4);
