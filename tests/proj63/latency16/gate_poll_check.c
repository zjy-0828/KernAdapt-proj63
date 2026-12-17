// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt #50 diagnostic. CPU0 checks real PI nodes during contention.
 * The extra poll hooks also stretch the unlocked arm window for GP_CANCEL.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <linux/sched/signal.h>
#include <uapi/linux/sched/types.h>

#if defined(CONFIG_PROJ63_MUTEX_PI) && defined(PROJ63_GUARD_ASSIST_AVAILABLE) && \
    defined(PROJ63_RWSEM_ASSIST_AVAILABLE) && !defined(CONFIG_PREEMPT_RT)
#include "rtmutex_common.h"

enum trial_id { GP_WRITE, GP_TYPED, GP_GUARD, GP_READ, GP_KILLABLE,
		GP_STATIC, GP_PLAIN, GP_PAIR, GP_CANCEL, GP_COUNT };
enum actor_id { GP_LOW, GP_HIGH, GP_EXTRA };
struct actor {
	struct task_struct *task;
	struct completion ready, start, done;
	int id, base, order;
	unsigned long nv;
};
static const int fifo[] = { 10, 80, 55 };
static const int cpus[] = { 1, 3, 4 };
static struct actor team[3];
static struct proj63_thread_rwlock_reader typed;
static struct rw_semaphore selected, plain;
static DECLARE_RWSEM_READER_PI(fixed);
static struct proj63_rwsem_reader_bank bank;
static struct rw_semaphore *subject;
static struct rt_mutex_base *watched;
static atomic_t counts[3], bad, inside, seq;
static bool enabled, entered, release_low, resume_high;
static int trial, stage;
static DECLARE_COMPLETION(unpark_low);

#define CHECK(x) do { if (!(x)) panic("P63GATE FAIL case=%d stage=%d line=%d arm=%d normal=%d skip=%d bad=%d", \
	trial, stage, __LINE__, atomic_read(&counts[0]), atomic_read(&counts[1]), \
	atomic_read(&counts[2]), atomic_read(&bad)); } while (0)

static int __init gate_select(char *arg)
{
	enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.gatecheck=", gate_select);

/* Phase 0 is outside wait_lock. Phases 1/2 hold wait_lock and pi_lock.
 * Only phase 0 may spin. Never sleep or take locks here.
 */
void p63_gate_event(struct rt_mutex_base *lock, unsigned int phase);
void p63_gate_event(struct rt_mutex_base *lock, unsigned int phase)
{
	if (lock != READ_ONCE(watched))
		return;
	if (phase > 2 || (!phase && (current != team[GP_HIGH].task ||
	    READ_ONCE(current->__state) != TASK_RUNNING)) ||
	    (phase == 2 && current != team[GP_LOW].task)) {
		atomic_set(&bad, 1);
		return;
	}
	atomic_inc(&counts[phase]);
	if (!phase && trial == GP_CANCEL) {
		u64 until = ktime_get_ns() + 650000000ULL;

		while (!smp_load_acquire(&resume_high)) {
			if (ktime_get_ns() >= until) {
				atomic_set(&bad, 1);
				return;
			}
			cpu_relax();
		}
	}
}

static void await(struct completion *c)
{
	CHECK(wait_for_completion_timeout(c, 5 * HZ));
}

static int run_actor(void *data)
{
	struct actor *a = data;
	bool reader = (trial == GP_GUARD && a->id == GP_LOW) ||
		      (trial == GP_READ && a->id == GP_HIGH);
	unsigned long flags, nv;
	bool clean;

	CHECK(raw_smp_processor_id() == cpus[a->id] && current->prio == a->base);
	if (trial == GP_CANCEL && a->id == GP_EXTRA)
		allow_signal(SIGKILL);
	complete(&a->ready);
	await(&a->start);
	nv = current->nvcsw;
	if (trial == GP_CANCEL && a->id == GP_EXTRA) {
		CHECK(down_write_killable(subject) == -EINTR);
		CHECK(fatal_signal_pending(current) && current->nvcsw > nv);
		CHECK(READ_ONCE(current->__state) == TASK_RUNNING);
		goto restored;
	}
	if (trial == GP_TYPED)
		proj63_thread_reader_write_lock(&typed);
	else if (reader)
		down_read(subject);
	else if (a->id == GP_EXTRA || (trial == GP_KILLABLE && a->id == GP_HIGH))
		CHECK(!down_write_killable(subject));
	else
		down_write(subject);
	a->nv = current->nvcsw - nv;
	CHECK(!atomic_cmpxchg(&inside, 0, a->id + 1));
	if (!reader) {
		CHECK(rt_mutex_owner(&subject->rwbase.rtmutex) == current);
		CHECK(atomic_read(&subject->rwbase.readers) == WRITER_BIAS);
	}
	a->order = atomic_inc_return(&seq);
	if (a->id == GP_LOW) {
		ktime_t limit = ktime_add_ms(ktime_get(), 750);

		smp_store_release(&entered, true);
		while (!smp_load_acquire(&release_low)) {
			CHECK(ktime_before(ktime_get(), limit));
			cpu_relax();
		}
		if (trial == GP_CANCEL)
			await(&unpark_low);
	}
	CHECK(atomic_cmpxchg(&inside, a->id + 1, 0) == a->id + 1);
	if (trial == GP_TYPED)
		proj63_thread_reader_write_unlock(&typed);
	else if (reader)
		up_read(subject);
	else
		up_write(subject);
restored:
	raw_spin_lock_irqsave(&current->pi_lock, flags);
	clean = current->prio == a->base && current->normal_prio == a->base &&
		!current->pi_blocked_on && !task_has_pi_waiters(current) && !current->pi_top_task;
	raw_spin_unlock_irqrestore(&current->pi_lock, flags);
	CHECK(clean);
	complete(&a->done);
	return 0;
}

static void prepare(int id)
{
	int priority = trial == GP_CANCEL && id == GP_EXTRA ? 90 : fifo[id];
	struct sched_param param = { .sched_priority = priority };
	struct actor *a = &team[id];
	struct task_struct *t;

	*a = (struct actor){ .id = id, .base = MAX_RT_PRIO - 1 - priority };
	init_completion(&a->ready);
	init_completion(&a->start);
	init_completion(&a->done);
	t = kthread_create(run_actor, a, "p63gate/%d", id);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, cpus[id]);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	await(&a->ready);
}

