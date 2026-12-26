// SPDX-License-Identifier: GPL-2.0
/* Keep the cohort parked across both cancellation orders. Compare the
 * entire priority histogram with the protocol while membership is fixed.
 * The same file builds without the experimental lock for the Q check.
 */
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/delay.h>
#include <linux/completion.h>
#include <linux/sched/signal.h>
#include <linux/rwsem.h>
#include <linux/mutex.h>
#include <uapi/linux/sched/types.h>
#ifdef CONFIG_PROJ63_GROUP_PI
#include <linux/proj63_group_rwsem.h>
static struct ka_group group4;
static DEFINE_MUTEX(downstream);
#endif

#define KA_WIDTH 64
static int test4;
static int __init select_case(char *s)
{
	return !kstrtoint(s, 0, &test4);
}
__setup("stage4=", select_case);

static struct guest {
	struct task_struct *task;
	struct completion ready, done;
	int rc;
} guests[KA_WIDTH + 2];

static void expect_event(struct completion *event)
{
	BUG_ON(!wait_for_completion_timeout(event, 5 * HZ));
}

static struct rw_semaphore base_sem;
static struct proj63_rwsem_reader_bank base_bank;
static struct completion admit, arrived, release_readers, retired;
static struct task_struct *holders[KA_WIDTH];
static bool registered;

static int cohort_reader(void *arg)
{
#ifdef CONFIG_PROJ63_GROUP_PI
	struct ka_reader lease = {};
#endif
	wait_for_completion(&admit);
#ifdef CONFIG_PROJ63_GROUP_PI
	if (registered)
		BUG_ON(ka_read(&group4, &lease, false));
	else
#endif
		down_read(&base_sem);
	complete(&arrived);
	wait_for_completion(&release_readers);
#ifdef CONFIG_PROJ63_GROUP_PI
	if (registered) {
		ka_read_end(&group4, &lease);
		BUG_ON(lease.src.key || lease.task || lease.group);
	} else
#endif
		up_read(&base_sem);
	BUG_ON(current->prio != current->normal_prio);
	complete(&retired);
	return 0;
}

static int contender(void *arg)
{
	struct guest *actor = arg;
	struct sched_attr sa = {
		.size = sizeof(sa),
		.sched_policy = SCHED_FIFO,
		.sched_priority = actor == &guests[KA_WIDTH] ? 1 : 50,
	};

	allow_signal(SIGKILL);
	BUG_ON(sched_setattr_nocheck(current, &sa));
	complete(&actor->ready);
#ifdef CONFIG_PROJ63_GROUP_PI
	if (registered)
		actor->rc = ka_write(&group4, true);
	else
#endif
		actor->rc = down_write_killable(&base_sem);
	complete(&actor->done);
	return 0;
}

static void start4(int id)
{
	struct guest *actor = &guests[id];

	init_completion(&actor->ready);
	init_completion(&actor->done);
	actor->task = kthread_run(contender, actor, "ka-request/%d", id);
	BUG_ON(IS_ERR(actor->task));
	expect_event(&actor->ready);
}

static void cancel4(int id)
{
	struct guest *actor = &guests[id];

	BUG_ON(send_sig(SIGKILL, actor->task, 1));
	expect_event(&actor->done);
	BUG_ON(actor->rc != -EINTR);
#ifndef CONFIG_PROJ63_GROUP_PI
	pr_info("GAP cancel%d %d\n", 8 + id - KA_WIDTH, actor->rc);
#endif
}

/* Test all holders, including those which must remain at base priority.
 * Four consecutive complete scans also reject a fleeting transition.
 */
static void census(int width, int wave, int state)
{
	static const int target[] = { 120, 98, 49, 98, 49, 120 };
	int goal = target[state];
	int expected = goal == 120 || registered ? width : 1;
	int stable = 0, count, i, other;
#ifndef CONFIG_PROJ63_GROUP_PI
	int levels[8];

	BUG_ON(width != ARRAY_SIZE(levels));
#endif
	unsigned long until = jiffies + 3 * HZ;

	do {
		count = other = 0;
		for (i = 0; i < width; ++i) {
			int level = READ_ONCE(holders[i]->prio);

#ifndef CONFIG_PROJ63_GROUP_PI
			levels[i] = level;
#endif
			count += level == goal;
			other += level != goal && level != 120;
		}
		stable = count == expected && !other ? stable + 1 : 0;
		BUG_ON(time_after(jiffies, until));
		if (stable < 4)
			usleep_range(150, 300);
	} while (stable < 4);
#ifndef CONFIG_PROJ63_GROUP_PI
	pr_info("GAP r%d s%d %d %d %d %d %d %d %d %d\n", wave,
		min(state, 3) + (state == 5), levels[0], levels[1], levels[2],
		levels[3], levels[4], levels[5], levels[6], levels[7]);
#endif
	pr_info("CENSUS %d %d %d %d %d %d %d\n",
		registered, width, wave, state, goal, count, other);
}

static void cohort(int width, int waves)
{
	int i;

	init_completion(&admit);
	init_completion(&arrived);
	init_completion(&release_readers);
	init_completion(&retired);
	for (i = 0; i < width; ++i) {
		holders[i] = kthread_run(cohort_reader, NULL, "ka-hold/%d", i);
		BUG_ON(IS_ERR(holders[i]));
#ifndef CONFIG_PROJ63_GROUP_PI
		/* Keep slot zero reproducible for the Q-only rollback trace. */
		complete(&admit);
		expect_event(&arrived);
#endif
	}
#ifdef CONFIG_PROJ63_GROUP_PI
	complete_all(&admit);
	for (i = 0; i < width; ++i)
		expect_event(&arrived);
#endif
	for (i = 0; i < waves; ++i) {
		int first = KA_WIDTH + !(i & 1);

		census(width, i, 0);
		start4(KA_WIDTH);
		census(width, i, 1);
		start4(KA_WIDTH + 1);
		census(width, i, 2);
		cancel4(first);
		census(width, i, 3 + (i & 1));
		cancel4(first ^ 1);
		census(width, i, 5);
	}
	complete_all(&release_readers);
	for (i = 0; i < width; ++i)
		expect_event(&retired);
	if (!registered) {
		BUG_ON(!down_write_trylock(&base_sem));
		up_write(&base_sem);
	}
}

static int __init census_init(void)
{
#ifdef CONFIG_PROJ63_GROUP_PI
	int width;
#endif

	if (test4 != 1)
		return 0;
#ifdef CONFIG_PROJ63_GROUP_PI
	ka_group_init(&group4);
#endif
	init_rwsem_reader_pi(&base_sem, &base_bank);
	registered = false;
	cohort(8, 6);
#ifndef CONFIG_PROJ63_GROUP_PI
	pr_info("GAP COMPLETE\n");
#endif
#ifdef CONFIG_PROJ63_GROUP_PI
	registered = true;
	for (width = 1; width <= KA_WIDTH; width *= 2) {
		cohort(width, 2);
		BUG_ON(!ka_try_write(&group4));
		ka_write_end(&group4);
	}
#endif
	pr_info("CENSUS PASS\n");
	return 0;
}
late_initcall(census_init);
