// SPDX-License-Identifier: GPL-2.0-only
/* Disposable guest only. Finite ordinary selected-bank writer progress. */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/cpumask.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/init.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/rbtree.h>
#include <linux/rwsem.h>
#include <linux/sched.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <linux/string.h>

#if !defined(CONFIG_PROJ63_RWSEM_PI) || !defined(CONFIG_PROJ63_RWSEM_READER_PI)
#error "requires the ordinary selected bank"
#endif

static struct rw_semaphore target;
static struct proj63_rwsem_reader_bank bank;
static DECLARE_COMPLETION(rgo);
static DECLARE_COMPLETION(wgo);
static atomic_t readers = ATOMIC_INIT(0), writers = ATOMIC_INIT(0);
static atomic_t bad = ATOMIC_INIT(0);
static bool abort_start, enabled;
static unsigned int selectors, payload = 41;
struct role {
	struct task_struct *p;
	struct completion ready, done;
	int cpu, nice;
	bool saw_reader, success;
	u64 returned_ns;
	u32 work;
};
static struct role actors[3];

static int __init select_test(char *v)
{
	enabled = ++selectors == 1 && !strcmp(v, "1");
	return 1;
}
__setup("proj63.writer_progress=", select_test);

static noinline u32 bounded_work(u32 x)
{
	unsigned int i;

	for (i = 0; i < (1U << 23); i++) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r"(x));
	}
	return x;
}

static int worker(void *arg)
{
	struct role *a = arg;
	unsigned int v;

	complete(&a->ready);
	wait_for_completion(a->cpu == 1 ? &rgo : &wgo);
	if (READ_ONCE(abort_start))
		goto done;
	if (raw_smp_processor_id() != a->cpu ||
	    current->policy != SCHED_NORMAL || task_nice(current) != a->nice) {
		atomic_inc(&bad);
		goto done;
	}
	if (a->cpu == 1) {
		down_read(&target);
		if (atomic_inc_return(&readers) != 1 ||
		    atomic_read(&writers) || READ_ONCE(payload) != 41)
			atomic_inc(&bad);
		a->work = bounded_work(1);
		if (atomic_read(&writers) || READ_ONCE(payload) != 41)
			atomic_inc(&bad);
		atomic_dec(&readers);
		up_read(&target);
	} else {
		a->saw_reader = atomic_read(&readers) == 1;
		down_write(&target);
		v = READ_ONCE(payload);
		if (atomic_inc_return(&writers) != 1 ||
		    atomic_read(&readers) || (v != 41 && v != 42))
			atomic_inc(&bad);
		WRITE_ONCE(payload, v + 1);
		atomic_dec(&writers);
		up_write(&target);
	}
	a->returned_ns = ktime_get_ns();
	a->success = true;
done:
	complete(&a->done);
	return 0;
}

static bool await(struct completion *c, unsigned long end)
{
	unsigned long now = jiffies;

	if (completion_done(c))
		return true;
	return time_before(now, end) && wait_for_completion_timeout(c, end - now);
}

static bool clean(void)
{
	unsigned int i;

	if (rwsem_is_locked(&target) || rwsem_is_contended(&target) ||
	    rt_mutex_base_is_locked(&target.rwbase.rtmutex) ||
	    bank.live || bank.observed || !list_empty(&bank.progress.reader_waiters) ||
	    !list_empty(&bank.progress.reader_grants))
		return false;
	for (i = 0; i < ARRAY_SIZE(bank.slots); ++i) {
		struct proj63_rwsem_reader *s = &bank.slots[i];

		if (s->task || s->depth || s->retiring ||
		    rt_mutex_base_is_locked(&s->guard) ||
		    !RB_EMPTY_ROOT(&s->guard.waiters.rb_root))
			return false;
	}
	return true;
}

