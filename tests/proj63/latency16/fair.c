// SPDX-License-Identifier: GPL-2.0-only
/* Disposable six-CPU diagnostic guest. Select p63.fair=1 or p63.tiers=1. */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <linux/spinlock.h>
#include <uapi/linux/sched/types.h>
#ifdef CONFIG_PROJ63_RWLOCK_PI
#include <linux/proj63_thread_rwlock_reader.h>
#endif

#define FAIR_CHECK(ok) do { if (!(ok)) panic("%s FAIL line=%d", \
	tiers_enabled ? "P63TIERS" : "P63FAIR", __LINE__); } while (0)
#define FAIR_HALF_NS 1000000000ULL
#define FAIR_LEAD_NS 20000000ULL
#define FAIR_HOLD_US 8
#define FAIR_WORKERS 5

static bool fair_enabled;
static int __init fair_select(char *s)
{
	fair_enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.fair=", fair_select);

static bool tiers_enabled;
static int __init tiers_select(char *s)
{
	tiers_enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.tiers=", tiers_select);

static struct rw_semaphore fair_sem;
#ifdef CONFIG_PROJ63_RWSEM_PI
static struct proj63_rwsem_reader_bank fair_bank;
#endif
#ifdef CONFIG_PROJ63_RWLOCK_PI
static struct proj63_thread_rwlock_reader fair_lock;
#else
static rwlock_t fair_lock;
#endif
static atomic_t fair_inside = ATOMIC_INIT(0);
static DECLARE_COMPLETION(fair_go);
static u64 fair_begin, fair_end;
static bool fair_typed;

enum fair_period { FAIR_LEAD, FAIR_FIRST, FAIR_SECOND, FAIR_DRAIN, FAIR_PERIODS };
struct fair_worker {
	struct task_struct *task;
	struct completion ready, done;
	int cpu, fifo, base, final;
	bool reader;
	u64 count[FAIR_PERIODS], longest[FAIR_PERIODS];
	u64 first_try, last_got, last_drop, start_lag;
	unsigned int delayed, bad_prio;
} ____cacheline_aligned;
static struct fair_worker team[FAIR_WORKERS];

static void fair_take(bool reader)
{
	if (!fair_typed) {
		if (reader)
			down_read(&fair_sem);
		else
			down_write(&fair_sem);
		return;
	}
#ifdef CONFIG_PROJ63_RWLOCK_PI
	if (reader)
		proj63_thread_reader_read_lock(&fair_lock);
	else
		proj63_thread_reader_write_lock(&fair_lock);
#else
	if (reader)
		read_lock(&fair_lock);
	else
		write_lock(&fair_lock);
#endif
}

static void fair_drop(bool reader)
{
	if (!fair_typed) {
		if (reader)
			up_read(&fair_sem);
		else
			up_write(&fair_sem);
		return;
	}
#ifdef CONFIG_PROJ63_RWLOCK_PI
	if (reader)
		proj63_thread_reader_read_unlock(&fair_lock);
	else
		proj63_thread_reader_write_unlock(&fair_lock);
#else
	if (reader)
		read_unlock(&fair_lock);
	else
		write_unlock(&fair_lock);
#endif
}

static int fair_run(void *arg)
{
	struct fair_worker *w = arg;
	int unit = w->reader ? 1 : 100;
	u64 target, attempt;

	w->base = current->normal_prio;
	complete(&w->ready);
	if (tiers_enabled)
		wait_for_completion(&fair_go); /* CPU0 bounds readiness. */
	else
		FAIR_CHECK(wait_for_completion_timeout(&fair_go, 5 * HZ));
	target = fair_begin;
	if (w->cpu != 1 && !(tiers_enabled && w->cpu == 5))
		target -= FAIR_LEAD_NS;
	while (ktime_get_ns() < target)
		cpu_relax();
	FAIR_CHECK(raw_smp_processor_id() == w->cpu);
	w->first_try = ktime_get_ns();
	w->start_lag = w->first_try - target;
	for (attempt = w->first_try; attempt < fair_end; attempt = ktime_get_ns()) {
		u64 got, wait;
		int occupancy;
		enum fair_period bucket;

		fair_take(w->reader);
		got = ktime_get_ns();
		occupancy = atomic_add_return(unit, &fair_inside);
		FAIR_CHECK(w->reader ? occupancy > 0 && occupancy <= FAIR_WORKERS :
			   occupancy == 100);
		/* Also valid for the spin control. Never sleep while holding it. */
		udelay(FAIR_HOLD_US);
		FAIR_CHECK(atomic_sub_return(unit, &fair_inside) >= 0);
		fair_drop(w->reader);
		w->last_drop = ktime_get_ns();
		if (READ_ONCE(current->prio) != w->base)
			w->bad_prio++;
		w->last_got = got;
		wait = got - attempt;
		/* A request spanning cutoff belongs only to the drain bucket. */
		if (got >= fair_end)
			bucket = FAIR_DRAIN;
		else if (got >= fair_begin + FAIR_HALF_NS)
			bucket = FAIR_SECOND;
		else if (got >= fair_begin)
			bucket = FAIR_FIRST;
		else
			bucket = FAIR_LEAD;
		w->count[bucket]++;
		w->longest[bucket] = max(w->longest[bucket], wait);
		if (attempt < fair_begin && got >= fair_begin)
			w->delayed++;
	}
	w->final = READ_ONCE(current->prio);
	complete(&w->done);
	return 0;
}

static void fair_spawn(int i, int readers)
{
	struct fair_worker *w = &team[i];
	struct sched_param param = { .sched_priority = i ? 50 : 10 };
	struct task_struct *t;

	if (tiers_enabled && i == 4)
		param.sched_priority = 25;
	*w = (struct fair_worker) {
		.cpu = i + 1, .fifo = param.sched_priority,
		.reader = i && i <= readers,
	};
	init_completion(&w->ready);
	init_completion(&w->done);
	t = kthread_create(fair_run, w, "p63fair/%d", w->cpu);
	FAIR_CHECK(!IS_ERR(t));
	w->task = get_task_struct(t);
	kthread_bind(t, w->cpu);
	FAIR_CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
}

/* A stuck worker cannot be stopped safely while it is in an uninterruptible
 * acquisition. Save partial, non-atomic snapshots and never reuse the lock.
 */
static __noreturn void tiers_timeout(const char *name, int readers, int cpu,
				     const char *stage)
{
	int i;

	for (i = 0; i < FAIR_WORKERS; i++) {
		struct fair_worker *w = &team[i];

		pr_err("P63TIERS partial lock=%s readers=%d cpu=%d fifo=%d first=%llu second=%llu post=%llu max1_ns=%llu max2_ns=%llu post_max_ns=%llu bad_prio=%u\n",
		       name, readers, w->cpu, w->fifo, READ_ONCE(w->count[FAIR_FIRST]),
		       READ_ONCE(w->count[FAIR_SECOND]), READ_ONCE(w->count[FAIR_DRAIN]),
		       READ_ONCE(w->longest[FAIR_FIRST]), READ_ONCE(w->longest[FAIR_SECOND]),
		       READ_ONCE(w->longest[FAIR_DRAIN]), READ_ONCE(w->bad_prio));
	}
	panic("P63TIERS case lock=%s readers=%d timeout=1 cpu=%d stage=%s inside=%d",
	      name, readers, cpu, stage, atomic_read(&fair_inside));
}

static void tiers_report(const char *name, int readers, bool loaded, bool restored)
{
	struct fair_worker *a = &team[0], *b = &team[4];
	int i;

	for (i = 0; i < FAIR_WORKERS; i++) {
		struct fair_worker *w = &team[i];
		u64 peak = max(w->longest[FAIR_FIRST], w->longest[FAIR_SECOND]);
		u64 all = max(peak, max(w->longest[FAIR_LEAD], w->longest[FAIR_DRAIN]));

		FAIR_CHECK(w->count[FAIR_DRAIN] <= 1);
		pr_info("P63TIERS row lock=%s readers=%d cpu=%d op=%c fifo=%d base=%d final=%d bad_prio=%u lag_ns=%llu lead=%llu cross_start=%u first=%llu max1_ns=%llu second=%llu max2_ns=%llu post=%llu post_max_ns=%llu last_got_ns=%lld last_drop_ns=%lld max_ns=%llu all_max_ns=%llu\n",
			name, readers, w->cpu, w->reader ? 'R' : 'W', w->fifo,
			w->base, w->final, w->bad_prio, w->start_lag, w->count[FAIR_LEAD],
			w->delayed, w->count[FAIR_FIRST], w->longest[FAIR_FIRST],
			w->count[FAIR_SECOND], w->longest[FAIR_SECOND], w->count[FAIR_DRAIN],
			w->longest[FAIR_DRAIN], (s64)(w->last_got - fair_end),
			(s64)(w->last_drop - fair_end), peak, all);
	}
	pr_info("P63TIERS case lock=%s readers=%d loaded=%d low_first=%llu low_second=%llu low_post=%llu mid_first=%llu mid_second=%llu mid_post=%llu both=%d restored=%d exclusive=1 timeout=0\n",
		name, readers, loaded, a->count[FAIR_FIRST], a->count[FAIR_SECOND],
		a->count[FAIR_DRAIN], b->count[FAIR_FIRST], b->count[FAIR_SECOND],
		b->count[FAIR_DRAIN], a->count[FAIR_FIRST] && a->count[FAIR_SECOND] &&
		b->count[FAIR_FIRST] && b->count[FAIR_SECOND], restored);
}

static void fair_case(bool typed, int readers)
{
	const char *name = typed ? "typed" : "rwsem";
	struct fair_worker *low = &team[0];
	bool loaded = true, restored = true;
	int i;

	fair_typed = typed;
	reinit_completion(&fair_go);
	for (i = 0; i < FAIR_WORKERS; i++)
		fair_spawn(i, readers);
	for (i = 0; i < FAIR_WORKERS; i++) {
		if (!wait_for_completion_timeout(&team[i].ready, 5 * HZ)) {
			if (tiers_enabled)
				tiers_timeout(name, readers, i + 1, "ready");
			FAIR_CHECK(false);
		}
	}
	fair_begin = ktime_get_ns() + FAIR_LEAD_NS + 5000000ULL;
	fair_end = fair_begin + 2 * FAIR_HALF_NS;
	complete_all(&fair_go);
	for (i = 0; i < FAIR_WORKERS; i++) {
		struct fair_worker *w = &team[i];

		if (!wait_for_completion_timeout(&w->done, 10 * HZ)) {
			if (tiers_enabled)
				tiers_timeout(name, readers, w->cpu, "done");
			FAIR_CHECK(false);
		}
		FAIR_CHECK(!kthread_stop_put(w->task));
	}
	FAIR_CHECK(!atomic_read(&fair_inside));
	for (i = 0; i < FAIR_WORKERS; i++) {
		struct fair_worker *w = &team[i];

		if (i && !(tiers_enabled && i == 4) &&
		    (w->first_try >= fair_begin || !w->count[FAIR_FIRST] ||
			  !w->count[FAIR_SECOND]))
			loaded = false;
		if (w->bad_prio || w->final != w->base ||
		    (tiers_enabled && w->base != 99 - w->fifo))
			restored = false;
		if (tiers_enabled)
			continue;
		FAIR_CHECK(w->count[FAIR_DRAIN] <= 1);
		pr_info("P63FAIR row lock=%s readers=%d cpu=%d op=%c fifo=%d base=%d final=%d bad_prio=%u lag_ns=%llu lead=%llu cross_start=%u first=%llu max1_ns=%llu second=%llu max2_ns=%llu post=%llu post_max_ns=%llu last_got_ns=%lld last_drop_ns=%lld\n",
			name, readers, w->cpu, w->reader ? 'R' : 'W', w->fifo,
			w->base, w->final, w->bad_prio, w->start_lag, w->count[FAIR_LEAD],
			w->delayed, w->count[FAIR_FIRST], w->longest[FAIR_FIRST],
			w->count[FAIR_SECOND], w->longest[FAIR_SECOND], w->count[FAIR_DRAIN],
			w->longest[FAIR_DRAIN], (s64)(w->last_got - fair_end),
			(s64)(w->last_drop - fair_end));
	}
	if (tiers_enabled) {
		tiers_report(name, readers, loaded, restored);
		FAIR_CHECK(restored);
		return;
	}
	pr_info("P63FAIR case lock=%s readers=%d loaded=%d low_first=%llu low_second=%llu low_post=%llu both=%d restored=%d exclusive=1\n",
		name, readers, loaded, low->count[FAIR_FIRST], low->count[FAIR_SECOND],
		low->count[FAIR_DRAIN], !!low->count[FAIR_FIRST] && !!low->count[FAIR_SECOND],
		restored);
	FAIR_CHECK(restored);
}

static int __init fair_init(void)
{
	cpumask_t saved;
	int i;

	if (!fair_enabled && !tiers_enabled)
		return 0;
	FAIR_CHECK(!(fair_enabled && tiers_enabled));
	FAIR_CHECK(num_online_cpus() == 6);
	for (i = 0; i <= FAIR_WORKERS; i++)
		FAIR_CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	FAIR_CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
#ifdef CONFIG_PROJ63_RWSEM_PI
	init_rwsem_reader_pi(&fair_sem, &fair_bank);
#else
	init_rwsem(&fair_sem);
#endif
#ifdef CONFIG_PROJ63_RWLOCK_PI
	proj63_thread_rwlock_reader_init(&fair_lock);
#else
	rwlock_init(&fair_lock);
#endif
	if (tiers_enabled) {
		pr_info("P63TIERS BEGIN half_ns=%llu lead_ns=%llu hold_us=%d sem_pi=%d typed_pi=%d cutoff=acquire offsets=end\n",
			FAIR_HALF_NS, FAIR_LEAD_NS, FAIR_HOLD_US,
			IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI));
		for (i = 0; i < 2; i++) {
			fair_case(i, 0);
			fair_case(i, 2);
		}
		FAIR_CHECK(!set_cpus_allowed_ptr(current, &saved));
		pr_info("P63TIERS DONE\n");
		return 0;
	}
	pr_info("P63FAIR BEGIN half_ns=%llu lead_ns=%llu hold_us=%d sem_pi=%d typed_pi=%d cutoff=acquire offsets=end\n",
		FAIR_HALF_NS, FAIR_LEAD_NS, FAIR_HOLD_US,
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI));
	for (i = 0; i < 2; i++) {
		fair_case(i, 4);
		fair_case(i, 0);
		fair_case(i, 2);
	}
	FAIR_CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63FAIR DONE\n");
	return 0;
}
late_initcall(fair_init);
