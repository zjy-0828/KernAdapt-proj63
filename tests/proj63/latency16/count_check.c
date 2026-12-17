// SPDX-License-Identifier: GPL-2.0-only
/* Disposable #41/#42 count handoff diagnostic. Forced interleavings only.
 * The probe handshake adds ordering and cannot test weak-memory outcomes.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <linux/sched/signal.h>
#include <uapi/linux/sched/types.h>
#include "rtmutex_common.h"

#if !defined(CONFIG_SMP) || !defined(CONFIG_PROJ63_RWSEM_READER_PI) || \
    !defined(PROJ63_COUNT_WAKE_AVAILABLE) || defined(CONFIG_PREEMPT_RT)
#error "count_check needs the non-RT SMP reader bank and count wake path"
#endif

static struct rw_semaphore subject;
static struct proj63_rwsem_reader_bank bank;
static struct task_struct *low, *high;
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(low_done);
static DECLARE_COMPLETION(high_done);
static atomic_t events, fault, occupancy;
static unsigned int mode, trigger, expected;
static bool active, released;
static unsigned long sleeps;

#define CHECK(x) do { if (!(x)) panic("P63COUNT FAIL mode=%u trigger=%u line=%d fault=%d events=%x expected=%x", \
		mode, trigger, __LINE__, atomic_read(&fault), atomic_read(&events), expected); } while (0)

static int __init count_select(char *arg)
{
	if (!strcmp(arg, "1"))
		mode = 1;
	else if (!strcmp(arg, "2"))
		mode = 2;
	else if (!strcmp(arg, "3"))
		mode = 3;
	return 1;
}
__setup("p63.countcheck=", count_select);

static void note_fault(int line)
{
	atomic_cmpxchg(&fault, 0, line);
}

/* This can run with IRQs off and the gate wait_lock held. */
static void wait_phase(unsigned int phase)
{
	u64 until = ktime_get_ns() + 250000000ULL;

	while (!(atomic_read_acquire(&events) & BIT(phase))) {
		if (atomic_read(&fault))
			return;
		if (ktime_get_ns() >= until) {
			note_fault(__LINE__);
			return;
		}
		cpu_relax();
	}
}

void p63_count_event(struct rwbase_rt *rwb, unsigned int phase);
void p63_count_event(struct rwbase_rt *rwb, unsigned int phase)
{
	bool flag;
	int count, want = 1;

	if (rwb != &subject.rwbase || !READ_ONCE(active))
		return;
	if (phase > 6 || !(expected & BIT(phase)) ||
	    current != (phase < 4 ? high : low)) {
		note_fault(__LINE__);
		return;
	}
	flag = READ_ONCE(bank.progress.sleeping_for_count);
	count = atomic_read(&rwb->readers);
	if (rt_mutex_owner(&rwb->rtmutex) != high)
		note_fault(__LINE__);
	if ((phase == 2 || phase == 3 || phase == 6) && !irqs_disabled())
		note_fault(__LINE__);
	if (phase == 3 && READ_ONCE(current->__state) != TASK_UNINTERRUPTIBLE)
		note_fault(__LINE__);
	if (flag != (phase == 3 || phase == 5))
		note_fault(__LINE__);
	if (phase == 1)
		want = WRITER_BIAS;
	else if (phase >= 4 || (phase == 3 && trigger == 2))
		want = 0;
	if (count != want)
		note_fault(__LINE__);

	/* L cannot start the decrement before the designated H event.
	 * In the 41-only case L pins wait_lock until H has actually won.
	 */
	if (atomic_fetch_or(BIT(phase), &events) & BIT(phase))
		note_fault(__LINE__);
	if (phase == trigger)
		wait_phase(mode == 1 ? 6 : trigger == 3 ? 5 : 4);
	else if (phase == 6)
		wait_phase(1);
}

static int count_low(void *unused)
{
	CHECK(raw_smp_processor_id() == 1 && current->normal_prio == 89);
	CHECK(down_read_trylock(&subject));
	CHECK(!bank.slots[0].task && !bank.slots[1].task);
	CHECK(!atomic_cmpxchg(&occupancy, 0, 1));
	complete(&held);
	wait_phase(trigger);
	CHECK(atomic_cmpxchg(&occupancy, 1, 0) == 1);
	up_read(&subject);
	CHECK(current->prio == 89 && !READ_ONCE(current->pi_blocked_on));
	smp_store_release(&released, true);
	complete(&low_done);
	return 0;
}

static int count_high(void *unused)
{
	unsigned long before;
	u64 until;

	CHECK(raw_smp_processor_id() == 3 && current->normal_prio == 19);
	before = current->nvcsw;
	down_write(&subject);
	sleeps = current->nvcsw - before;
	CHECK(!sleeps && READ_ONCE(current->__state) == TASK_RUNNING);
	CHECK(!atomic_cmpxchg(&occupancy, 0, 100));
	CHECK(rt_mutex_owner(&subject.rwbase.rtmutex) == current);
	CHECK(atomic_read(&subject.rwbase.readers) == WRITER_BIAS);
	CHECK(!READ_ONCE(bank.progress.sleeping_for_count));
	until = ktime_get_ns() + 250000000ULL;
	while (!smp_load_acquire(&released)) {
		CHECK(ktime_get_ns() < until);
		cpu_relax();
	}
	CHECK(atomic_cmpxchg(&occupancy, 100, 0) == 100);
	up_write(&subject);
	CHECK(current->prio == 19 && !READ_ONCE(current->pi_blocked_on));
	complete(&high_done);
	return 0;
}

