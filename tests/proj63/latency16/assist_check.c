// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, AI-assisted diagnostic for the optional guard service.
 * Built into a disposable six-vCPU guest under kernel/locking/. The
 * controller observes dependencies, never acquires a private guard.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <linux/timer.h>
#include <uapi/linux/sched/types.h>

#if defined(PROJ63_GUARD_ASSIST_AVAILABLE) || defined(PROJ63_RWSEM_ASSIST_AVAILABLE)
#include "rtmutex_common.h"

enum role { L0, L1, M0, M1, HIGH, ROLES };
static const int placement[] = { 1, 2, 1, 2, 3 };
static const int fifo[] = { 10, 10, 40, 40, 80 };
/* Only the CPU0 controller switches the target, after the prior service
 * and every participant have stopped. Use public APIs for all workloads.
 */
static struct rw_semaphore *target;
static struct proj63_rwsem_reader_bank *bank;
static const char *kind;
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
static struct proj63_thread_rwlock_reader subject;
#endif
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
static struct rw_semaphore selected, ordinary;
static struct proj63_rwsem_reader_bank selected_bank, other_bank;
#endif

struct participant {
	struct task_struct *task;
	struct completion ready, done;
	int role, final;
	bool leave, ran19, ran49;
};

static struct participant actors[ROLES];
static atomic_t inside = ATOMIC_INIT(0);
static bool enabled;
static int cycle;
static int service_cpu = 5;
static struct timer_list watchdog;

#define LIMIT (5 * HZ)
#define CHECK(x) do { if (!(x)) panic("P63ASSIST FAIL cycle=%d cpu=%d line=%d", \
				      cycle, service_cpu, __LINE__); } while (0)

#ifdef P63_NOTIFY_CHECK
static bool observe_notify;
#if P63_NOTIFY_CHECK == 59
static atomic_t peer_count = ATOMIC_INIT(0);
static atomic_t fallback_count = ATOMIC_INIT(0);
#else
static void *before_wait;
static bool published;
#endif

bool p63_notify_event(void *ctx, unsigned int event);
bool p63_notify_event(void *ctx, unsigned int event)
{
	if (!smp_load_acquire(&observe_notify))
		return false;
#if P63_NOTIFY_CHECK == 59
	CHECK(ctx == bank->progress.assist);
	if (!event)
		return cycle == 4; /* exercise a failed enqueue without offlining a CPU */
	if (event == 1) {
		CHECK(irqs_disabled() && raw_smp_processor_id() == service_cpu);
		atomic_inc(&peer_count);
	} else {
		CHECK(event == 2);
		atomic_inc(&fallback_count);
	}
#else
	if (event == 0) {
		unsigned long until = jiffies + LIMIT;

		/* The worker is on independent CPU5 in this test only.
		 * The job must survive publication before we prepare to wait.
		 */
		if (smp_load_acquire(&published))
			return false;
		smp_store_release(&before_wait, ctx);
		while (!smp_load_acquire(&published)) {
			CHECK(time_before(jiffies, until));
			cpu_relax();
		}
	} else {
		CHECK(event == 1 && ctx == smp_load_acquire(&before_wait) &&
		      ctx == bank->progress.assist);
		smp_store_release(&published, true);
	}
#endif
	return false;
}

static void before_start(void)
{
#if P63_NOTIFY_CHECK == 59
	if (service_cpu != placement[L1])
		return;
	atomic_set(&peer_count, 0);
	atomic_set(&fallback_count, 0);
#else
	if (service_cpu != 5)
		return;
	before_wait = NULL;
	published = false;
#endif
	smp_store_release(&observe_notify, true);
}

static void after_start(void)
{
#if P63_NOTIFY_CHECK == 60
	unsigned long until = jiffies + LIMIT;

	if (!observe_notify)
		return;
	while (smp_load_acquire(&before_wait) != bank->progress.assist) {
		CHECK(time_before(jiffies, until));
		usleep_range(20, 50);
	}
#endif
}

