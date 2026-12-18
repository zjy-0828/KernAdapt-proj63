// SPDX-License-Identifier: GPL-2.0-only
/* Codex-assisted, adapted from latency16/{chain_check,bench}.c and the
 * cooperation cancellation fixture. Linux's mutex, waiter tree and priorities
 * are read under their established contracts. There is no synthetic donation. */
#include "lab.h"

enum { L, X, H, D, M, WORKERS };
enum { CANCEL = 1, HANDOFF, WITHDRAW, RETAIN, ORDINARY, EMPTY };
static const int cpu[WORKERS] = {1, 2, 3, 4, 1};
static const int fifo[WORKERS] = {0, 0, 80, 50, 0};
static const char *const names[WORKERS] = {"L", "X", "H", "D", "M"};
#define A (&ka_lock_a)
#define B (&ka_lock_b)

struct actor {
	struct task_struct *task;
	struct completion ready, start, done;
	int role;
	u32 first, last;
};
struct sample {
	u64 index, warm, l_held, x_b_held, h_try, h_block, h_signal, h_return, h_drop;
	u64 x_try, x_block, x_sleep, x_sleep_cpu, x_switch, x_switch_cpu, x_switch_class, x_wake_mask;
	u64 d_try, d_block, d_signal, d_return, h_rc, d_rc;
	u64 prio_l, prio_x, cls_l, cls_x, after_l, after_x, ac_l, ac_x, steady_l, steady_x;
	u64 sc_l, sc_x, l_allow, l_start, l_end, l_drop, x_got, x_got_cpu, x_end, x_drop, x_b_drop;
	u64 l_work, l_gap, x_sum, m_go, m_start, m_end, m_work, m_gap;
	u64 pi_up, pi_down, other_change, x_sleep_count;
	struct ka_usage usage[WORKERS];
};
static struct sample rows[KA_MAX] __aligned(PAGE_SIZE);
static struct sample *live;
static struct actor actor[WORKERS];
static DECLARE_COMPLETION(held);
static DECLARE_COMPLETION(allowed);
static atomic_t inside_a, inside_b;
static unsigned int hot[16384];
static bool chain;
static u64 premature[WORKERS];
static unsigned int normal_class;

static bool used(int role)
{
	switch (role) {
	case H: return cfg.kind != ORDINARY;
	case D: return cfg.kind == RETAIN;
	case X: return cfg.kind != EMPTY;
	case M: return cfg.bg != 0;
	default: return true;
	}
}

/* Independent of BPF. Fields refer to the first real switch after sleeping
 * on A. Never use select_cpu or the return from mutex_lock as a proxy. */
static void notrace on_switch(void *arg, bool preempt, struct task_struct *prev,
			      struct task_struct *next, unsigned int state)
{
	struct sample *s = READ_ONCE(live);
	struct task_struct *x = READ_ONCE(actor[X].task);

	if (!s)
		return;
	/* A wakeup can still show both on_rq and on_cpu clear. Pair the
	 * actual switch on this iteration with the controller's acquire. */
	if (!preempt && (state & TASK_INTERRUPTIBLE) && READ_ONCE(prev->pi_blocked_on)) {
		if (prev == READ_ONCE(actor[H].task) && READ_ONCE(s->h_try) && !READ_ONCE(s->h_block))
			smp_store_release(&s->h_block, ktime_get_ns());
		if (prev == READ_ONCE(actor[D].task) && READ_ONCE(s->d_try) && !READ_ONCE(s->d_block))
			smp_store_release(&s->d_block, ktime_get_ns());
	}
	if (!x || !READ_ONCE(s->x_try) || READ_ONCE(s->x_got))
		return;
	if (prev == x && !preempt && (state & TASK_UNINTERRUPTIBLE) &&
	    READ_ONCE(prev->pi_blocked_on)) {
		s->x_sleep_count++;
		if (!s->x_sleep) {
			s->x_sleep_cpu = raw_smp_processor_id();
			smp_store_release(&s->x_sleep, ktime_get_ns());
		}
	}
	if (next == x && s->x_sleep && !s->x_switch) {
		s->x_switch_cpu = raw_smp_processor_id();
		s->x_switch_class = ka_class(next);
		s->x_wake_mask = cpumask_bits(next->cpus_ptr)[0];
		s->x_switch = ktime_get_ns();
	}
}