static bool edge(int id, bool pair, bool poll)
{
	struct rt_mutex_base *g = watched;
	struct task_struct *l = team[GP_LOW].task;
	struct actor *w = &team[id];
	struct rt_mutex_waiter *top;
	struct rb_node *next;
	unsigned long flags;
	bool ok = false;

	raw_spin_lock_irqsave(&g->wait_lock, flags);
	if (rt_mutex_owner(g) != l || !rt_mutex_has_waiters(g))
		goto out;
	top = rt_mutex_top_waiter(g);
	next = rb_next(&top->tree.entry);
	if (top->task != w->task || top->lock != g || top->tree.prio != w->base ||
	    READ_ONCE(w->task->pi_blocked_on) != top || top->proj63_polling != poll ||
	    !!next != pair)
		goto out;
	if (poll && (!atomic_read(&counts[0]) || READ_ONCE(w->task->__state) != TASK_RUNNING ||
		     !READ_ONCE(w->task->on_cpu)))
		goto out;
	if (pair) {
		struct rt_mutex_waiter *other = rb_entry(next, struct rt_mutex_waiter, tree.entry);
		bool cancel = trial == GP_CANCEL;
		struct actor *second = &team[cancel ? GP_HIGH : GP_EXTRA];

		if (cancel && (READ_ONCE(w->task->__state) != TASK_KILLABLE ||
			       READ_ONCE(w->task->on_cpu)))
			goto out;
		if (rb_next(next) || other->task != second->task || other->lock != g ||
		    other->tree.prio != second->base || other->proj63_polling != cancel ||
		    READ_ONCE(other->task->pi_blocked_on) != other)
			goto out;
	}
	if (trial == GP_GUARD && rt_mutex_owner(&subject->rwbase.rtmutex) != w->task)
		goto out;
	raw_spin_lock(&l->pi_lock);
	ok = task_has_pi_waiters(l) && task_top_pi_waiter(l) == top &&
	     l->pi_top_task == w->task && l->prio == w->base && top->pi_tree.prio == w->base;
	raw_spin_unlock(&l->pi_lock);
out:
	raw_spin_unlock_irqrestore(&g->wait_lock, flags);
	return ok;
}

static void contend(int id, bool pair, bool poll)
{
	ktime_t limit = ktime_add_ms(ktime_get(), 200);

	complete(&team[id].start);
	while (!edge(id, pair, poll)) {
		CHECK(ktime_before(ktime_get(), limit) && !atomic_read(&bad));
		cpu_relax();
	}
}