static void check_notify(int last)
{
#if P63_NOTIFY_CHECK == 59
	if (service_cpu != placement[L1] || cycle != last)
		return;
	smp_store_release(&observe_notify, false);
	CHECK(atomic_read(&peer_count) == 3 && atomic_read(&fallback_count) == 1);
	pr_info("P63NOTIFY kind=%s peer=3 fallback=1 stopped=1\n", kind);
#else
	if (service_cpu != 5)
		return;
	if (cycle == 1) {
		CHECK(smp_load_acquire(&published));
		smp_store_release(&observe_notify, false);
	}
	if (cycle == last)
		pr_info("P63NOTIFY kind=%s before_wait=1 consumed=1 stopped=1\n", kind);
#endif
}
#endif

static int __init select_assist(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.assistcheck=", select_assist);

static void expired(struct timer_list *timer)
{
	panic("P63ASSIST timeout cycle=%d cpu=%d", READ_ONCE(cycle), READ_ONCE(service_cpu));
}

static void await_event(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, LIMIT));
}

static void spin_until_released(struct participant *a)
{
	unsigned long until = jiffies + LIMIT;

	while (!smp_load_acquire(&a->leave)) {
		int prio = READ_ONCE(current->prio);

		if (prio == 19 && !a->ran19)
			smp_store_release(&a->ran19, true);
		if (prio == 49 && !a->ran49)
			smp_store_release(&a->ran49, true);
		CHECK(time_before(jiffies, until));
		cpu_relax();
	}
}

static int start_service(void)
{
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
	if (target == &selected)
		return proj63_rwsem_assist_start(target, bank, service_cpu);
#endif
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
	return proj63_guard_assist_start(&subject, service_cpu);
#else
	return -EINVAL;
#endif
}

static void stop_service(unsigned int expected)
{
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
	if (target == &selected) {
		CHECK(proj63_rwsem_assist_stop(target, bank) == expected);
		return;
	}
#endif
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
	CHECK(proj63_guard_assist_stop(&subject) == expected);
#else
	proj63_guard_assist_stop(&subject);
#endif
#endif
}

static int participate(void *arg)
{
	struct participant *a = arg;
	unsigned long nv;

	CHECK(raw_smp_processor_id() == placement[a->role]);
	CHECK(current->normal_prio == 99 - fifo[a->role]);
	if (a->role <= L1) {
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
		if (target == &subject.backend)
			proj63_thread_reader_read_lock(&subject);
		else
#endif
			down_read(target);
		nv = current->nvcsw;
		CHECK(preemptible());
		CHECK(atomic_inc_return(&inside) == a->role + 1);
		complete(&a->ready);
		spin_until_released(a);
		CHECK(preemptible() && current->nvcsw == nv);
		CHECK(atomic_dec_return(&inside) >= 0);
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
		if (target == &subject.backend)
			proj63_thread_reader_read_unlock(&subject);
		else
#endif
			up_read(target);
	} else if (a->role == HIGH) {
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
		if (target == &subject.backend)
			proj63_thread_reader_write_lock(&subject);
		else
#endif
			down_write(target);
		CHECK(preemptible());
		CHECK(atomic_cmpxchg(&inside, 0, 100) == 0);
		CHECK(atomic_read(&target->rwbase.readers) == WRITER_BIAS);
		CHECK(atomic_cmpxchg(&inside, 100, 0) == 100);
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
		if (target == &subject.backend)
			proj63_thread_reader_write_unlock(&subject);
		else
#endif
			up_write(target);
	} else {
		complete(&a->ready);
		spin_until_released(a);
	}
	a->final = READ_ONCE(current->prio);
	CHECK(a->final == current->normal_prio && !READ_ONCE(current->pi_blocked_on));
	complete(&a->done);
	return 0;
}

static void launch(int role)
{
	struct participant *a = &actors[role];
	struct sched_param param = { .sched_priority = fifo[role] };
	struct task_struct *t;

	*a = (struct participant){ .role = role };
	init_completion(&a->ready);
	init_completion(&a->done);
	t = kthread_create(participate, a, "p63assist/%d", role);
	CHECK(!IS_ERR(t));
	a->task = get_task_struct(t);
	kthread_bind(t, placement[role]);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
	if (role != HIGH)
		await_event(&a->ready);
}

