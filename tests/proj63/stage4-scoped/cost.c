// SPDX-License-Identifier: GPL-2.0
/* Batch averages for successful uncontended pairs, not single-op tails. */
#include <linux/init.h>
#include <linux/sched.h>
#include <linux/ktime.h>
#include <linux/spinlock.h>
#include <linux/proj63_spin_pi.h>
#define KA_LOCK ka_spin
#define KA_TOKEN ka_token
#define START(l) ka_spin_init(l)
#define TAKE ka_spin_take
#define DROP ka_spin_drop
#define ROUNDS 72
#define OPS 8192
static struct KA_LOCK cost_pi;
static rwlock_t cost_raw;
static u64 batches[ROUNDS][8];

static noinline void cost_loop(int op, struct KA_TOKEN *t)
{
	int j;

	for (j = 0; j < OPS; j++) {
		switch (op) {
		case 0:
			read_lock(&cost_raw);
			read_unlock(&cost_raw);
			break;
		case 1:
			write_lock(&cost_raw);
			write_unlock(&cost_raw);
			break;
		case 2:
			BUG_ON(!read_trylock(&cost_raw));
			read_unlock(&cost_raw);
			break;
		case 3:
			BUG_ON(!write_trylock(&cost_raw));
			write_unlock(&cost_raw);
			break;
		default:
			BUG_ON(TAKE(&cost_pi, t, op & 1, op & 2));
			DROP(&cost_pi, t);
		}
	}
}

static int __init sample_cost(void)
{
	int i, j, before;
	struct KA_TOKEN token = {};

	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	START(&cost_pi);
	rwlock_init(&cost_raw);
	before = preempt_count();
	for (i = 0; i < ROUNDS; i++) {
		for (j = 0; j < 8; j++) {
			int op = (i + 3*j) & 7;
			u64 start = ktime_get_ns();

			cost_loop(op, &token);
			batches[i][op] = ktime_get_ns() - start;
			BUG_ON(current->prio != 120 || before != preempt_count() ||
			       irqs_disabled() || token.task || token.lock);
		}
	}
	pr_info("SOLO size=%zu token=%zu count=%d\n",sizeof(cost_pi),sizeof(token),OPS);
	for (i = 0; i < ROUNDS; i++)
		for (j = 0; j < 8; j++)
			pr_info("SOLO %d %d %llu\n", i, j, batches[i][j]);
	pr_info("SOLO PASS\n");
	return 0;
}
late_initcall(sample_cost);
