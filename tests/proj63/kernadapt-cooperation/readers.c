// SPDX-License-Identifier: GPL-2.0-only
/* Codex-assisted. Observe registered guard ownership and writer dependence.
 * Based on latency16/guard.c and assist_check.c. No sleeping in read sections,
 * no private guard acquisition and no use of the typed lock's backend as an API.
 */
#include "lab.h"
enum { R0, R1, R2, WR, B0, B1, N };
enum { FIFO_BG=1, EARLY=2, SIGNAL=4, ANON=8, ASSIST=16 };
static const char *const role[N] = { "R0", "R1", "Z", "W", "M0", "M1" };
static const int home[N] = { 1, 2, 4, 3, 1, 2 };
struct rw_semaphore ka_sem;
struct proj63_thread_rwlock_reader ka_typed;
static struct proj63_rwsem_reader_bank separate;
static struct rw_semaphore *target;
static struct proj63_rwsem_reader_bank *bank;
static bool typed;
static atomic_t inside;
static struct {
	struct task_struct *task;
	struct completion ready, work, done;
	int id;
} act[N];

struct rstate {
	u64 held, go, begin, end, dropped, work, gap, cpu;
	u64 tid, guard_owner, depth, class, prio, on_cpu, on_rq;
	u64 pi19, pi49, restore, off, back, preempt, maxoff;
};
struct read_sample {
	u64 index, warm, h_try, observed, h_guard, h_cpu, count, sig, h_return, h_drop, h_rc;
	u64 allow, m_go, m0_start, m0_end, m0_work, m0_gap, m1_start, m1_end, m1_work, m1_gap;
	u64 m0_queue, m1_queue, h_owner;
	struct rstate r[3];
	struct ka_usage usage[N];
};
static struct read_sample samples[KA_MAX] __aligned(PAGE_SIZE);
static struct read_sample *live;
/* Only CPU5 can run the single original FIFO50 service in this guest.
 * Read sum_exec_runtime at context switches under the scheduler's rq lock.
 * Exclude creation and shutdown from the work-phase CPU measurement. */
static u64 service_in, service_cpu_ns, service_runs;
static u32 service_tid;

static bool present(int id)
{
	if (id == R2)
		return cfg.flag & ANON;
	if (id == B0 || id == B1)
		return cfg.bg && (cfg.mask & BIT(home[id]));
	return true;
}
static int rtprio(int id)
{
	/* Cancellation-only negative control. A fixed, bounded FIFO85 job
	 * keeps slot 0 off CPU while W goes to sleep instead of spinning. */
	if (id == B0 && !typed && (cfg.flag & SIGNAL))
		return 85;
	return id == WR ? 80 : (id >= B0 && (cfg.flag & FIFO_BG) ? 40 : 0);
}
static void notrace change(void *arg, struct task_struct *p, struct task_struct *donor)
{
	struct read_sample *s = READ_ONCE(live);
	int i;

	if (!s)
		return;
	for (i = R0; i <= R2; ++i) {
		struct rstate *q = &s->r[i];
		int prio;

		if (p != act[i].task)
			continue;
		prio = donor ? min(donor->prio, p->normal_prio) : p->normal_prio;
		if (prio == 19)
			q->pi19 = ktime_get_ns();
		else if (prio == 49)
			q->pi49 = ktime_get_ns();
		else if (prio == p->normal_prio)
			q->restore = ktime_get_ns();
	}
}
static void notrace switched(void *arg, bool preempt, struct task_struct *prev,
			     struct task_struct *next, unsigned int state)
{
	struct read_sample *s = READ_ONCE(live);
	int i;

	if ((cfg.flag & ASSIST) && raw_smp_processor_id() == 5) {
		if (service_in && prev->pid == service_tid) {
			service_cpu_ns += prev->se.sum_exec_runtime - service_in;
			service_in = 0;
		}
		if (!strcmp(next->comm, "p63-assist/5") && next->normal_prio == 49) {
			service_in = next->se.sum_exec_runtime;
			service_tid = next->pid;
			service_runs++;
		}
	}
	if (!s)
		return;
	for (i = R0; i <= R1; i++) {
		struct rstate *q = &s->r[i];

		if (!READ_ONCE(q->held) || READ_ONCE(q->end))
			continue;
		if (prev == act[i].task) {
			q->off = ktime_get_ns();
			q->preempt++;
		}
		if (next == act[i].task && q->off) {
			q->back = ktime_get_ns();
			q->maxoff = max(q->maxoff, q->back - q->off);
		}
	}
}

