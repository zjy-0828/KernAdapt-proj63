// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, AI-assisted diagnostic for deferred service kicks (#35).
 * Disposable non-RT six-CPU guest, built into kernel/locking/ only.
 * Phase hooks belong to the diagnostic image, never a timing run.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched/task.h>
#include <linux/timer.h>
#include <uapi/linux/sched/types.h>

void p63_peer_event(unsigned int phase);

#if defined(PROJ63_GUARD_LOCAL_AVAILABLE) && defined(CONFIG_SMP)
#include "rtmutex_common.h"

enum role { L0, L1, M0, M1, HIGH, NR_ROLES };
enum scenario { EARLY, BEFORE_KICK, AFTER_KICK, NO_SERVICE };
static const int cpu_id[] = { 1, 2, 1, 2, 3 };
static const int fifo[] = { 10, 10, 40, 40, 80 };
static struct proj63_thread_rwlock_reader subject;
static struct timer_list watchdog;
static atomic_t inside = ATOMIC_INIT(0);
static struct task_struct *producer;
static bool enabled, resume_peer;
static unsigned int scenario, sequence;
static int paused;

struct participant {
	struct task_struct *task;
	struct completion ready, done;
	int role, final;
	bool leave, ran19, ran49;
};
static struct participant team[NR_ROLES];

#define LIMIT (5 * HZ)
#define CHECK(x) do { if (!(x)) panic("P63PEER FAIL case=%u seq=%x line=%d", \
	READ_ONCE(scenario), READ_ONCE(sequence), __LINE__); } while (0)
#define AWAIT(expr) do { unsigned long until = jiffies + LIMIT; \
	while (!(expr)) { CHECK(time_before(jiffies, until)); usleep_range(50, 150); } \
} while (0)

