// SPDX-License-Identifier: GPL-2.0-only
/* Boot-only fixed-work microbenchmark. All output follows all timed windows. */
#include <linux/completion.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include "proj63_reader_group.h"

#define SOLO 512
#define HANDOFF 128
#define WARM 8
#define HOLD_WORK 2048
#define MID_WORK 48000

enum lock_kind { MUTEX, RWSEM, RWLOCK, GROUP, KINDS };
enum load { SINGLE, INVERSION, LOADS };
struct sample {
	u64 wait, owner_end, mid_start, mid_end, start;
	int owner_prio;
};

static const char *const names[] = { "mutex", "rwsem", "rwlock", "group" };
static struct mutex mx;
static struct rw_semaphore sem;
static struct proj63_thread_rwlock rw;
static struct proj63_reader_group group;
static struct sample samples[KINDS][LOADS][SOLO], warm[WARM];
static u64 wall[KINDS][LOADS];
static u32 checksum[KINDS][LOADS];
static enum lock_kind kind;
static int permit;
static DECLARE_COMPLETION(low_go);
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(low_done);
static DECLARE_COMPLETION(mid_go);
static DECLARE_COMPLETION(mid_done);
static DECLARE_COMPLETION(finished);

static u32 work(u32 x, unsigned int count)
{
	while (count--) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r" (x));
	}
	return x;
}

static void enter(bool owner)
{
	int rc = 0;

	switch (kind) {
	case MUTEX: mutex_lock(&mx); break;
	case RWSEM: down_write(&sem); break;
	case RWLOCK: proj63_thread_write_lock(&rw); break;
	case GROUP:
		rc = owner ? proj63_group_read(&group) : proj63_group_write(&group, false);
		break;
	default: BUG();
	}
	BUG_ON(rc);
}

static void leave(bool owner)
{
	int rc = 0;

	switch (kind) {
	case MUTEX: mutex_unlock(&mx); break;
	case RWSEM: up_write(&sem); break;
	case RWLOCK: proj63_thread_write_unlock(&rw); break;
	case GROUP:
		rc = owner ? proj63_group_end_read(&group) : proj63_group_end_write(&group);
		break;
	default: BUG();
	}
	BUG_ON(rc);
}

static struct sample *record(int i)
{
	return i < 0 ? &warm[i + WARM] : &samples[kind][INVERSION][i];
}

static int low_thread(void *unused)
{
	int i;

	for (i = -WARM; i < HANDOFF; i++) {
		struct sample *s;
		u32 value;

		wait_for_completion(&low_go);
		s = record(i);
		enter(true);
		complete(&held);
		while (smp_load_acquire(&permit) != i + WARM + 1)
			cpu_relax();
		value = work((u32)i, HOLD_WORK);
		s->owner_prio = READ_ONCE(current->prio);
		s->owner_end = ktime_get_ns();
		leave(true);
		if (i >= 0)
			checksum[kind][INVERSION] += value;
		complete(&low_done);
	}
	return 0;
}

static int mid_thread(void *unused)
{
	int i;

	for (i = -WARM; i < HANDOFF; i++) {
		struct sample *s;
		u32 value;

		wait_for_completion(&mid_go);
		s = record(i);
		s->mid_start = ktime_get_ns();
		value = work((u32)i, MID_WORK);
		asm volatile("" :: "r"(value) : "memory");
		s->mid_end = ktime_get_ns();
		complete(&mid_done);
	}
	return 0;
}

static void launch(int (*fn)(void *), const char *name, int cpu, int fifo)
{
	struct sched_param p = { .sched_priority = fifo };
	struct task_struct *t = kthread_create(fn, NULL, "p63p-%s", name);

	BUG_ON(IS_ERR(t));
	kthread_bind(t, cpu);
	BUG_ON(sched_setscheduler_nocheck(t, SCHED_FIFO, &p));
	wake_up_process(t);
}

static int high_thread(void *unused)
{
	for (kind = MUTEX; kind < KINDS; kind++) {
		u64 window = 0, start;
		int i;

		for (i = -WARM; i < SOLO; i++) {
			u32 value;

			if (!i)
				window = ktime_get_ns();
			start = ktime_get_ns();
			enter(false);
			if (i >= 0)
				samples[kind][SINGLE][i].wait = ktime_get_ns() - start;
			value = work((u32)i, 16);
			leave(false);
			if (i >= 0)
				checksum[kind][SINGLE] += value;
		}
		wall[kind][SINGLE] = ktime_get_ns() - window;

		permit = 0;
		launch(low_thread, "low", 1, 10);
		launch(mid_thread, "mid", 1, 45);
		for (i = -WARM; i < HANDOFF; i++) {
			struct sample *s = record(i);

			if (!i)
				window = ktime_get_ns();
			complete(&low_go);
			wait_for_completion(&held);
			complete(&mid_go);
			s->start = ktime_get_ns();
			smp_store_release(&permit, i + WARM + 1);
			enter(false);
			s->wait = ktime_get_ns() - s->start;
			leave(false);
			wait_for_completion(&low_done);
			wait_for_completion(&mid_done);
		}
		wall[kind][INVERSION] = ktime_get_ns() - window;
	}
	complete(&finished);
	return 0;
}

static bool enabled;
static int __init choose(char *s)
{
	enabled = s && !strcmp(s, "1");
	return 1;
}
__setup("proj63.perf=", choose);

static int __init bench(void)
{
	int k, l, i;

	if (!enabled)
		return 0;
	BUG_ON(num_online_cpus() != 2);
	mutex_init(&mx);
	init_rwsem(&sem);
	proj63_thread_rwlock_init(&rw);
	proj63_group_init(&group);
	launch(high_thread, "high", 0, 80);
	wait_for_completion(&finished);
	pr_info("P63P cfg %d %d %d %d\n", IS_ENABLED(CONFIG_PROJ63_MUTEX_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI),
		IS_ENABLED(CONFIG_PROJ63_READER_GROUP_PI));
	for (k = 0; k < KINDS; k++)
		for (l = 0; l < LOADS; l++) {
			const char *load = l == SINGLE ? "solo" : "inversion";
			int count = l == SINGLE ? SOLO : HANDOFF;
			char line[850];
			int len = 0;

			pr_info("P63P case %s %s %d %llu %u\n", names[k], load, count,
				wall[k][l], checksum[k][l]);
			for (i = 0; i < count; i++) {
				struct sample *s = &samples[k][l][i];

				if (!(i % 8))
					len = scnprintf(line, sizeof(line), "P63P raw %s %s %d", names[k], load, i);
				if (l == SINGLE)
					len += scnprintf(line + len, sizeof(line) - len, " %llu", s->wait);
				else
					len += scnprintf(line + len, sizeof(line) - len, " %llu:%lld:%lld:%lld:%d",
						s->wait, (s64)(s->owner_end - s->start),
						(s64)(s->mid_start - s->start), (s64)(s->mid_end - s->start),
						s->owner_prio);
				if (i % 8 == 7)
					pr_info("%s\n", line);
			}
		}
	pr_info("P63P done\n");
	return 0;
}
late_initcall(bench);