static void notrace on_pi(void *arg, struct task_struct *p, struct task_struct *donor)
{
	struct sample *s = READ_ONCE(live);
	int prio;

	if (!s || (p != actor[L].task && p != actor[X].task))
		return;
	prio = donor ? min(donor->prio, p->normal_prio) : p->normal_prio;
	if (prio < p->prio)
		s->pi_up++;
	else if (prio > p->prio)
		s->pi_down++;
	else
		s->other_change++;
}

static void enter(struct mutex *m)
{
	KA_CHECK(rt_mutex_owner(&m->rtmutex) == current);
	KA_CHECK(!atomic_cmpxchg(m == A ? &inside_a : &inside_b, 0, current->pid));
}
static void leave(struct mutex *m)
{
	KA_CHECK(rt_mutex_owner(&m->rtmutex) == current);
	KA_CHECK(atomic_cmpxchg(m == A ? &inside_a : &inside_b, current->pid, 0) == current->pid);
	mutex_unlock(m);
}

static void owner(struct sample *s)
{
	u32 i;

	if (cfg.trylock)
		KA_CHECK(mutex_trylock(A));
	else
		mutex_lock(A);
	enter(A);
	s->l_held = ktime_get_ns();
	complete(&held);
	ka_wait(&allowed);
	s->l_start = ktime_get_ns();
	if (cfg.bg) {
		s->m_go = ktime_get_ns();
		complete(&actor[M].start);
	}
	s->l_work = ka_work(cfg.work, &s->l_gap, s->l_start);
	for (i = 0; i < cfg.hot; ++i)
		hot[i] = (u32)s->l_work + i;
	s->l_end = ktime_get_ns();
	leave(A);
	s->l_drop = ktime_get_ns();
}
static void successor(struct sample *s)
{
	u64 sum = 0;
	u32 i;

	ka_pin(1u << cpu[X]);
	ka_pin(cfg.mask);
	if (chain) {
		mutex_lock(B);
		enter(B);
		s->x_b_held = ktime_get_ns();
	}
	s->x_try = ktime_get_ns();
	mutex_lock(A);
	s->x_got = ktime_get_ns();
	s->x_got_cpu = raw_smp_processor_id();
	enter(A);
	for (i = 0; i < cfg.hot; ++i)
		sum += hot[i];
	s->x_sum = sum;
	s->x_end = ktime_get_ns();
	leave(A);
	s->x_drop = ktime_get_ns();
	if (chain) {
		leave(B);
		s->x_b_drop = ktime_get_ns();
	}
}
static void donor(struct sample *s, int id)
{
	struct mutex *lock = chain ? B : A;
	int rc;

	if (id == H)
		s->h_try = ktime_get_ns();
	else
		s->d_try = ktime_get_ns();
	rc = mutex_lock_interruptible(lock);
	if (id == H) {
		s->h_return = ktime_get_ns();
		s->h_rc = -rc;
	} else {
		s->d_return = ktime_get_ns();
		s->d_rc = -rc;
	}
	if (!rc) {
		enter(lock);
		leave(lock);
		s->h_drop = ktime_get_ns();
	}
	flush_signals(current);
}
static int worker(void *arg)
{
	struct actor *p = arg;
	u32 i;

	if (p->role == H || p->role == D)
		allow_signal(SIGUSR1);
	complete(&p->ready);
	for (i = p->first; i < p->last; i++) {
		struct sample *s = &rows[i];
		struct ka_usage *u = &s->usage[p->role];

		ka_wait(&p->start);
		KA_CHECK(s == READ_ONCE(live));
		*u = ka_usage_now();
		switch (p->role) {
		case L: owner(s); break;
		case X: successor(s); break;
		case H: case D: donor(s, p->role); break;
		case M:
			s->m_start = ktime_get_ns();
			s->m_work = ka_work(cfg.bg, &s->m_gap, s->m_go);
			s->m_end = ktime_get_ns();
			break;
		}
		ka_restored();
		ka_usage_diff(u);
		complete(&p->done);
	}
	return 0;
}