static int __init select_peer(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.peercheck=", select_peer);

/* Only H writes sequence. Encode phase+1 so that 0 remains observable.
 * At phases 1 and 2 H can be TASK_UNINTERRUPTIBLE with a live waiter.
 * Do not sleep, take a lock, or modify current's state in this hook.
 */
void p63_peer_event(unsigned int phase)
{
	unsigned long until;

	if (smp_load_acquire(&producer) != current)
		return;
	CHECK(!irqs_disabled() && phase <= 4 && scenario != NO_SERVICE);
	CHECK(sequence < 0x1000);
	WRITE_ONCE(sequence, (sequence << 4) | (phase + 1));
	if (phase != scenario)
		return;
	until = jiffies + LIMIT;
	smp_store_release(&paused, (int)phase);
	while (!smp_load_acquire(&resume_peer)) {
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
}

static void timeout_peer(struct timer_list *timer)
{
	panic("P63PEER timeout case=%u seq=%x", READ_ONCE(scenario), READ_ONCE(sequence));
}

static void spin_role(struct participant *p)
{
	unsigned long until = jiffies + LIMIT;

	while (!smp_load_acquire(&p->leave)) {
		int prio = READ_ONCE(current->prio);

		if (prio == 19 && !p->ran19)
			smp_store_release(&p->ran19, true);
		if (prio == 49 && !p->ran49)
			smp_store_release(&p->ran49, true);
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
}

static int actor(void *arg)
{
	struct participant *p = arg;
	unsigned long nv;

	CHECK(raw_smp_processor_id() == cpu_id[p->role]);
	CHECK(current->normal_prio == 99 - fifo[p->role]);
	if (p->role <= L1) {
		proj63_thread_reader_read_lock(&subject);
		nv = current->nvcsw;
		CHECK(preemptible() && atomic_inc_return(&inside) == p->role + 1);
		complete(&p->ready);
		spin_role(p);
		CHECK(preemptible() && nv == current->nvcsw);
		CHECK(atomic_dec_return(&inside) >= 0);
		proj63_thread_reader_read_unlock(&subject);
	} else if (p->role == HIGH) {
		proj63_thread_reader_write_lock(&subject);
		CHECK(preemptible() && atomic_cmpxchg(&inside, 0, 100) == 0);
		CHECK(atomic_read(&subject.backend.rwbase.readers) == WRITER_BIAS);
		CHECK(rt_mutex_owner(&subject.backend.rwbase.rtmutex) == current);
		CHECK(atomic_cmpxchg(&inside, 100, 0) == 100);
		proj63_thread_reader_write_unlock(&subject);
	} else {
		complete(&p->ready);
		spin_role(p);
	}
	p->final = READ_ONCE(current->prio);
	CHECK(p->final == current->normal_prio && !READ_ONCE(current->pi_blocked_on));
	complete(&p->done);
	return 0;
}

static void launch(int id)
{
	struct participant *p = &team[id];
	struct sched_param param = { .sched_priority = fifo[id] };
	struct task_struct *t;

	*p = (struct participant){ .role = id };
	init_completion(&p->ready);
	init_completion(&p->done);
	t = kthread_create(actor, p, "p63peer/%d", id);
	CHECK(!IS_ERR(t));
	p->task = get_task_struct(t);
	kthread_bind(t, cpu_id[id]);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	if (id == HIGH)
		smp_store_release(&producer, t);
	wake_up_process(t);
	if (id != HIGH)
		CHECK(wait_for_completion_timeout(&p->ready, LIMIT));
}

static bool displaced(int id)
{
	struct task_struct *r = team[id].task, *m = team[M0 + id].task;

	return task_is_running(r) && sched_task_on_rq(r) && !READ_ONCE(r->on_cpu) &&
	       READ_ONCE(m->on_cpu) && task_cpu(m) == task_cpu(r) &&
	       READ_ONCE(r->prio) == 89 && READ_ONCE(m->prio) == 59;
}

/* Never retain the stack waiter after unlocking. The service has a
 * start/stop reference until the controller has joined every participant.
 */
static struct task_struct *top_donor(int id)
{
	struct rt_mutex_base *g = &subject.bank.slots[id].guard;
	struct task_struct *d = NULL;
	unsigned long flags;

	if (!raw_spin_trylock_irqsave(&g->wait_lock, flags))
		return NULL;
	if (rt_mutex_owner(g) == team[id].task && rt_mutex_has_waiters(g))
		d = rt_mutex_top_waiter(g)->task;
	raw_spin_unlock_irqrestore(&g->wait_lock, flags);
	return d;
}

static void release_pair(int id)
{
	smp_store_release(&team[id].leave, true);
	smp_store_release(&team[M0 + id].leave, true);
	CHECK(wait_for_completion_timeout(&team[id].done, LIMIT));
	CHECK(wait_for_completion_timeout(&team[M0 + id].done, LIMIT));
}

static void exercise(unsigned int which)
{
	struct task_struct *service = NULL;
	bool assist = which != NO_SERVICE;
	u64 jobs = 0;
	int i;

	scenario = which;
	sequence = 0;
	paused = -1;
	resume_peer = false;
	mod_timer(&watchdog, jiffies + 15 * HZ);
	if (assist)
		CHECK(!proj63_guard_assist_start(&subject, 2));
	for (i = L0; i <= M1; i++)
		launch(i);
	AWAIT(displaced(L0) && displaced(L1));
	launch(HIGH);
	if (assist)
		AWAIT(smp_load_acquire(&paused) == (int)which);
	CHECK(atomic_read(&inside) == 2);
	if (which == EARLY) {
		CHECK(sequence == 0x1 && READ_ONCE(team[L0].task->prio) == 89);
	} else {
		AWAIT(top_donor(L0) == team[HIGH].task &&
		      smp_load_acquire(&team[L0].ran19));
	}
	if (which == AFTER_KICK) {
		AWAIT(smp_load_acquire(&team[L1].ran49));
		AWAIT((service = top_donor(L1)) != NULL);
		CHECK(service != team[HIGH].task && READ_ONCE(service->prio) == 49);
	} else {
		CHECK(READ_ONCE(team[L1].task->prio) == 89);
	}
	/* For queued cases, up_read races the notification while H is
	 * outside wait_lock. For EARLY neither guard has a waiter yet.
	 */
	release_pair(L0);
	CHECK(atomic_read(&inside) == 1 && !completion_done(&team[HIGH].done));
	if (assist) {
		CHECK(!rt_mutex_owner(&subject.bank.slots[0].guard));
		if (which == EARLY)
			CHECK(!rt_mutex_base_is_locked(&subject.bank.slots[0].guard));
		smp_store_release(&resume_peer, true);
	}
	AWAIT(smp_load_acquire(&team[L1].ran19));
	if (assist) {
		AWAIT((service = top_donor(L1)) != NULL);
		CHECK(service != team[HIGH].task && task_cpu(service) == 2);
		CHECK(service->normal_prio == 49 && READ_ONCE(service->prio) == 19);
	} else {
		AWAIT(top_donor(L1) == team[HIGH].task);
	}
	release_pair(L1);
	CHECK(wait_for_completion_timeout(&team[HIGH].done, LIMIT));
	smp_store_release(&producer, NULL);
	for (i = 0; i < NR_ROLES; i++)
		CHECK(!kthread_stop_put(team[i].task));
	CHECK(!atomic_read(&inside));
	CHECK(atomic_read(&subject.backend.rwbase.readers) == READER_BIAS);
	CHECK(!rt_mutex_base_is_locked(&subject.backend.rwbase.rtmutex));
	for (i = 0; i < 2; i++) {
		CHECK(!subject.bank.slots[i].task && !subject.bank.slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&subject.bank.slots[i].guard));
	}
	if (assist) {
		CHECK(READ_ONCE(service->prio) == 49 && !READ_ONCE(service->pi_blocked_on));
		jobs = proj63_guard_assist_stop(&subject);
		CHECK(jobs == 1);
	}
	CHECK(sequence == (which == EARLY ? 0x145 : assist ? 0x1235 : 0));
	pr_info("P63PEER case=%u seq_plus_one=%x jobs=%llu readers=%d,%d restored=1 exclusive=1\n",
		which, sequence, jobs, team[L0].final, team[L1].final);
	timer_delete_sync(&watchdog);
}

static int __init peer_check(void)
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
	timer_setup(&watchdog, timeout_peer, TIMER_PINNED);
	proj63_thread_rwlock_reader_init(&subject);
	for (i = EARLY; i <= NO_SERVICE; i++)
		exercise(i);
	timer_shutdown_sync(&watchdog);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63PEER PASS\n");
	return 0;
}
late_initcall(peer_check);
#else
void p63_peer_event(unsigned int phase) { }
#endif
