// SPDX-License-Identifier: GPL-2.0-only
/* Disposable six-vCPU guest only. Independent late initcall, no boot options. */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/proj63_spin_pi.h>
#include <linux/sched/cputime.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#define SP_N 4
#define SP_LENGTH 200000000ULL
#define SP_CHECK(x) do { if (unlikely(!(x))) \
	panic("SPROG FAIL window=%d line=%d %s", sp_window, __LINE__, #x); \
} while (0)

static struct ka_spin sp_pi;
static rwlock_t sp_native;
static atomic_t sp_inside = ATOMIC_INIT(0);
static int sp_window;
static u64 sp_begin, sp_end;

struct sp_actor {
	struct task_struct *task;
	struct completion ready, go, done;
	int id, cpu, fifo, pid;
	u64 first, req, got, drop, peak_req, peak_got, sum_wait, runtime;
	u32 served, pending, restored, bursts;
} ____cacheline_aligned;
static struct sp_actor sp_team[SP_N];

static bool sp_use_pi(void)
{
	return (sp_window ^ (sp_window / 2)) & 1;
}

static void sp_context(struct sp_actor *a)
{
	SP_CHECK(!irqs_disabled() && preemptible() && !preempt_count());
	SP_CHECK(current == a->task && current->policy == SCHED_FIFO);
	SP_CHECK(raw_smp_processor_id() == a->cpu && current->rt_priority == a->fifo);
	SP_CHECK(READ_ONCE(current->prio) == 99 - a->fifo);
}

static int sp_worker(void *arg)
{
	struct sp_actor *a = arg;
	struct ka_token token = {};
	bool writer = a->id != 3;
	bool burst = sp_window / 2 == 1 && (a->id == 1 || a->id == 2);
	bool pi = sp_use_pi();
	u64 base;

	sp_context(a);
	complete(&a->ready);
	wait_for_completion(&a->go);
	while (ktime_get_ns() < sp_begin)
		cpu_relax();
	base = task_sched_runtime(current);
	for (;;) {
		u64 req = ktime_get_ns(), got, drop;

		if (req >= sp_end)
			break;
		if (pi)
			SP_CHECK(!ka_spin_take(&sp_pi, &token, writer, false));
		else if (writer)
			write_lock(&sp_native);
		else
			read_lock(&sp_native);
		got = ktime_get_ns();
		SP_CHECK(preempt_count() && !preemptible() && !irqs_disabled());
		/* One reader, so all pairs conflict. No rendezvous while held. */
		SP_CHECK(atomic_cmpxchg(&sp_inside, 0, a->id + 1) == 0);
		udelay(2);
		SP_CHECK(atomic_cmpxchg(&sp_inside, a->id + 1, 0) == a->id + 1);
		if (pi)
			ka_spin_drop(&sp_pi, &token);
		else if (writer)
			write_unlock(&sp_native);
		else
			read_unlock(&sp_native);
		drop = ktime_get_ns();
		sp_context(a);
		SP_CHECK(!token.task && !token.lock);
		SP_CHECK(req <= got && got <= drop);
		a->restored++;
		if (!a->first)
			a->first = req;
		if (!a->peak_req || got - req > a->peak_got - a->peak_req) {
			a->peak_req = req;
			a->peak_got = got;
		}
		a->sum_wait += got - req;
		a->req = req;
		a->got = got;
		a->drop = drop;
		if (got >= sp_end) {
			a->pending++;
			break;
		}
		a->served++;
		if (burst && !(a->served % 16) && drop < sp_end) {
			a->bursts++;
			usleep_range(150, 180);
		}
	}
	a->runtime = task_sched_runtime(current) - base;
	sp_context(a);
	complete(&a->done);
	return 0;
}

static void sp_one(void)
{
	int i, scene = sp_window / 2;
	u64 done;

	memset(sp_team, 0, sizeof(sp_team));
	for (i = 0; i < SP_N; i++) {
		struct sp_actor *a = &sp_team[i];
		struct sched_param param = {};

		a->id = i;
		a->cpu = 1 + (scene == 3 ? 3 - i : i);
		a->fifo = !scene ? 40 : (i == 0 ? 10 : i == 3 ? 20 : 60);
		param.sched_priority = a->fifo;
		init_completion(&a->ready);
		init_completion(&a->go);
		init_completion(&a->done);
		a->task = kthread_create(sp_worker, a, "sprog/%d", i);
		SP_CHECK(!IS_ERR(a->task));
		get_task_struct(a->task);
		a->pid = task_pid_nr(a->task);
		kthread_bind(a->task, a->cpu);
		SP_CHECK(!sched_setscheduler_nocheck(a->task, SCHED_FIFO, &param));
		wake_up_process(a->task);
		SP_CHECK(wait_for_completion_timeout(&a->ready, 3 * HZ));
	}
	sp_begin = ktime_get_ns() + 5000000ULL;
	sp_end = sp_begin + SP_LENGTH;
	for (i = 0; i < SP_N; i++)
		complete(&sp_team[i].go);
	for (i = 0; i < SP_N; i++)
		SP_CHECK(wait_for_completion_timeout(&sp_team[i].done, 3 * HZ));
	done = ktime_get_ns();
	for (i = 0; i < SP_N; i++)
		SP_CHECK(!kthread_stop_put(sp_team[i].task));
	SP_CHECK(done >= sp_end && !atomic_read(&sp_inside));
	SP_CHECK(!sp_pi.solo && !sp_pi.updating && list_empty(&sp_pi.owners) &&
		 list_empty(&sp_pi.queue) && !raw_spin_is_locked(&sp_pi.state));
	SP_CHECK(write_trylock(&sp_native));
	write_unlock(&sp_native);
	pr_info("SPROG WINDOW %d %d %d %llu %llu %llu\n",
		sp_window, scene, sp_use_pi(), sp_begin, sp_end, done);
	for (i = 0; i < SP_N; i++) {
		struct sp_actor *a = &sp_team[i];

		pr_info("SPROG ROW %d %d %d %d %d %u %u %u %u %llu %llu %llu %llu %llu %llu %llu %llu\n",
			sp_window, i, a->pid, a->cpu, a->fifo, a->served,
			a->pending, a->restored, a->bursts, a->first, a->req,
			a->got, a->drop, a->peak_req, a->peak_got, a->sum_wait,
			a->runtime);
	}
}

static int __init sp_run(void)
{
	cpumask_t saved;
	int i;

	SP_CHECK(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		SP_CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	SP_CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	ka_spin_init(&sp_pi);
	rwlock_init(&sp_native);
	pr_info("SPROG BEGIN 1 6 8 200000000\n");
	for (sp_window = 0; sp_window < 8; sp_window++) {
		if (sp_window)
			msleep(100);
		sp_one();
	}
	SP_CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("SPROG END\n");
	return 0;
}
late_initcall(sp_run);
