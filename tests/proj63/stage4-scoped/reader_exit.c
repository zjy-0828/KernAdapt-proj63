// SPDX-License-Identifier: GPL-2.0
/*
 * Normal registered reader retirement with another reader still in the group.
 * A second independent group remains live on the retiring reader. Cover the
 * removed source being stronger, weaker and equal; then complete all actors.
 * No timing claim: observations are functional progress and source membership.
 */
struct exit_reader {
	struct ka_reader token;
	struct completion ready, release, done;
	struct task_struct *task;
	int final_prio;
};
struct exit_writer {
	struct ka_group *lock;
	struct completion ready, done;
	struct task_struct *task;
	int fifo, rc;
};
static struct ka_group exit_a, exit_b;
static struct exit_reader exit_peer;
static struct exit_writer exit_w[2];
static const int exit_levels[3][2] = {{50, 20}, {20, 50}, {50, 50}};

static int exit_reader_actor(void *arg)
{
	struct exit_reader *r = arg;

	BUG_ON(ka_read(&exit_a, &r->token, false));
	complete(&r->ready);
	wait_for_completion(&r->release);
	ka_read_end(&exit_a, &r->token);
	BUG_ON(r->token.task || r->token.group || r->token.src.key);
	r->final_prio = READ_ONCE(current->prio);
	BUG_ON(r->final_prio != current->normal_prio);
	complete(&r->done);
	return 0;
}

static int exit_writer_actor(void *arg)
{
	struct exit_writer *w = arg;
	struct sched_attr attr = {
		.size = sizeof(attr), .sched_policy = SCHED_FIFO,
		.sched_priority = w->fifo,
	};

	allow_signal(SIGKILL);
	BUG_ON(sched_setattr_nocheck(current, &attr));
	complete(&w->ready);
	w->rc = ka_write(w->lock, true);
	if (!w->rc)
		ka_write_end(w->lock);
	else
		BUG_ON(w->rc != -EINTR);
	complete(&w->done);
	return 0;
}

static void exit_launch_writer(int i, int fifo, struct ka_group *g)
{
	struct exit_writer *w = &exit_w[i];

	w->lock = g;
	w->fifo = fifo;
	init_completion(&w->ready);
	init_completion(&w->done);
	w->task = kthread_create(exit_writer_actor, w, "exit-w%d", i);
	BUG_ON(IS_ERR(w->task));
	get_task_struct(w->task);
	wake_up_process(w->task);
	expect_event(&w->ready);
}

static void exit_snapshot(int profile, int step, struct ka_reader *a,
			  struct ka_reader *b, int expected, int peer_goal,
			  int expected_mask, bool peer_retired)
{
	unsigned long flags, until = jiffies + 3 * HZ;
	int actual, peer_prio, mask, stable = 0;

	do {
		raw_spin_lock_irqsave(&current->pi_lock, flags);
		mask = (a->src.key ? 1 : 0) | (b->src.key ? 2 : 0);
		actual = current->prio;
		raw_spin_unlock_irqrestore(&current->pi_lock, flags);
		peer_prio = peer_retired ? exit_peer.final_prio :
			READ_ONCE(exit_peer.task->prio);
		stable = mask == expected_mask && actual == expected &&
			 peer_prio == peer_goal ? stable + 1 : 0;
		if (stable == 4 || time_after(jiffies, until))
			break;
		usleep_range(150, 300);
	} while (true);
	pr_info("READER_EXIT %d %d %d %d %d\n", profile, step, mask,
		actual, peer_prio);
	BUG_ON(stable != 4);
}

static void exit_run_case(int profile)
{
	struct ka_reader a = {}, b = {};
	int pa = 99 - exit_levels[profile][0], pb = 99 - exit_levels[profile][1];

	ka_group_init(&exit_a);
	ka_group_init(&exit_b);
	memset(&exit_peer, 0, sizeof(exit_peer));
	init_completion(&exit_peer.ready);
	init_completion(&exit_peer.release);
	init_completion(&exit_peer.done);
	BUG_ON(ka_read(&exit_a, &a, false));
	BUG_ON(ka_read(&exit_b, &b, false));
	exit_peer.task = kthread_create(exit_reader_actor, &exit_peer, "exit-reader");
	BUG_ON(IS_ERR(exit_peer.task));
	get_task_struct(exit_peer.task);
	wake_up_process(exit_peer.task);
	expect_event(&exit_peer.ready);
	exit_snapshot(profile, 0, &a, &b, 120, 120, 0, false);

	exit_launch_writer(0, exit_levels[profile][0], &exit_a);
	exit_snapshot(profile, 1, &a, &b, pa, pa, 1, false);
	exit_launch_writer(1, exit_levels[profile][1], &exit_b);
	exit_snapshot(profile, 2, &a, &b, min(pa, pb), pa, 3, false);

	/* The first lock still has a real holder; only our token is retired. */
	ka_read_end(&exit_a, &a);
	BUG_ON(a.task || a.group || a.src.key);
	exit_snapshot(profile, 3, &a, &b, pb, pa, 2, false);
	BUG_ON(completion_done(&exit_w[0].done) || completion_done(&exit_w[1].done));

	BUG_ON(send_sig(SIGKILL, exit_w[0].task, 1));
	expect_event(&exit_w[0].done);
	BUG_ON(exit_w[0].rc != -EINTR);
	put_task_struct(exit_w[0].task);
	exit_snapshot(profile, 4, &a, &b, pb, 120, 2, false);
	complete(&exit_peer.release);
	expect_event(&exit_peer.done);
	exit_snapshot(profile, 5, &a, &b, pb, 120, 2, true);
	put_task_struct(exit_peer.task);
	BUG_ON(!ka_try_write(&exit_a));
	ka_write_end(&exit_a);

	/* Last-reader normal release permits the remaining writer to finish. */
	BUG_ON(completion_done(&exit_w[1].done));
	ka_read_end(&exit_b, &b);
	expect_event(&exit_w[1].done);
	BUG_ON(exit_w[1].rc || b.task || b.group || b.src.key);
	put_task_struct(exit_w[1].task);
	exit_snapshot(profile, 6, &a, &b, 120, 120, 0, true);
	BUG_ON(!ka_try_write(&exit_b));
	ka_write_end(&exit_b);
}

static int __init reader_exit_init(void)
{
	int i;

	if (test4 != 14)
		return 0;
	for (i = 0; i < ARRAY_SIZE(exit_levels); i++)
		exit_run_case(i);
	pr_info("READER_EXIT PASS\n");
	return 0;
}
late_initcall(reader_exit_init);