static void blocked(int id, struct mutex *m, int owner_id, u64 *stamp)
{
	struct task_struct *p = actor[id].task;
	u64 *switched = id == X ? &live->x_sleep : stamp;
	unsigned long end = jiffies + 5 * HZ;

	while (READ_ONCE(p->on_cpu) || READ_ONCE(p->on_rq) ||
	       !ka_edge(p, &m->rtmutex, actor[owner_id].task)) {
		KA_CHECK(time_before(jiffies, end));
		cpu_relax();
	}
	if (!smp_load_acquire(switched))
		premature[id]++;
	while (!smp_load_acquire(switched) ||
	       smp_load_acquire(&p->on_cpu) || READ_ONCE(p->on_rq)) {
		KA_CHECK(time_before(jiffies, end));
		cpu_relax();
	}
	KA_CHECK(ka_edge(p, &m->rtmutex, actor[owner_id].task));
	if (id == X)
		*stamp = ktime_get_ns();
}
static void start_donor(int id, u64 *stamp)
{
	complete(&actor[id].start);
	blocked(id, chain ? B : A, chain ? X : L, stamp);
}
static void cancel_donor(int id, u64 *stamp)
{
	*stamp = ktime_get_ns();
	KA_CHECK(!send_sig(SIGUSR1, actor[id].task, 1));
	ka_wait(&actor[id].done);
}
static void snapshot(u64 *pl, u64 *px, u64 *cl, u64 *cx, int priority, bool x)
{
	struct task_struct *l = actor[L].task, *t = actor[X].task;

	*pl = READ_ONCE(l->prio);
	*cl = ka_class(l);
	if (*pl != priority || *cl != (priority < 100 ? KA_RT : normal_class))
		pr_err("KA_SNAPSHOT row=%llu expected=%d pl=%llu cl=%llu px=%d cx=%d hs=%llu hr=%llu ds=%llu dr=%llu\n",
			live->index, priority, *pl, *cl, t ? t->prio : -1, t ? ka_class(t) : 0,
			live->h_block, live->h_return, live->d_block, live->d_return);
	KA_CHECK(*pl == priority && *cl == (priority < 100 ? KA_RT : normal_class));
	if (x) {
		int expected = chain ? priority : t->normal_prio;
		*px = READ_ONCE(t->prio);
		*cx = ka_class(t);
		KA_CHECK(*px == expected && *cx == (expected < 100 ? KA_RT : normal_class));
		KA_CHECK(ka_edge(t, &A->rtmutex, l));
	}
}
static void run_one(struct sample *s)
{
	int norm = actor[L].task->normal_prio;
	int high = cfg.kind == ORDINARY ? norm : 19;
	int remain = cfg.kind == HANDOFF ? 19 : cfg.kind == RETAIN ? 49 : norm;
	unsigned long timeout;

	if (cfg.reuse) {
		KA_CHECK(!atomic_read(&inside_a) && !atomic_read(&inside_b));
		mutex_destroy(A);
		mutex_init(A);
		mutex_destroy(B);
		mutex_init(B);
	}
	WRITE_ONCE(live, s);
	complete(&actor[L].start);
	ka_wait(&held);
	timeout = jiffies + HZ;
	while (READ_ONCE(actor[L].task->on_cpu)) {
		KA_CHECK(time_before(jiffies, timeout));
		cpu_relax();
	}
	if (!chain && used(H)) {
		start_donor(H, &s->h_block);
		KA_CHECK(actor[L].task->prio == 19 && ka_class(actor[L].task) == KA_RT);
	}
	if (used(X)) {
		complete(&actor[X].start);
		blocked(X, A, L, &s->x_block);
		KA_CHECK(s->x_sleep && s->x_sleep <= s->x_block);
	}
	if (chain)
		start_donor(H, &s->h_block);
	if (used(D))
		start_donor(D, &s->d_block);
	snapshot(&s->prio_l, &s->prio_x, &s->cls_l, &s->cls_x, high, used(X));
	if (used(H) && cfg.kind != HANDOFF) {
		cancel_donor(H, &s->h_signal);
		KA_CHECK(s->h_rc == EINTR);
	}
	snapshot(&s->after_l, &s->after_x, &s->ac_l, &s->ac_x, remain, used(X));
	if (used(D)) {
		KA_CHECK(ka_edge(actor[D].task, &B->rtmutex, actor[X].task));
		cancel_donor(D, &s->d_signal);
		KA_CHECK(s->d_rc == EINTR);
	}
	if (cfg.pause)
		msleep(cfg.pause);
	snapshot(&s->steady_l, &s->steady_x, &s->sc_l, &s->sc_x,
		 cfg.kind == HANDOFF ? 19 : norm, used(X));
	s->l_allow = ktime_get_ns();
	complete(&allowed);
	ka_wait(&actor[L].done);
	if (used(X)) {
		ka_wait(&actor[X].done);
		KA_CHECK(s->x_switch && s->x_switch <= s->x_got && s->x_got < s->x_drop);
		KA_CHECK((cfg.mask & BIT(s->x_switch_cpu)) && (cfg.mask & BIT(s->x_got_cpu)));
	}
	if (cfg.kind == HANDOFF) {
		ka_wait(&actor[H].done);
		KA_CHECK(!s->h_rc && s->h_return >= s->x_drop && s->h_drop);
	}
	if (used(M))
		ka_wait(&actor[M].done);
	WRITE_ONCE(live, NULL);
	KA_CHECK(!mutex_is_locked(A) && !mutex_is_locked(B));
	KA_CHECK(!atomic_read(&inside_a) && !atomic_read(&inside_b));
	KA_CHECK(!used(H) || (s->pi_up && s->pi_down));
}