static void run_case(int which)
{
	bool cancel = which == GP_CANCEL;
	bool poll = cancel || which == GP_WRITE || which == GP_TYPED;
	bool pair = which == GP_PAIR;
	int i, nr = (pair || cancel) ? 3 : 2;
	ktime_t limit;

	trial = which;
	stage = 0;
	subject = which == GP_TYPED ? &typed.backend : which == GP_STATIC ? &fixed :
		  which == GP_PLAIN ? &plain : &selected;
	WRITE_ONCE(watched, which == GP_GUARD ? &bank.slots[0].guard : &subject->rwbase.rtmutex);
	entered = release_low = resume_high = false;
	atomic_set(&bad, 0);
	atomic_set(&seq, 0);
	for (i = 0; i < 3; i++)
		atomic_set(&counts[i], 0);
	for (i = 0; i < nr; i++)
		prepare(i);
	complete(&team[GP_LOW].start);
	limit = ktime_add_ms(ktime_get(), 200);
	while (!smp_load_acquire(&entered)) {
		CHECK(ktime_before(ktime_get(), limit));
		cpu_relax();
	}
	stage = 1;
	/* Establish two genuine waiters before H can arm by using a lower
	 * killable writer as the first waiter. It cannot arm on its own.
	 */
	if (pair)
		contend(GP_EXTRA, false, false);
	stage = 2;
	contend(GP_HIGH, pair, poll);
	if (cancel) {
		/* Park the owner so X can stop spinning and actually sleep. */
		smp_store_release(&release_low, true);
		contend(GP_EXTRA, true, false);
		CHECK(!send_sig(SIGKILL, team[GP_EXTRA].task, 1));
		await(&team[GP_EXTRA].done);
		CHECK(!team[GP_EXTRA].order && edge(GP_HIGH, false, true));
		CHECK(!atomic_read(&counts[1]) && !atomic_read(&counts[2]));
		CHECK(!kthread_stop_put(team[GP_EXTRA].task));
		nr = 2;
	}
	smp_store_release(&release_low, true);
	if (cancel) {
		complete(&unpark_low);
		limit = ktime_add_ms(ktime_get(), 200);
		while (!atomic_read(&counts[2])) {
			CHECK(ktime_before(ktime_get(), limit));
			cpu_relax();
		}
		smp_store_release(&resume_high, true);
	}
	stage = 3;
	for (i = 0; i < nr; i++) {
		await(&team[i].done);
		CHECK(team[i].order == i + 1);
		CHECK(!kthread_stop_put(team[i].task));
	}
	CHECK(!atomic_read(&bad) && !atomic_read(&inside) && atomic_read(&seq) == nr);
	CHECK(atomic_read(&counts[0]) == poll && atomic_read(&counts[2]) == poll);
	if (poll)
		CHECK(!team[GP_HIGH].nv && !atomic_read(&counts[1]));
	else if (which != GP_READ)
		CHECK(atomic_read(&counts[1]) == nr - 1);
	/* A granted reader can leave the PI tree before the normal mark. */
	CHECK(!rt_mutex_base_is_locked(watched) && !rt_mutex_has_waiters(watched));
	CHECK(!rt_mutex_base_is_locked(&subject->rwbase.rtmutex));
	CHECK(!rt_mutex_has_waiters(&subject->rwbase.rtmutex));
	CHECK(atomic_read(&subject->rwbase.readers) == READER_BIAS);
	WRITE_ONCE(watched, NULL);
	if (which == GP_TYPED) {
		proj63_thread_reader_write_lock(&typed);
		proj63_thread_reader_write_unlock(&typed);
	} else {
		CHECK(down_write_trylock(subject));
		up_write(subject);
	}
	pr_info("P63GATE case=%d arm=%d normal=%d skip=%d h_nv=%lu restored=1 reusable=1\n",
		trial, atomic_read(&counts[0]), atomic_read(&counts[1]),
		atomic_read(&counts[2]), team[GP_HIGH].nv);
}

static int __init gate_check_init(void)
{
	cpumask_t saved;
	int i;

	if (!enabled)
		return 0;
	CHECK(num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&selected, &bank);
	init_rwsem(&plain);
	proj63_thread_rwlock_reader_init(&typed);
	for (i = 0; i < GP_COUNT; i++)
		run_case(i);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63GATE PASS\n");
	return 0;
}
late_initcall(gate_check_init);
#endif
