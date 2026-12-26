// SPDX-License-Identifier: GPL-2.0-only
/* Test-only. Pin one low-priority head and two alternating higher writers.
 * Keep both choices queued at every release through grant 16. There is no
 * time-based success criterion. The watchdog only detects stalled tests.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/proj63_spin_pi.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#define TRIALS 128
#define LIMIT 16
#define N_HIGH (LIMIT / 2 + 1)

struct participant {
	struct task_struct *task;
	struct completion launch, done;
	int id, fifo;
};
static struct participant team[3];
static struct ka_spin lock;
static int grants;
static u8 sequence[TRIALS][2 * N_HIGH + 1];

static void wait_queue(int count)
{
	u64 deadline = ktime_get_ns() + 2 * NSEC_PER_SEC;

	for (;;) {
		bool ready;

		raw_spin_lock(&lock.state);
		ready = !lock.updating && list_count_nodes(&lock.queue) == count;
		raw_spin_unlock(&lock.state);
		if (ready)
			return;
		BUG_ON(ktime_get_ns() >= deadline);
		cpu_relax();
	}
}

static int contender(void *data)
{
	struct participant *p = data;
	int t, i;

	for (t = 0; t < TRIALS; t++) {
		wait_for_completion(&p->launch);
		for (i = 0; i < (p->id ? N_HIGH : 1); i++) {
			struct ka_token token = {};
			bool write = p->id || (t & 1);
			int pos, bypasses;

			BUG_ON(raw_smp_processor_id() != p->id + 1);
			BUG_ON(ka_spin_take(&lock, &token, write, false));
			BUG_ON(preemptible() || irqs_disabled());
			/* Each possible pair of claimants conflicts. */
			pos = grants++;
			BUG_ON(pos < 0 || pos >= ARRAY_SIZE(sequence[0]));
			sequence[t][pos] = p->id;
			raw_spin_lock(&lock.state);
			bypasses = lock.bypasses;
			raw_spin_unlock(&lock.state);
			if (pos < LIMIT) {
				BUG_ON(!p->id || bypasses != pos + 1);
				wait_queue(2);
			} else if (pos == LIMIT) {
				BUG_ON(p->id || bypasses);
			} else {
				BUG_ON(!p->id || bypasses);
			}
			ka_spin_drop(&lock, &token);
			BUG_ON(!preemptible() || irqs_disabled() || token.task ||
			       token.lock || token.src.key ||
			       READ_ONCE(current->prio) != 99 - p->fifo);
		}
		complete(&p->done);
	}
	return 0;
}

static int __init spin_bypass_test(void)
{
	struct cpumask saved;
	int i, t;

	BUG_ON(num_online_cpus() != 6);
	cpumask_copy(&saved, current->cpus_ptr);
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	ka_spin_init(&lock);
	for (i = 0; i < ARRAY_SIZE(team); i++) {
		struct participant *p = &team[i];
		struct sched_param sp = { .sched_priority = i ? 60 : 10 };
		struct task_struct *k;

		p->id = i;
		p->fifo = sp.sched_priority;
		init_completion(&p->launch);
		init_completion(&p->done);
		k = kthread_create(contender, p, "bypass/%d", i);
		BUG_ON(IS_ERR(k));
		p->task = get_task_struct(k);
		kthread_bind(k, i + 1);
		BUG_ON(sched_setscheduler_nocheck(k, SCHED_FIFO, &sp));
		wake_up_process(k);
	}
	for (t = 0; t < TRIALS; t++) {
		int first = 1 + ((t >> 1) & 1);
		int order[] = { 0, first, 3 - first };
		struct ka_token owner = {};

		grants = 0;
		BUG_ON(ka_spin_take(&lock, &owner, true, false));
		for (i = 0; i < ARRAY_SIZE(order); i++) {
			complete(&team[order[i]].launch);
			wait_queue(i + 1);
		}
		ka_spin_drop(&lock, &owner);
		BUG_ON(!preemptible() || irqs_disabled());
		for (i = 0; i < ARRAY_SIZE(team); i++)
			BUG_ON(!wait_for_completion_timeout(&team[i].done, 4 * HZ));
		BUG_ON(grants != ARRAY_SIZE(sequence[0]));
		BUG_ON(lock.solo || lock.bypasses || lock.updating ||
		       !list_empty(&lock.owners) || !list_empty(&lock.queue));
		for (i = 0; i < LIMIT; i++)
			BUG_ON(sequence[t][i] != (i & 1 ? 3 - first : first));
		BUG_ON(sequence[t][LIMIT] || sequence[t][LIMIT + 1] != first ||
		       sequence[t][LIMIT + 2] != 3 - first);
	}
	for (i = 0; i < ARRAY_SIZE(team); i++)
		BUG_ON(kthread_stop_put(team[i].task));
	BUG_ON(set_cpus_allowed_ptr(current, &saved));
	for (t = 0; t < TRIALS; t++)
		pr_info("BYPASS %d %d %*phN\n", t, t & 1,
			(int)sizeof(sequence[t]), sequence[t]);
	pr_info("BYPASS PASS %d %d\n", TRIALS, LIMIT);
	return 0;
}
late_initcall(spin_bypass_test);