static bool preempted(int id)
{
	struct task_struct *r = actors[id].task;
	struct task_struct *m = actors[M0 + id].task;

	return task_is_running(r) && sched_task_on_rq(r) && !READ_ONCE(r->on_cpu) &&
	       READ_ONCE(m->on_cpu) && task_cpu(m) == task_cpu(r) &&
	       READ_ONCE(r->prio) == 89 && READ_ONCE(m->prio) == 59;
}

/* Take a task reference before dropping wait_lock. The stack waiter never
 * escapes this section, even if a service implementation changes later.
 */
static struct task_struct *donor(int id)
{
	struct rt_mutex_base *guard = &bank->slots[id].guard;
	struct task_struct *t = NULL;
	unsigned long flags;

	if (!raw_spin_trylock_irqsave(&guard->wait_lock, flags))
		return NULL;
	if (rt_mutex_owner(guard) == actors[id].task && rt_mutex_has_waiters(guard))
		t = get_task_struct(rt_mutex_top_waiter(guard)->task);
	raw_spin_unlock_irqrestore(&guard->wait_lock, flags);
	return t;
}

/* The local helper must actually block behind L1. M1 remains runnable
 * at its original FIFO priority until both donation stages are seen.
 * No policy or placement changes are made to the benchmark actors.
 */
static bool service_placement(struct task_struct *service)
{
	if (task_cpu(service) != service_cpu)
		return false;
#ifdef PROJ63_GUARD_LOCAL_AVAILABLE
	if (service_cpu == placement[L1]) {
		struct task_struct *r = actors[L1].task;
		struct task_struct *m = actors[M1].task;

#ifdef P63_EAGER_CHECK
		if (!m)
			return task_cpu(r) == service_cpu &&
			       task_cpu(actors[L0].task) != service_cpu &&
			       !READ_ONCE(service->on_cpu) && READ_ONCE(r->on_cpu) &&
			       READ_ONCE(r->normal_prio) == 89;
#endif
		return task_cpu(r) == service_cpu && task_cpu(m) == service_cpu &&
		       task_cpu(actors[L0].task) != service_cpu &&
		       !READ_ONCE(service->on_cpu) && READ_ONCE(r->on_cpu) &&
		       !READ_ONCE(m->on_cpu) && task_is_running(m) &&
		       sched_task_on_rq(m) && READ_ONCE(m->prio) == 59 &&
		       READ_ONCE(r->normal_prio) == 89;
	}
#endif
	return true;
}

static struct task_struct *await_pair(void)
{
	unsigned long until = jiffies + LIMIT;
	struct participant *a = &actors[L0], *b = &actors[L1];
	struct task_struct *h = actors[HIGH].task;
	struct task_struct *d0, *d1;

	for (;;) {
		CHECK(time_before(jiffies, until));
		if (smp_load_acquire(&a->ran19) && smp_load_acquire(&b->ran49)) {
			d0 = donor(L0);
			d1 = donor(L1);
			if (d0 == h && d1 && d1 != h &&
			    READ_ONCE(d1->policy) == SCHED_FIFO && service_placement(d1) &&
			    d1->normal_prio == 49 && READ_ONCE(d1->prio) == 49 &&
			    READ_ONCE(a->task->prio) == 19 && READ_ONCE(b->task->prio) == 49 &&
			    rt_mutex_owner(&target->rwbase.rtmutex) == h) {
				put_task_struct(d0);
				return d1;
			}
			if (d0)
				put_task_struct(d0);
			if (d1)
				put_task_struct(d1);
		}
		usleep_range(50, 150);
	}
}

/* H's pi_lock protects its waiter. The service and its join lock remain
 * alive for the whole cycle, and L1 is held until this check finishes.
 */