static void read_once_work(struct read_sample *s, int id)
{
	struct rstate *q = &s->r[id];
	unsigned long stop;
	u64 cpu;
	u32 count = id == R1 && cfg.window ? (u64)cfg.work * cfg.window / 100 : cfg.work;

	if (typed)
		proj63_thread_reader_read_lock(&ka_typed);
	else
		down_read(target);
	KA_CHECK(atomic_inc_return(&inside) == id + 1);
	smp_store_release(&q->held, ktime_get_ns());
	/* Bounded CPU rendezvous solely to take a stable pre-work snapshot.
	 * Measured work and overlap are counted only after release. */
	stop = jiffies + 2 * HZ;
	while (!smp_load_acquire(&q->go)) {
		KA_CHECK(time_before(jiffies, stop));
		cpu_relax();
	}
	q->begin = ktime_get_ns();
	cpu = task_sched_runtime(current);
	q->work = ka_work(count, &q->gap, q->begin);
	q->cpu = task_sched_runtime(current) - cpu;
	q->end = ktime_get_ns();
	KA_CHECK(atomic_dec_return(&inside) >= 0);
	if (typed)
		proj63_thread_reader_read_unlock(&ka_typed);
	else
		up_read(target);
	q->dropped = ktime_get_ns();
}

static void write_once_work(struct read_sample *s)
{
	int rc = 0;

	s->h_try = ktime_get_ns();
	if (typed)
		proj63_thread_reader_write_lock(&ka_typed);
	else if (cfg.flag & SIGNAL)
		rc = down_write_killable(target);
	else
		down_write(target);
	s->h_return = ktime_get_ns();
	s->h_rc = -rc;
	if (!rc) {
		KA_CHECK(atomic_cmpxchg(&inside, 0, 100) == 0);
		KA_CHECK(atomic_read(&target->rwbase.readers) == WRITER_BIAS);
		KA_CHECK(rt_mutex_owner(&target->rwbase.rtmutex) == current);
		KA_CHECK(atomic_cmpxchg(&inside, 100, 0) == 100);
		if (typed)
			proj63_thread_reader_write_unlock(&ka_typed);
		else
			up_write(target);
		s->h_drop = ktime_get_ns();
	}
	flush_signals(current);
}

static int participant(void *arg)
{
	int id = (long)arg;
	u32 i;

	if (id == WR && (cfg.flag & SIGNAL))
		allow_signal(typed ? SIGUSR1 : SIGKILL);
	complete(&act[id].ready);
	for (i = 0; i < cfg.n + cfg.warm; ++i) {
		struct read_sample *s = &samples[i];

		ka_wait(&act[id].work);
		KA_CHECK(READ_ONCE(live) == s);
		s->usage[id] = ka_usage_now();
		if (id <= R2)
			read_once_work(s, id);
		else if (id == WR)
			write_once_work(s);
		else if (id == B0) {
			s->m0_start = ktime_get_ns();
			s->m0_work = ka_work(cfg.bg, &s->m0_gap, s->m_go);
			s->m0_end = ktime_get_ns();
		} else {
			s->m1_start = ktime_get_ns();
			s->m1_work = ka_work(cfg.bg, &s->m1_gap, s->m_go);
			s->m1_end = ktime_get_ns();
		}
		ka_restored();
		ka_usage_diff(&s->usage[id]);
		complete(&act[id].done);
	}
	return 0;
}

static bool writers_edge(int i)
{
	struct task_struct *p = act[i].task;

	return READ_ONCE(p->prio) == 19 && ka_class(p) == KA_RT &&
	       ka_edge(act[WR].task, &bank->slots[i].guard, p);
}

