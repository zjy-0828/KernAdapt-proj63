// SPDX-License-Identifier: GPL-2.0-only
/* Disposable x86-64 guest, built as kernel/review.c. Same-image rwsem APIs.
 * Based on tests/proj63/stage3/pressure.c. No guest parameter required.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/pid.h>
#include <linux/sched.h>
#include <linux/proj63_group_rwsem.h>
#include <linux/sched/cputime.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if !defined(CONFIG_X86_64) || !defined(CONFIG_SMP) ||     !defined(CONFIG_PROJ63_RWSEM_READER_PI) || !defined(CONFIG_PROJ63_GROUP_PI)
#error Need x86_64 SMP with both rwsem PI APIs
#endif
extern int sysctl_sched_rt_runtime, sysctl_sched_rt_period;
#define REQUIRE(x) do { if (unlikely(!(x))) panic("KAX FAIL %d %s", __LINE__, #x); } while (0)
#define NB 12
#define N 32
#define OPS 4096
static const int steps[] = {512, 4096, 32768};
static struct rw_semaphore sem;
static struct proj63_rwsem_reader_bank bank;
static struct ka_group group;
static struct ka_reader token[2];

struct actor {
	struct task_struct *task;
	struct completion go, ready, done;
	int id, fifo;
} ____cacheline_aligned;
static struct actor crew[3];

struct sample {
	u64 req, got, cpu, held[2], start[2], pre[2];
	unsigned long baseline, switches;
	u32 sum[2], witness;
};
static struct sample rows[2][ARRAY_SIZE(steps)][NB + 2][N];
static struct sample *row;
static int loops, seed;
static bool grouped;
static int gate;
static u64 solo[2][NB + 2][2], blank[NB];

static void wait_event_ok(struct completion *c)
{
	REQUIRE(wait_for_completion_timeout(c, 10 * HZ));
}

static void check_actor(struct actor *a)
{
	REQUIRE(current == a->task && raw_smp_processor_id() == a->id + 1);
	REQUIRE(cpumask_weight(current->cpus_ptr) == 1);
	REQUIRE(current->policy == SCHED_FIFO && current->rt_priority == a->fifo);
	REQUIRE(current->normal_prio == 99 - a->fifo);
	REQUIRE(READ_ONCE(current->prio) == current->normal_prio);
}

static void take(bool write, int id)
{
	if (grouped) {
		if (write)
			REQUIRE(!ka_write(&group, false));
		else
			REQUIRE(!ka_read(&group, &token[id], false));
	} else if (write)
		down_write(&sem);
	else
		down_read(&sem);
}

static void drop(bool write, int id)
{
	if (grouped) {
		if (write)
			ka_write_end(&group);
		else
			ka_read_end(&group, &token[id]);
	} else if (write)
		up_write(&sem);
	else
		up_read(&sem);
}

static int reader_fn(void *arg)
{
	struct actor *a = arg;
	int id = a->id;

	for (;;) {
		struct sample *s;
		int n, prio;
		u32 x;
		unsigned long timeout;

		wait_event_ok(&a->go);
		s = row;
		if (!s)
			return 0;
		check_actor(a);
		take(false, id);
		s->held[id] = ktime_get_ns();
		complete(&a->ready);
		timeout = jiffies + 3 * HZ;
		/* A Q guard waiter can spin while its owner runs. Requiring
		 * a voluntary switch here would delay the owner's release.
		 * Publish the first observed donation once per sample. Only
		 * the winning reader needs to have received a donation.
		 */
		while (!smp_load_acquire(&s->witness)) {
			REQUIRE(time_before(jiffies, timeout));
			if (smp_load_acquire(&gate)) {
				prio = READ_ONCE(current->prio);
				if (prio == 19)
					cmpxchg(&s->witness, 0U, ((id + 1) << 8) | prio);
			}
			cpu_relax();
		}
		x = seed + id;
		n = loops;
		s->start[id] = ktime_get_ns();
		while (n--) {
			x = x * 1664525U + 1013904223U;
			asm volatile("" : "+r" (x));
		}
		s->sum[id] = x;
		s->pre[id] = ktime_get_ns();
		drop(false, id);
		check_actor(a);
		complete(&a->done);
	}
}

/* Per-acquisition accounting avoids including peer orchestration. */
static void exchange_one(struct sample *s, int nr, int i)
{
	u64 begin, end;
	int j;

	row = s;
	seed = 2 * i + 1;
	WRITE_ONCE(gate, 0);
	for (j = 0; j < nr; j++) {
		complete(&crew[j].go);
		wait_event_ok(&crew[j].ready);
		if (grouped)
			REQUIRE(token[j].task == crew[j].task);
		else
			REQUIRE(bank.slots[j].task == crew[j].task && bank.slots[j].depth == 1);
	}
	s->baseline = READ_ONCE(current->nvcsw);
	smp_store_release(&gate, 1);
	begin = task_sched_runtime(current);
	s->req = ktime_get_ns();
	take(true, 0);
	s->got = ktime_get_ns();
	drop(true, 0);
	end = task_sched_runtime(current);
	s->switches = READ_ONCE(current->nvcsw) - s->baseline;
	REQUIRE(end >= begin && s->got > s->req);
	s->cpu = end - begin;
	check_actor(&crew[2]);
	for (j = 0; j < nr; j++) {
		wait_event_ok(&crew[j].done);
		REQUIRE(s->held[j] < s->req && s->req < s->start[j]);
		REQUIRE(s->start[j] < s->pre[j] && s->pre[j] <= s->got);
	}
	REQUIRE((s->witness & 255) == 19);
	REQUIRE((s->witness >> 8) >= 1 && (s->witness >> 8) <= nr);
}