static int __init progress(void)
{
	cpumask_var_t saved;
	unsigned int i, n = 0;
	unsigned long end;
	u64 open_ns = 0, cut_ns = 0;
	bool read_seen = false, good = true;

	if (!enabled) {
		if (selectors)
			pr_info("P63WP HOLD reason=selector\n");
		return 0;
	}
	if (num_online_cpus() != 4 || !cpu_online(0) || !cpu_online(1) ||
	    !cpu_online(2) || !cpu_online(3) ||
	    !alloc_cpumask_var(&saved, GFP_KERNEL))
		goto profile_hold;
	cpumask_copy(saved, current->cpus_ptr);
	if (set_cpus_allowed_ptr(current, cpumask_of(0))) {
		free_cpumask_var(saved);
		goto profile_hold;
	}
	init_rwsem_reader_pi(&target, &bank);
	for (i = 0; i < ARRAY_SIZE(actors); ++i) {
		struct role *a = &actors[i];

		a->cpu = i + 1;
		a->nice = i == 2 ? 5 : 0;
		init_completion(&a->ready);
		init_completion(&a->done);
		a->p = kthread_create(worker, a, "p63wp/%u", i + 1);
		if (IS_ERR(a->p)) {
			good = false;
			break;
		}
		get_task_struct(a->p);
		kthread_bind(a->p, a->cpu);
		set_user_nice(a->p, a->nice);
		++n;
	}
	for (i = 0; i < n; ++i)
		wake_up_process(actors[i].p);
	end = jiffies + HZ;
	for (i = 0; good && i < n; ++i)
		good = await(&actors[i].ready, end);
	if (!good)
		WRITE_ONCE(abort_start, true);
	complete_all(&rgo);
	if (good) {
		end = jiffies + HZ;
		do {
			read_seen = atomic_read(&readers) == 1;
			if (read_seen || completion_done(&actors[0].done))
				break;
			usleep_range(50, 100);
		} while (time_before(jiffies, end));
		if (!read_seen)
			WRITE_ONCE(abort_start, true);
		open_ns = ktime_get_ns();
		cut_ns = open_ns + NSEC_PER_SEC;
	}
	complete_all(&wgo);
	end = jiffies + 2 * HZ;
	for (i = 0; i < n; ++i) {
		if (!await(&actors[i].done, end)) {
			good = false;
			continue; /* Never stop or drop references to an undrained actor. */
		}
		if (kthread_stop_put(actors[i].p))
			good = false;
	}
	if (set_cpus_allowed_ptr(current, saved))
		good = false;
	free_cpumask_var(saved);
	if (!good) {
		pr_info("P63WP HOLD reason=setup_or_drain\n");
		return -EIO;
	}
	if (!read_seen || !actors[0].success || actors[0].work != 880803841U ||
	    !actors[1].success || !actors[2].success || !actors[2].saw_reader ||
	    actors[1].returned_ns < open_ns || actors[2].returned_ns < open_ns ||
	    actors[1].returned_ns >= cut_ns || actors[2].returned_ns >= cut_ns ||
	    atomic_read(&bad) || atomic_read(&readers) || atomic_read(&writers) ||
	    READ_ONCE(payload) != 43 || !clean()) {
		pr_info("P63WP HOLD reason=coverage_or_invariant low_saw_reader=%d open=%llu cut=%llu w0=%llu wlow=%llu payload=%u bad=%d\n",
			actors[2].saw_reader, open_ns, cut_ns,
			actors[1].returned_ns, actors[2].returned_ns, payload, atomic_read(&bad));
		return -EINVAL;
	}
	pr_info("P63WP END low_saw_reader=1 open=%llu cut=%llu w0=%llu wlow=%llu payload=43 clean=1\n",
		open_ns, cut_ns, actors[1].returned_ns, actors[2].returned_ns);
	return 0;
profile_hold:
	pr_info("P63WP HOLD reason=profile\n");
	return -EINVAL;
}
late_initcall(progress);