static void one_round(struct read_sample *s)
{
	unsigned long stop = jiffies + 3 * HZ;
	int i, chosen;
	bool early = cfg.flag & EARLY;

	WRITE_ONCE(live, s);
	for (i = R0; i <= R2; ++i) {
		struct rstate *q = &s->r[i];

		if (!present(i))
			continue;
		complete(&act[i].work);
		while (!smp_load_acquire(&q->held)) {
			KA_CHECK(time_before(jiffies, stop));
			cpu_relax();
		}
		if (i < R2) {
			struct proj63_rwsem_reader *slot = &bank->slots[i];

			KA_CHECK(READ_ONCE(slot->task) == act[i].task);
			KA_CHECK(rt_mutex_owner(&slot->guard) == act[i].task);
			q->tid = slot->task->pid;
			q->guard_owner = rt_mutex_owner(&slot->guard)->pid;
			q->depth = slot->depth;
			KA_CHECK(q->depth == 1);
		}
	}
	KA_CHECK(atomic_read(&target->rwbase.readers) == READER_BIAS + 2 + present(R2));
	if (early) {
		smp_store_release(&s->r[1].go, ktime_get_ns());
		ka_wait(&act[R1].done);
		KA_CHECK(!READ_ONCE(bank->slots[1].task));
	}
	s->m_go = ktime_get_ns();
	for (i = B0; i <= B1; ++i) {
		if (!present(i))
			continue;
		complete(&act[i].work);
		if (rtprio(i)) {
			u64 *started = i == B0 ? &s->m0_start : &s->m1_start;
			while (!READ_ONCE(*started)) {
				KA_CHECK(time_before(jiffies, stop));
				cpu_relax();
			}
		}
	}
	complete(&act[WR].work);
	for (;;) {
		if (writers_edge(R0)) {
			chosen = R0;
			break;
		}
		if (writers_edge(R1)) {
			chosen = R1;
			break;
		}
		KA_CHECK(time_before(jiffies, stop));
		cpu_relax();
	}
	if ((cfg.flag & SIGNAL) && !typed)
		while (READ_ONCE(act[WR].task->on_cpu) || READ_ONCE(act[WR].task->on_rq)) {
			KA_CHECK(time_before(jiffies, stop));
			cpu_relax();
		}
	s->h_guard = chosen;
	s->h_cpu = READ_ONCE(act[WR].task->on_cpu);
	s->count = atomic_read(&target->rwbase.readers);
	s->h_owner = rt_mutex_owner(&target->rwbase.rtmutex) == act[WR].task;
	KA_CHECK(s->count == 2 + present(R2) - early && s->h_owner);
	for (i = R0; i <= R2; ++i) {
		struct task_struct *p = act[i].task;
		struct rstate *q = &s->r[i];

		if (!present(i) || (early && i == R1))
			continue;
		q->class = ka_class(p);
		q->prio = READ_ONCE(p->prio);
		q->on_cpu = READ_ONCE(p->on_cpu);
		q->on_rq = READ_ONCE(p->on_rq);
		if (i < R2)
			KA_CHECK(rt_mutex_owner(&bank->slots[i].guard) == p &&
				 READ_ONCE(bank->slots[i].task) == p);
		if (!(cfg.flag & ASSIST) && i != chosen)
			KA_CHECK(q->prio == 120 && q->class == ka_class(current));
	}
	s->m0_queue = present(B0) && READ_ONCE(act[B0].task->on_rq);
	s->m1_queue = present(B1) && READ_ONCE(act[B1].task->on_rq);
	s->observed = ktime_get_ns();
	if (cfg.flag & SIGNAL) {
		s->sig = ktime_get_ns();
		KA_CHECK(!send_sig(typed ? SIGUSR1 : SIGKILL, act[WR].task, 1));
		if (!typed) {
			ka_wait(&act[WR].done);
			KA_CHECK(s->h_rc == EINTR && !act[WR].task->pi_blocked_on);
		}
	}
	s->allow = ktime_get_ns();
	for (i = R0; i <= R2; ++i)
		if (present(i) && !(early && i == R1))
			smp_store_release(&s->r[i].go, s->allow);
	for (i = 0; i < N; ++i)
		if (present(i) && !(early && i == R1) &&
		    !(i == WR && (cfg.flag & SIGNAL) && !typed))
			ka_wait(&act[i].done);
	WRITE_ONCE(live, NULL);
	KA_CHECK(!atomic_read(&inside) && atomic_read(&target->rwbase.readers) == READER_BIAS);
	KA_CHECK(!rt_mutex_base_is_locked(&target->rwbase.rtmutex));
	for (i = R0; i < R2; ++i) {
		KA_CHECK(!READ_ONCE(bank->slots[i].task));
		KA_CHECK(!rt_mutex_base_is_locked(&bank->slots[i].guard));
	}
	KA_CHECK(s->h_rc == ((!typed && (cfg.flag & SIGNAL)) ? EINTR : 0));
}