static struct task_struct *make_actor(int (*fn)(void *), int cpu, int prio)
{
	struct sched_param param = { .sched_priority = prio };
	struct task_struct *t = kthread_create(fn, NULL, "p63count/%d", cpu);

	CHECK(!IS_ERR(t));
	kthread_bind(t, cpu);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	return get_task_struct(t);
}

static void check_idle(void)
{
	int i;

	CHECK(!atomic_read(&occupancy));
	CHECK(atomic_read(&subject.rwbase.readers) == READER_BIAS);
	CHECK(!bank.progress.sleeping_for_count);
	CHECK(!rt_mutex_base_is_locked(&subject.rwbase.rtmutex));
	CHECK(!rt_mutex_has_waiters(&subject.rwbase.rtmutex));
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		CHECK(!bank.slots[i].task && !bank.slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&bank.slots[i].guard));
		CHECK(!rt_mutex_has_waiters(&bank.slots[i].guard));
	}
}

static void run_case(unsigned int at)
{
	trigger = at;
	expected = (mode & 1) ? BIT(0) : 0;
	if (!at)
		expected |= BIT(1) | (mode == 1 ? BIT(6) : BIT(4));
	else
		expected |= BIT(2) | BIT(3) | (at == 2 ? BIT(4) : BIT(5));
	atomic_set(&events, 0);
	atomic_set(&fault, 0);
	released = false;
	reinit_completion(&held);
	reinit_completion(&low_done);
	reinit_completion(&high_done);
	check_idle();
	low = make_actor(count_low, 1, 10);
	high = make_actor(count_high, 3, 80);
	WRITE_ONCE(active, true);
	wake_up_process(low);
	CHECK(wait_for_completion_timeout(&held, 5 * HZ));
	wake_up_process(high);
	CHECK(wait_for_completion_timeout(&low_done, 5 * HZ));
	CHECK(wait_for_completion_timeout(&high_done, 5 * HZ));
	CHECK(!kthread_stop_put(low));
	CHECK(!kthread_stop_put(high));
	WRITE_ONCE(active, false);
	CHECK(!atomic_read(&fault) && atomic_read(&events) == expected);
	check_idle();
	CHECK(down_write_trylock(&subject));
	up_write(&subject);
	CHECK(down_read_trylock(&subject));
	up_read(&subject);
	check_idle();
	pr_info("P63COUNT mode=%u trigger=%u events=%x writer_nv=%lu restored=1 reusable=1\n",
		mode, trigger, atomic_read(&events), sleeps);
}

static int cancel_high(void *unused)
{
	unsigned long before;

	allow_signal(SIGKILL);
	before = current->nvcsw;
	CHECK(down_write_killable(&subject) == -EINTR);
	sleeps = current->nvcsw - before;
	CHECK(sleeps && fatal_signal_pending(current));
	CHECK(READ_ONCE(current->__state) == TASK_RUNNING);
	CHECK(current->prio == 19 && current->normal_prio == 19);
	CHECK(!current->pi_blocked_on && !task_has_pi_waiters(current) && !current->pi_top_task);
	complete(&high_done);
	return 0;
}

static void cancel_parked_writer(void)
{
	struct rt_mutex_base *g = &subject.rwbase.rtmutex;
	unsigned long flags;
	u64 until;
	bool parked;

	trigger = 7;
	check_idle();
	reinit_completion(&high_done);
	high = make_actor(cancel_high, 3, 80);
	/* CPU0 holds the sole anonymous read count until cancellation returns. */
	CHECK(down_read_trylock(&subject));
	wake_up_process(high);
	until = ktime_get_ns() + 500000000ULL;
	do {
		raw_spin_lock_irqsave(&g->wait_lock, flags);
		parked = bank.progress.sleeping_for_count && rt_mutex_owner(g) == high &&
			 atomic_read(&subject.rwbase.readers) == 1 &&
			 READ_ONCE(high->__state) == TASK_KILLABLE && !READ_ONCE(high->on_cpu);
		raw_spin_unlock_irqrestore(&g->wait_lock, flags);
		CHECK(ktime_get_ns() < until);
		cpu_relax();
	} while (!parked);
	CHECK(!send_sig(SIGKILL, high, 1));
	CHECK(wait_for_completion_timeout(&high_done, 5 * HZ));
	CHECK(!kthread_stop_put(high));
	CHECK(!bank.progress.sleeping_for_count && !rt_mutex_base_is_locked(g));
	CHECK(!rt_mutex_has_waiters(g) && atomic_read(&subject.rwbase.readers) == READER_BIAS + 1);
	up_read(&subject);
	check_idle();
	CHECK(down_write_trylock(&subject));
	up_write(&subject);
	check_idle();
	pr_info("P63COUNT cancel parked=1 writer_nv=%lu restored=1 reusable=1\n", sleeps);
}

static int __init count_check_init(void)
{
	cpumask_t saved;

	if (!mode)
		return 0;
	CHECK(num_online_cpus() == 6 && cpu_online(0) && cpu_online(1) && cpu_online(3));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&subject, &bank);
	if (mode & 1)
		run_case(0);
	if (mode & 2) {
		run_case(2);
		run_case(3);
	}
	cancel_parked_writer();
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63COUNT PASS mode=%u\n", mode);
	return 0;
}
late_initcall(count_check_init);