static bool waiting_on_service(struct task_struct *service)
{
	struct task_struct *h = actors[HIGH].task;
	struct rt_mutex_waiter *w;
	unsigned long flags;
	bool match;

	if (!raw_spin_trylock_irqsave(&h->pi_lock, flags))
		return false;
	w = h->pi_blocked_on;
	match = w && w->task == h && rt_mutex_owner(w->lock) == service;
	raw_spin_unlock_irqrestore(&h->pi_lock, flags);
	return match;
}

static void await_chain(struct task_struct *service)
{
	unsigned long until = jiffies + LIMIT;
	struct task_struct *d;
	bool match;

	for (;;) {
		CHECK(time_before(jiffies, until));
		d = donor(L1);
		match = d == service && service_placement(service) &&
			waiting_on_service(service) &&
			READ_ONCE(service->prio) == 19 &&
			READ_ONCE(actors[L1].task->prio) == 19 &&
			smp_load_acquire(&actors[L1].ran19);
		if (d)
			put_task_struct(d);
		if (match)
			return;
		usleep_range(50, 150);
	}
}

static void check_cycle(int last)
{
	struct task_struct *service;
	unsigned long until;
	int i;

	mod_timer(&watchdog, jiffies + 15 * HZ);
	if (cycle == 1) {
#ifdef P63_NOTIFY_CHECK
		before_start();
#endif
		CHECK(!start_service());
#ifdef P63_NOTIFY_CHECK
		after_start();
#endif
	}
	CHECK(start_service() == -EBUSY);
	for (i = L0; i <= M1; i++)
		launch(i);
	until = jiffies + LIMIT;
	while (!preempted(L0) || !preempted(L1)) {
		CHECK(time_before(jiffies, until));
		usleep_range(50, 150);
	}
	launch(HIGH);
	service = await_pair();
	CHECK(atomic_read(&inside) == 2 && !completion_done(&actors[HIGH].done));

	/* Let M0 finish too, so L0 can report restoration after deboost. */
	smp_store_release(&actors[L0].leave, true);
	smp_store_release(&actors[M0].leave, true);
	await_event(&actors[L0].done);
	await_chain(service);
	CHECK(atomic_read(&inside) == 1 && !completion_done(&actors[HIGH].done));

	smp_store_release(&actors[L1].leave, true);
	smp_store_release(&actors[M1].leave, true);
	for (i = L1; i < ROLES; i++)
		await_event(&actors[i].done);
	for (i = 0; i < ROLES; i++)
		CHECK(!kthread_stop_put(actors[i].task));

	CHECK(!atomic_read(&inside));
	CHECK(atomic_read(&target->rwbase.readers) == READER_BIAS);
	CHECK(!rt_mutex_base_is_locked(&target->rwbase.rtmutex));
	for (i = 0; i < 2; i++) {
		CHECK(!bank->slots[i].task && !bank->slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&bank->slots[i].guard));
	}
	CHECK(task_cpu(service) == service_cpu);
	CHECK(READ_ONCE(service->prio) == 49 && service->normal_prio == 49);
	CHECK(!READ_ONCE(service->pi_blocked_on));
	put_task_struct(service);
	if (cycle == last)
		stop_service(last);
#ifdef P63_NOTIFY_CHECK
	check_notify(last);
#endif
	timer_delete_sync(&watchdog);
	pr_info("P63ASSIST cycle=%d pair=19,49 chain=19,19 readers=%d,%d medium=%d,%d high=%d service=49 stopped=%d kind=%s cpu=%d\n",
		cycle, actors[L0].final, actors[L1].final, actors[M0].final,
		actors[M1].final, actors[HIGH].final, cycle == last, kind, service_cpu);
}

#ifdef P63_EAGER_CHECK
/* Deliberately no M1. Verify that a running second reader is boosted
 * by a real service waiter, and that the writer must still join it.
 */