/* One-time identity declaration before publication. This is a real,
 * referenced client task, never a declaration that it is competing. */
noinline bool ka_register_load(struct rw_semaphore *sem, struct task_struct *p)
{
	barrier_data(sem);
	barrier_data(p);
	return sem == target && p->nr_cpus_allowed == 1 && task_cpu(p) > 0 &&
	       task_cpu(p) < 3 && (p == act[B0].task || p == act[B1].task);
}

void ka_reader_run(void)
{
	u32 i;
	u64 t, cost = 0, jobs = 0, stop = 0;
	bool service = cfg.flag & ASSIST;
	bool clocks = !IS_ENABLED(KA_DIAG) || cfg.warm;

	KA_CHECK(!(cfg.flag & ~31) && !((cfg.flag & EARLY) && (cfg.flag & ANON)));
	typed = cfg.kind == 9;
	if (!typed && (cfg.flag & SIGNAL))
		KA_CHECK(present(B0) && cfg.bg >= 6500000);
	if (typed) {
		proj63_thread_rwlock_reader_init(&ka_typed);
		target = &ka_typed.backend;
		bank = &ka_typed.bank;
	} else {
		init_rwsem_reader_pi(&ka_sem, &separate);
		target = &ka_sem;
		bank = &separate;
	}
	if (service) {
		t = ktime_get_ns();
		KA_CHECK(!(typed ? proj63_guard_assist_start(&ka_typed, 5) :
			   proj63_rwsem_assist_start(target, bank, 5)));
		cost = ktime_get_ns() - t;
	}
	pr_info("KA_READERS type=%s public=%px sem=%px bank=%px g0=%px g1=%px service=%u\n",
		typed ? "typed" : "rwsem", typed ? (void *)&ka_typed : (void *)target,
		target, bank, &bank->slots[0].guard, &bank->slots[1].guard, service);
	for (i = 0; i < N; ++i) {
		struct task_struct *p;

		if (!present(i))
			continue;
		init_completion(&act[i].ready);
		init_completion(&act[i].work);
		init_completion(&act[i].done);
		p = act[i].task = ka_start(participant, (void *)(long)i, home[i], rtprio(i), role[i]);
		ka_wait(&act[i].ready);
		if (i == B0 || i == B1)
			KA_CHECK(ka_register_load(target, p));
		KA_CHECK(ka_class(p) == (rtprio(i) ? KA_RT : ka_class(current)));
		pr_info("KA_ACTOR role=%s tid=%d birth=%llu normal=%d class=%u cpu=%d\n",
			role[i], p->pid, p->start_boottime, p->normal_prio, ka_class(p), home[i]);
	}
	KA_CHECK(!register_trace_sched_switch(switched, NULL));
	KA_CHECK(!register_trace_sched_pi_setprio(change, NULL));
	if (clocks)
		ka_clocks(0);
	for (i = 0; i < cfg.n + cfg.warm; ++i) {
		samples[i].index = i;
		samples[i].warm = i < cfg.warm;
		one_round(&samples[i]);
	}
	if (clocks)
		ka_clocks(1);
	if (service) {
		unsigned long deadline = jiffies + HZ;
		while (READ_ONCE(service_in)) {
			KA_CHECK(time_before(jiffies, deadline));
			usleep_range(50,100);
		}
	}
	unregister_trace_sched_pi_setprio(change, NULL);
	unregister_trace_sched_switch(switched, NULL);
	tracepoint_synchronize_unregister();
	for (i = 0; i < N; ++i)
		if (present(i))
			KA_CHECK(!kthread_stop_put(act[i].task));
	if (service) {
		t = ktime_get_ns();
		jobs = typed ? proj63_guard_assist_stop(&ka_typed) : proj63_rwsem_assist_stop(target, bank);
		stop = ktime_get_ns() - t;
	}
	KA_CHECK(!bank->progress.assist);
	i = cfg.n + cfg.warm;
	pr_info("KA_SERVICE_CPU tid=%u slices=%llu runtime=%llu\n", service_tid, service_runs, service_cpu_ns);
	pr_info("KA_SERVICE configured=%u start_ns=%llu stop_ns=%llu jobs=%llu clean=1\n",
		service, cost, stop, jobs);
	pr_info("KA_DUMP readers addr=%llx bytes=%zu rows=%u stride=%zu\n",
		(u64)__pa(samples), i * sizeof(*samples), i, sizeof(*samples));
}
