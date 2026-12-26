// SPDX-License-Identifier: GPL-2.0
/* Two independently held read locks plus an ordinary PI mutex. */
#include <linux/proj63_group_thread_rwlock.h>
#include <uapi/linux/sched/types.h>

static struct ka_thread_rwlock thread4;
/* Columns: group, thread group, ordinary PI mutex. */
static const int source_levels[][3] = {
	{ 20, 50, 70 }, /* historical distinct-priority case */
	{ 50, 50, 20 }, /* equal group demands, weaker native demand */
	{ 50, 50, 70 }, /* equal group demands, stronger native demand */
	{ 50, 50, 50 }, /* all equal */
};
static const int source_perms[][3] = {
	{ 0, 1, 2 }, { 0, 2, 1 }, { 1, 0, 2 },
	{ 1, 2, 0 }, { 2, 0, 1 }, { 2, 1, 0 },
};

struct source_request {
	int id, level;
};

static int donor4(void *arg)
{
	const struct source_request *req = arg;
	int i = req->id;
	struct guest *p = &guests[i];
	struct sched_attr attr = {
		.size = sizeof(attr), .sched_policy = SCHED_FIFO,
		.sched_priority = req->level,
	};

	allow_signal(SIGKILL);
	BUG_ON(sched_setattr_nocheck(current, &attr));
	complete(&p->ready);
	if (!i)
		p->rc = ka_write(&group4, true);
	else if (i == 1)
		p->rc = ka_thread_write(&thread4, true);
	else
		p->rc = mutex_lock_killable(&downstream);
	BUG_ON(p->rc != -EINTR);
	complete(&p->done);
	return 0;
}

/* The protocol declares which request is live. Its requested priority,
 * not the implementation's tree or cached minimum, is the oracle.
 */
static int source_expected(int profile, int mask)
{
	int i, expected = 120;

	for (i = 0; i < 3; i++)
		if (mask & BIT(i))
			expected = min(expected,
				       MAX_RT_PRIO - 1 - source_levels[profile][i]);
	return expected;
}

/* Presence is a separate witness, never an input to the priority oracle.
 * This matters when registering the second equal source: ready plus an
 * already-matching effective priority does not establish registration.
 * There is exactly one native mutex waiter in this closed fixture.
 */
static int source_snapshot(int profile, int order, int withdrawal, int step,
			   int mask, struct ka_reader *a, struct ka_reader *b,
			   struct task_struct *native)
{
	int expected = source_expected(profile, mask);
	int actual, base, witness, stable = 0;
	unsigned long flags, until = jiffies + 3 * HZ;

	do {
		raw_spin_lock_irqsave(&current->pi_lock, flags);
		witness = (a->src.key ? BIT(0) : 0) | (b->src.key ? BIT(1) : 0);
		if (current->pi_top_task)
			witness |= current->pi_top_task == native ? BIT(2) : BIT(3);
		actual = current->prio;
		base = current->normal_prio;
		raw_spin_unlock_irqrestore(&current->pi_lock, flags);

		stable = witness == mask && actual == expected && base == 120 ?
			 stable + 1 : 0;
		if (stable == 4 || time_after(jiffies, until))
			break;
		usleep_range(150, 300);
	} while (true);
	pr_info("SOURCE_MATRIX %d %d %d %d %d %d %d %d\n",
		profile, order, withdrawal, step, mask, witness, base, actual);
	BUG_ON(stable != 4);
	return actual;
}

static void source_case(int profile, int order, int withdrawal,
			struct ka_reader *a, struct ka_reader *b)
{
	static const int arrivals[][3] = { { 0, 1, 2 }, { 1, 0, 2 } };
	struct source_request req[3];
	struct task_struct *native = NULL;
	int mask = 0, j, id, actual;

	BUG_ON(ka_read(&group4, a, false));
	BUG_ON(ka_read(&group4, b, false) != -EDEADLK);
	BUG_ON(ka_write(&group4, false) != -EDEADLK);
	BUG_ON(ka_thread_read(&thread4, b));
	mutex_lock(&downstream);
	source_snapshot(profile, order, withdrawal, 0, mask, a, b, native);
	for (j = 0; j < 3; j++) {
		struct guest *p;

		id = arrivals[order][j];
		p = &guests[id];
		req[id].id = id;
		req[id].level = source_levels[profile][id];
		init_completion(&p->ready);
		init_completion(&p->done);
		p->task = kthread_run(donor4, &req[id], "donor%d", id);
		BUG_ON(IS_ERR(p->task));
		if (id == 2)
			native = p->task;
		expect_event(&p->ready);
		mask |= BIT(id);
		source_snapshot(profile, order, withdrawal, 1 + j, mask, a, b, native);
	}
	for (j = 0; j < 3; j++) {
		id = source_perms[withdrawal][j];
		cancel4(id);
		if (id == 2)
			native = NULL;
		mask &= ~BIT(id);
		actual = source_snapshot(profile, order, withdrawal, 4 + j,
					 mask, a, b, native);
		/* Preserve the historical SOURCE rows for the original six cases. */
		if (!profile)
			pr_info("SOURCE order=%d step=%d mask=%d effective=%d\n",
				withdrawal, j, mask, actual);
	}
	mutex_unlock(&downstream);
	ka_thread_read_end(&thread4, b);
	ka_read_end(&group4, a);
	BUG_ON(a->src.key || a->task || a->group ||
	       b->src.key || b->task || b->group);
	/* Every object is usable again without a holder or waiter left over. */
	BUG_ON(!mutex_trylock(&downstream));
	mutex_unlock(&downstream);
	BUG_ON(!ka_try_write(&group4));
	ka_write_end(&group4);
	BUG_ON(!ka_try_write(&thread4.group));
	ka_thread_write_end(&thread4);
	source_snapshot(profile, order, withdrawal, 7, 0, a, b, native);
}

static int __init sources4(void)
{
	struct ka_reader a = {}, b = {};
	int profile, order, withdrawal;

	if (test4 != 1)
		return 0;
	ka_thread_init(&thread4);
	for (profile = 0; profile < ARRAY_SIZE(source_levels); profile++)
		for (order = 0; order < (profile ? 2 : 1); order++)
			for (withdrawal = 0; withdrawal < ARRAY_SIZE(source_perms); withdrawal++)
				source_case(profile, order, withdrawal, &a, &b);
	pr_info("SOURCE PASS\n");
	pr_info("SOURCE_MATRIX PASS\n");
	return 0;
}
late_initcall(sources4);
