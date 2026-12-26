// SPDX-License-Identifier: GPL-2.0
/* Linux 6.18 test-only graph. Controller owns the lifetime of all nodes.
 * M = ordinary mutex, G = registered group, T = sleepable thread lock.
 */
#include <linux/proj63_group_thread_rwlock.h>
#include <uapi/linux/sched/types.h>
#include <linux/sched/task.h>

#define DEPTH 16
struct vertex {
	struct ka_thread_rwlock tl;
	struct mutex mu;
	struct ka_reader token;
	struct completion ready, finish, done;
	struct task_struct *task;
	char type;
	int parent;
};
static struct vertex vtx[DEPTH + 2];
static struct lock_class_key keys[DEPTH];
static const char *const orders[] = {"MGT", "MTG", "GMT", "GTM", "TMG", "TGM"};
static int size4;

static int take_edge(int node)
{
	struct vertex *a = &vtx[node];

	if (a->type == 'M')
		return mutex_lock_killable(&a->mu);
	if (a->type == 'G')
		return ka_write(&a->tl.group, true);
	return ka_thread_write(&a->tl, true);
}

static void release_edge(int node)
{
	struct vertex *a = &vtx[node];

	if (a->type == 'M')
		mutex_unlock(&a->mu);
	else if (a->type == 'G')
		ka_write_end(&a->tl.group);
	else
		ka_thread_write_end(&a->tl);
}

static int graph_actor(void *arg)
{
	int i = (long)arg;
	struct vertex *a = &vtx[i];

	if (i >= size4) {
		allow_signal(SIGKILL);
		sched_set_fifo(current);
		complete(&a->ready);
		BUG_ON(take_edge(a->parent) != -EINTR);
	} else {
		if (a->type == 'M')
			mutex_lock(&a->mu);
		else if (a->type == 'G')
			BUG_ON(ka_read(&a->tl.group, &a->token, false));
		else
			BUG_ON(ka_thread_read(&a->tl, &a->token));
		complete(&a->ready);
		if (a->parent >= 0) {
			BUG_ON(take_edge(a->parent));
			release_edge(a->parent);
		} else {
			wait_for_completion(&a->finish);
		}
		if (a->type == 'M')
			mutex_unlock(&a->mu);
		else
			ka_thread_read_end(&a->tl, &a->token);
		BUG_ON(current->prio != 120);
	}
	complete(&a->done);
	return 0;
}

static void launch_vertex(int i, char type, int parent)
{
	struct vertex *a = &vtx[i];

	/* The harness only builds DAGs, including the two converging branches. */
	BUG_ON(parent >= size4 || (parent >= 0 && i < size4 && parent <= i));
	a->parent = parent;
	a->type = type;
	init_completion(&a->ready);
	init_completion(&a->finish);
	init_completion(&a->done);
	if (i < size4) {
		ka_thread_init(&a->tl);
		mutex_init(&a->mu);
		lockdep_set_class(&a->mu, &keys[i]);
	}
	a->task = kthread_run(graph_actor, (void *)(long)i, "node%d", i);
	BUG_ON(IS_ERR(a->task));
	expect_event(&a->ready);
}

static void graph_cancel(int i)
{
	BUG_ON(send_sig(SIGKILL, vtx[i].task, 1));
	expect_event(&vtx[i].done);
}

static void graph_snap(int perm, int step, bool merge)
{
	int i, j, actual[DEPTH];
	char buf[128];
	int pos = 0;

	for (j = 0; j < 1000; j++) {
		bool ok = true;

		for (i = 0; i < size4; i++) {
			int expected = (step == 0 || step == 5) ? 120 :
				       step == 3 ? 39 : 49;

			if (merge && ((step == 1 && (i == 1 || i == 3)) ||
				      (step == 4 && (i == 0 || i == 2))))
				expected = 120;
			if (merge && step == 3 && (i == 1 || i == 3))
				expected = 49;
			/* A shared drain gate is itself a dependency: node 3
			 * closes it first. Node 2 then donates through node 3.
			 */
			if (merge && vtx[4].type != 'M' && i == 3 &&
			    (step == 1 || step == 3))
				expected = step == 1 ? 49 : 39;
			actual[i] = READ_ONCE(vtx[i].task->prio);
			if (actual[i] != expected)
				ok = false;
		}
		if (ok)
			break;
		usleep_range(250, 500);
	}
	for (i = 0; i < size4; i++)
		pos += scnprintf(buf + pos, sizeof(buf) - pos, " %d", actual[i]);
	pr_info("GRAPH %d %d %d %d%s\n", perm, size4, merge, step, buf);
	BUG_ON(j == 1000);
}

static void graph_case(int perm, int d, bool merge)
{
	int i;
	struct sched_attr attr = { .size = sizeof(attr),
		.sched_policy = SCHED_RR, .sched_priority = 60 };

	size4 = d;
	for (i = d - 1; i >= 0; i--) {
		int parent = i == d - 1 ? -1 : i + 1;

		if (merge && i < 3)
			parent = i + 2;
		launch_vertex(i, orders[perm][i % 3], parent);
		if (merge && i == 3 && vtx[4].type != 'M') {
			int k;

			for (k = 0; k < 1000 && !READ_ONCE(vtx[3].task->proj63_notify); k++)
				usleep_range(100, 200);
			BUG_ON(k == 1000);
		}
	}
	graph_snap(perm, 0, merge);
	launch_vertex(d, 'D', 0);
	graph_snap(perm, 1, merge);
	launch_vertex(d + 1, 'D', merge ? 1 : 0);
	/* Wait for the second equal RT waiter to actually block. */
	for (i = 0; i < 1000 && !READ_ONCE(vtx[d+1].task->pi_blocked_on) &&
	     !READ_ONCE(vtx[d+1].task->proj63_notify); i++)
		usleep_range(100, 200);
	BUG_ON(i == 1000);
	graph_snap(perm, 2, merge);
	BUG_ON(sched_setattr_nocheck(vtx[d].task, &attr));
	graph_snap(perm, 3, merge);
	graph_cancel(d);
	graph_snap(perm, 4, merge);
	graph_cancel(d+1);
	graph_snap(perm, 5, merge);
	complete(&vtx[d-1].finish);
	for (i = 0; i < d; i++)
		expect_event(&vtx[i].done);
}

static int __init run_graph(void)
{
	int p, depth;

	if (test4 != 8)
		return 0;
	for (p = 0; p < ARRAY_SIZE(orders); p++) {
		for (depth = 1; depth <= DEPTH; depth *= 2)
			graph_case(p, depth, false);
		graph_case(p, 3, false);
		graph_case(p, 5, true);
	}
	pr_info("GRAPH PASS\n");
	return 0;
}
late_initcall(run_graph);