static void make_actors(u32 first)
{
	int j;

	for (j = 0; j < WORKERS; ++j) {
		struct actor *p = &actor[j];
		struct task_struct *t;

		if (!used(j))
			continue;
		init_completion(&p->ready);
		init_completion(&p->start);
		init_completion(&p->done);
		p->role = j;
		p->first = first;
		p->last = cfg.flag ? first + 1 : cfg.n + cfg.warm;
		t = p->task = ka_start(worker, p, cpu[j], fifo[j], names[j]);
		ka_wait(&p->ready);
		pr_info("KA_ACTOR role=%s tid=%d birth=%llu normal=%d class=%u cpu=%u first=%u\n",
			names[j], t->pid, t->start_boottime, t->normal_prio, ka_class(t), cpu[j], first);
		KA_CHECK(ka_class(t) == (fifo[j] ? KA_RT : normal_class));
	}
}

static void stop_actors(void)
{
	int j;

	for (j = 0; j < WORKERS; ++j)
		if (used(j)) {
			struct task_struct *t = actor[j].task;

			WRITE_ONCE(actor[j].task, NULL);
			KA_CHECK(!kthread_stop_put(t));
		}
}

void ka_mutex_run(void)
{
	u32 i;
	bool clock_check = !IS_ENABLED(KA_DIAG) || cfg.warm;

	chain = cfg.kind >= HANDOFF && cfg.kind <= RETAIN;
	normal_class = ka_class(current);
	KA_CHECK(normal_class == KA_EXT || normal_class == KA_FAIR);
	pr_info("KA_LOCK a=%px ab=%px b=%px bb=%px\n", A, &A->rtmutex, B, &B->rtmutex);
	KA_CHECK(!cfg.flag || (IS_ENABLED(KA_DIAG) && cfg.flag == 1 && cfg.n <= 16 && !cfg.warm));
	make_actors(0);
	KA_CHECK(!register_trace_sched_switch(on_switch, NULL));
	KA_CHECK(!register_trace_sched_pi_setprio(on_pi, NULL));
	if (clock_check)
		ka_clocks(0);
	for (i = 0; i < cfg.n + cfg.warm; ++i) {
		rows[i].index = i;
		rows[i].warm = i < cfg.warm;
		run_one(&rows[i]);
		if (cfg.flag && i + 1 < cfg.n) {
			stop_actors();
			make_actors(i + 1);
		}
	}
	if (clock_check)
		ka_clocks(1);
	unregister_trace_sched_pi_setprio(on_pi, NULL);
	unregister_trace_sched_switch(on_switch, NULL);
	tracepoint_synchronize_unregister();
	stop_actors();
	pr_info("KA_SYNC early_x=%llu early_h=%llu early_d=%llu\n", premature[X], premature[H], premature[D]);
	pr_info("KA_DUMP samples addr=%llx bytes=%zu rows=%u stride=%zu\n",
		(u64)__pa(rows), i * sizeof(*rows), i, sizeof(*rows));
}
