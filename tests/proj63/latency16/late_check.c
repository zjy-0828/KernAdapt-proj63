// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, AI-assisted diagnostic for late service dispatch (#39 + #45 + #46, optional #51).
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

void p63_late_event(struct rw_semaphore *sem, unsigned int phase);

#if defined(PROJ63_GUARD_LOCAL_AVAILABLE) && defined(CONFIG_SMP)
#include "rtmutex_common.h"

enum role { L0, L1, M0, M1, HIGH, NR_ROLES };
enum scenario { LATE, NO_M1, Y_FIRST, X_FIRST, AFTER_OFFER,
	 RUN_M1, RUN_BOTH, RUN_NONE };
#ifdef P63_LATE_DUAL
#define LAST_CASE RUN_NONE
#else
#define LAST_CASE AFTER_OFFER
#endif

static bool late_job(unsigned int which)
{
	return which == LATE || which == RUN_M1 || which == RUN_BOTH;
}
static const int cpu_id[] = { 1, 2, 1, 2, 3 };
static const int fifo[] = { 10, 10, 40, 40, 80 };
static struct proj63_thread_rwlock_reader subject;
static struct timer_list watchdog;
static atomic_t inside = ATOMIC_INIT(0);
static struct task_struct *producer;
static bool enabled;
static int resume_phase;
static atomic_t published;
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
#define CHECK(x) do { if (!(x)) panic("P63LATE FAIL case=%u seq=%x line=%d", \
	READ_ONCE(scenario), READ_ONCE(sequence), __LINE__); } while (0)
#define AWAIT(expr) do { unsigned long until = jiffies + LIMIT; \
	while (!(expr)) { CHECK(time_before(jiffies, until)); usleep_range(50, 150); } \
} while (0)