static void check_running_peer(bool first_displaced)
{
	struct task_struct *service;
	unsigned long until;
	int i;

	mod_timer(&watchdog, jiffies + 15 * HZ);
	CHECK(service_cpu == placement[L1] && !start_service());
	actors[M0].task = NULL;
	actors[M1].task = NULL;
	launch(L0);
	launch(L1);
	if (first_displaced)
		launch(M0);
	until = jiffies + LIMIT;
	while (!(first_displaced ? preempted(L0) : task_curr(actors[L0].task)) ||
	       !task_curr(actors[L1].task) || test_tsk_need_resched(actors[L1].task)) {
		CHECK(time_before(jiffies, until));
		usleep_range(50, 150);
	}
	launch(HIGH);
	service = await_pair();
	CHECK(atomic_read(&inside) == 2 && !completion_done(&actors[HIGH].done));
	smp_store_release(&actors[L0].leave, true);
	if (first_displaced)
		smp_store_release(&actors[M0].leave, true);
	await_event(&actors[L0].done);
	await_chain(service);
	CHECK(atomic_read(&inside) == 1 && !completion_done(&actors[HIGH].done));
	smp_store_release(&actors[L1].leave, true);
	for (i = 0; i < ROLES; i++) {
		if (!actors[i].task)
			continue;
		if (i != L0)
			await_event(&actors[i].done);
		CHECK(!kthread_stop_put(actors[i].task));
	}
	CHECK(!atomic_read(&inside));
	CHECK(atomic_read(&target->rwbase.readers) == READER_BIAS);
	CHECK(!rt_mutex_base_is_locked(&target->rwbase.rtmutex));
	for (i = 0; i < 2; i++) {
		CHECK(!bank->slots[i].task && !bank->slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&bank->slots[i].guard));
	}
	CHECK(READ_ONCE(service->prio) == 49 && !READ_ONCE(service->pi_blocked_on));
	put_task_struct(service);
	stop_service(1);
	timer_delete_sync(&watchdog);
	pr_info("P63EAGER kind=%s m0=%d pair=19,49 chain=19,19 jobs=1 restored=1 exclusive=1\n",
		kind, first_displaced);
}
#endif

static void check_placements(void)
{
	service_cpu = 5;
	for (cycle = 1; cycle <= 4; cycle++)
		check_cycle(4);
#ifdef PROJ63_GUARD_LOCAL_AVAILABLE
	/* Four jobs use both join slots twice. Stop before rebinding. */
	service_cpu = placement[L1];
	for (cycle = 1; cycle <= 4; cycle++)
		check_cycle(4);
#ifdef P63_EAGER_CHECK
	check_running_peer(false);
	check_running_peer(true);
#endif
	service_cpu = 5;
#endif
}

#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
static void check_invalid_starts(void)
{
	mod_timer(&watchdog, jiffies + 15 * HZ);
	init_rwsem(&ordinary);
	CHECK(proj63_rwsem_assist_start(&ordinary, bank, 5) == -EINVAL);
	CHECK(proj63_rwsem_assist_start(target, &other_bank, 5) == -EINVAL);
	CHECK(proj63_rwsem_assist_start(target, bank, nr_cpu_ids) == -EINVAL);

	/* Deliberate rejection tests. Only the controller has access, and a
	 * busy target must be rejected before any service is created.
	 */
	down_read(target);
	CHECK(start_service() == -EBUSY);
	up_read(target);
	down_write(target);
	CHECK(start_service() == -EBUSY);
	up_write(target);
	CHECK(!rwsem_is_locked(target));
	timer_delete_sync(&watchdog);
	pr_info("P63ASSIST rwsem invalid=plain,bank,cpu busy=read,write\n");
}
#endif

static int __init assist_check(void)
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
	timer_setup(&watchdog, expired, TIMER_PINNED);
#ifdef PROJ63_GUARD_ASSIST_AVAILABLE
	proj63_thread_rwlock_reader_init(&subject);
	target = &subject.backend;
	bank = &subject.bank;
	kind = "typed";
	check_placements();
#endif
#ifdef PROJ63_RWSEM_ASSIST_AVAILABLE
	init_rwsem_reader_pi(&selected, &selected_bank);
	target = &selected;
	bank = &selected_bank;
	kind = "rwsem";
	cycle = 0;
	check_invalid_starts();
	check_placements();
#endif
	timer_shutdown_sync(&watchdog);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63ASSIST PASS\n");
	return 0;
}
late_initcall(assist_check);
#endif