static bool arm(int b)
{
	return b < 2 ? b == 1 : ((b - 2) & 3) == 1 || ((b - 2) & 3) == 2;
}

static int writer_fn(void *arg)
{
	int b, i, k, r;

	check_actor(arg);
	for (b = 0; b < NB; b++)
		for (i = 0; i < N; i++) {
			u64 begin = task_sched_runtime(current);
			u64 t = ktime_get_ns();

			REQUIRE(ktime_get_ns() >= t);
			blank[b] += task_sched_runtime(current) - begin;
		}
	for (r = 0; r < 2; r++)
		for (b = 0; b < NB + 2; b++) {
			u64 begin, t, end;

			grouped = arm(b);
			begin = task_sched_runtime(current);
			t = ktime_get_ns();
			for (i = 0; i < OPS; i++) {
				take(r, 0);
				drop(r, 0);
			}
			solo[r][b][0] = ktime_get_ns() - t;
			end = task_sched_runtime(current);
			REQUIRE(end > begin);
			solo[r][b][1] = end - begin;
			check_actor(arg);
		}
	for (r = 0; r < 2; r++)
		for (k = 0; k < ARRAY_SIZE(steps); k++) {
			loops = steps[k];
			for (b = 0; b < NB + 2; b++) {
				grouped = arm(b);
				for (i = 0; i < N; i++)
					exchange_one(&rows[r][k][b][i], r + 1, i);
			}
		}
	row = NULL;
	complete(&crew[0].go);
	complete(&crew[1].go);
	complete(&crew[2].done);
	return 0;
}

static int __init run_extra(void)
{
	int b, i, k, r;

	REQUIRE(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		REQUIRE(cpu_online(i));
	init_rwsem_reader_pi(&sem, &bank);
	ka_group_init(&group);
	pr_info("KAX BEGIN 2 %d %d %d %d %d\n", NB, N, OPS,
		READ_ONCE(sysctl_sched_rt_runtime), READ_ONCE(sysctl_sched_rt_period));
	for (i = 0; i < 3; i++) {
		struct actor *a = &crew[i];
		struct sched_param p = { .sched_priority = i == 2 ? 80 : 10 + 5 * i };
		struct task_struct *t = kthread_create(i == 2 ? writer_fn : reader_fn,
						       a, "kax/%d", i);

		REQUIRE(!IS_ERR(t));
		a->task = get_task_struct(t);
		a->id = i;
		a->fifo = p.sched_priority;
		init_completion(&a->go);
		init_completion(&a->ready);
		init_completion(&a->done);
		kthread_bind(t, i + 1);
		REQUIRE(!sched_setscheduler_nocheck(t, SCHED_FIFO, &p));
		pr_info("KAX ROLE %d %d %d %d\n", i, task_pid_nr(t), i + 1, a->fifo);
	}
	for (i = 0; i < 3; i++)
		wake_up_process(crew[i].task);
	wait_event_ok(&crew[2].done);
	for (i = 0; i < 3; i++)
		REQUIRE(!kthread_stop_put(crew[i].task));
	REQUIRE(!rwsem_is_locked(&sem) && ka_try_write(&group));
	ka_write_end(&group);
	for (i = 0; i < 2; i++)
		REQUIRE(!token[i].task && !bank.slots[i].task && !bank.slots[i].depth);
	for (b = 0; b < NB; b++)
		pr_info("KAX BASE %d %llu\n", b, blank[b]);
	for (r = 0; r < 2; r++)
		for (b = 0; b < NB + 2; b++)
			pr_info("KAX SOLO %d %d %d %llu %llu\n",
				r, b, arm(b), solo[r][b][0], solo[r][b][1]);
	for (r = 0; r < 2; r++)
		for (k = 0; k < ARRAY_SIZE(steps); k++)
			for (b = 0; b < NB + 2; b++)
				for (i = 0; i < N; i++) {
					struct sample *s = &rows[r][k][b][i];

					pr_info("KAX X %d %d %d %d %d %llu %llu %llu %lu %u %u %llu %llu %llu %u %llu %llu %llu %u\n",
						r + 1, steps[k], b, arm(b), i, s->req, s->got,
						s->cpu, s->switches, (s->witness >> 8) - 1,
						s->witness & 255, s->held[0], s->start[0],
						s->pre[0], s->sum[0], s->held[1], s->start[1],
						s->pre[1], s->sum[1]);
				}
	pr_info("KAX PASS\n");
	return 0;
}
late_initcall(run_extra);