static int __init select_late(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.latecheck=", select_late);

/* The producer writes its own sequence outside wait_lock. Phase 1
 * may still have a live pi_blocked_on and a sleeping task state.
 * Phase 6 runs on the final reader before the physical count drop.
 */
void p63_late_event(struct rw_semaphore *sem, unsigned int phase)
{
	unsigned long until;

	if (sem != &subject.backend)
		return;
	if (phase == 6) {
		int id = scenario == Y_FIRST || scenario == AFTER_OFFER ? L0 : L1;

		CHECK(current == team[id].task && !irqs_disabled() && preempt_count());
		CHECK(READ_ONCE(current->prio) == current->normal_prio);
		CHECK(atomic_read(&sem->rwbase.readers) == 1);
		CHECK(atomic_inc_return(&published) == 1);
		return;
	}
	CHECK(smp_load_acquire(&producer) == current && !irqs_disabled());
	CHECK(phase <= 5 && sequence < 0x10000);
	smp_store_release(&sequence, (sequence << 4) | (phase + 1));
	if (!(phase == 0 && scenario >= RUN_M1) && phase != 1 &&
	    !(phase == 2 && scenario == AFTER_OFFER) &&
	    !(phase == 3 && late_job(scenario)))
		return;
	until = jiffies + LIMIT;
	smp_store_release(&paused, (int)phase);
	while (smp_load_acquire(&resume_phase) < (int)phase) {
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
}

static void timeout_late(struct timer_list *timer)
{
	panic("P63LATE timeout case=%u seq=%x", READ_ONCE(scenario), READ_ONCE(sequence));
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
	t = kthread_create(actor, p, "p63late/%d", id);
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
	if (team[M0 + id].task)
		smp_store_release(&team[M0 + id].leave, true);
	CHECK(wait_for_completion_timeout(&team[id].done, LIMIT));
	if (team[M0 + id].task)
		CHECK(wait_for_completion_timeout(&team[M0 + id].done, LIMIT));
}

static void exercise(unsigned int which)
{
	struct task_struct *service = NULL;
	bool dispatch = late_job(which) || which == AFTER_OFFER;
	int i;
	u64 jobs;

	scenario = which;
	sequence = 0;
	paused = -1;
	resume_phase = -1;
	/* No stale references for omitted interferers. */
	team[M0].task = NULL;
	team[M1].task = NULL;
	atomic_set(&published, 0);
	mod_timer(&watchdog, jiffies + 15 * HZ);
	CHECK(!subject.bank.progress.assist);
	CHECK(!proj63_guard_assist_start(&subject, 2));
	CHECK(subject.bank.progress.assist);
	launch(L0);
	launch(L1);
	if (which < RUN_M1) {
		launch(M0);
		AWAIT(displaced(L0));
	} else {
		AWAIT(task_curr(team[L0].task) && !test_tsk_need_resched(team[L0].task));
	}
	AWAIT(task_curr(team[L1].task) &&
	      !test_tsk_need_resched(team[L1].task));
	CHECK(subject.bank.slots[0].task == team[L0].task);
	CHECK(subject.bank.slots[1].task == team[L1].task);
	launch(HIGH);
	if (which >= RUN_M1) {
		/* After the selection snapshot, before H queues. Do not
		 * wait for M0 to run once L0 has inherited priority 19.
		 */
		AWAIT(smp_load_acquire(&paused) == 0);
		CHECK(sequence == 1 && atomic_read(&inside) == 2);
		for (i = L0; i <= L1; i++) {
			struct task_struct *r = team[i].task;

			CHECK(task_curr(r) && !test_tsk_need_resched(r));
			CHECK(READ_ONCE(r->prio) == 89 && !top_donor(i));
		}
		if (which == RUN_BOTH) {
			launch(M0);
			AWAIT(displaced(L0));
		}
		smp_store_release(&resume_phase, 0);
	}
	AWAIT(smp_load_acquire(&paused) == 1);
	CHECK(sequence == 0x12 && atomic_read(&inside) == 2);
	AWAIT(top_donor(L0) == team[HIGH].task && smp_load_acquire(&team[L0].ran19));
	CHECK(!top_donor(L1) && READ_ONCE(team[L1].task->prio) == 89);
	if (which != NO_M1 && which != RUN_NONE) {
		launch(M1);
		AWAIT(displaced(L1));
	}

	if (which == Y_FIRST)
		release_pair(L1);
	if (which == X_FIRST)
		release_pair(L0);
	CHECK(!completion_done(&team[HIGH].done));
	smp_store_release(&resume_phase, 1);

	if (late_job(which)) {
		AWAIT(smp_load_acquire(&paused) == 3);
		CHECK(sequence == 0x1234);
		AWAIT(smp_load_acquire(&team[L1].ran49));
		AWAIT((service = top_donor(L1)) != NULL);
		CHECK(service != team[HIGH].task && task_cpu(service) == 2);
		CHECK(service->normal_prio == 49 && READ_ONCE(service->prio) == 49);
		release_pair(L0);
		CHECK(!completion_done(&team[HIGH].done));
		smp_store_release(&resume_phase, 3);
		AWAIT(smp_load_acquire(&team[L1].ran19));
		CHECK(top_donor(L1) == service && READ_ONCE(service->prio) == 19);
		release_pair(L1);
	} else if (which == AFTER_OFFER) {
		/* Both owners vanish after the RCU snapshot. The service must
		 * still visit the now-empty guard and H must join exactly once.
		 */
		AWAIT(smp_load_acquire(&paused) == 2);
		CHECK(sequence == 0x123);
		release_pair(L1);
		release_pair(L0);
		CHECK(!atomic_read(&subject.backend.rwbase.readers));
		CHECK(!completion_done(&team[HIGH].done));
		smp_store_release(&resume_phase, 2);
	} else {
		AWAIT(smp_load_acquire(&sequence) == 0x126);
		if (which != X_FIRST)
			release_pair(L0);
		if (which != Y_FIRST) {
			AWAIT(top_donor(L1) == team[HIGH].task &&
			      smp_load_acquire(&team[L1].ran19));
			CHECK(!smp_load_acquire(&team[L1].ran49));
			release_pair(L1);
		}
	}
	CHECK(wait_for_completion_timeout(&team[HIGH].done, LIMIT));
	smp_store_release(&producer, NULL);
	for (i = 0; i < NR_ROLES; i++) {
		if (!team[i].task)
			continue;
		CHECK(!kthread_stop_put(team[i].task));
	}
	CHECK(!atomic_read(&inside));
	CHECK(atomic_read(&subject.backend.rwbase.readers) == READER_BIAS);
	CHECK(!subject.bank.progress.sleeping_for_count);
	CHECK(!rt_mutex_base_is_locked(&subject.backend.rwbase.rtmutex));
	CHECK(!rt_mutex_has_waiters(&subject.backend.rwbase.rtmutex));
	for (i = 0; i < 2; i++) {
		CHECK(!subject.bank.slots[i].task && !subject.bank.slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&subject.bank.slots[i].guard));
		CHECK(!rt_mutex_has_waiters(&subject.bank.slots[i].guard));
	}
	if (service)
		CHECK(READ_ONCE(service->prio) == 49 && !READ_ONCE(service->pi_blocked_on));
	jobs = proj63_guard_assist_stop(&subject);
	CHECK(!subject.bank.progress.assist && jobs == dispatch);
	CHECK(sequence == (dispatch ? 0x12345 : 0x126));
	CHECK(atomic_read(&published) == !late_job(which));
	proj63_thread_reader_read_lock(&subject);
	proj63_thread_reader_read_unlock(&subject);
	proj63_thread_reader_write_lock(&subject);
	proj63_thread_reader_write_unlock(&subject);
	CHECK(atomic_read(&subject.backend.rwbase.readers) == READER_BIAS);
	pr_info("P63LATE case=%u seq_plus_one=%x jobs=%llu joined=%d published=%d restored=1 exclusive=1 reusable=1\n",
		which, sequence, jobs, dispatch, atomic_read(&published));
	timer_delete_sync(&watchdog);
}

static int __init late_check(void)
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
	timer_setup(&watchdog, timeout_late, TIMER_PINNED);
	proj63_thread_rwlock_reader_init(&subject);
	for (i = LATE; i <= LAST_CASE; i++)
		exercise(i);
	timer_shutdown_sync(&watchdog);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63LATE PASS\n");
	return 0;
}
late_initcall(late_check);
#else
#error "late_check requires a typed SMP local service"
#endif
