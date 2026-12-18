// SPDX-License-Identifier: GPL-2.0-only
/* Codex-assisted sustained load on the very same public F mutex as same_lock.c.
 * Independent ordinary clients, a periodic FIFO80 client, and CPU competition.
 * No cancellation, coordination inside A, helper or synthetic inheritance.
 */
#include "lab.h"
enum { L, X, Y, H, M, ALL };
#define A (&ka_lock_a)
#define LIMIT 32768
static const char *const names[ALL] = { "L", "X", "Y", "H", "M" };
static const char *const files[ALL] = { "sl", "sx", "sy", "sh", "sm" };
static const unsigned int home[ALL] = { 1, 2, 4, 3, 1 };

struct request {
	u64 planned, request, slept, owner, sw, got, finish, done, serial;
	u64 prev_cpu, sleep_cpu, sw_cpu, cpu, end_cpu, cls, end_cls, prio, end_prio;
	u64 fast, sum, work, gap, pi_up, pi_down, sleeps, sw_class;
	struct ka_usage usage;
};
struct pulse { u64 begin, end, work, gap; };
struct client {
	struct task_struct *task;
	struct completion ready, done;
	struct request *live;
	unsigned int id, mask, total, skipped;
	struct ka_usage usage;
};
static struct client client[ALL];
static struct request data[H+1][LIMIT] __aligned(PAGE_SIZE);
static struct pulse pulses[2*LIMIT] __aligned(PAGE_SIZE);
static DECLARE_COMPLETION(go);
static u64 begin_ns, end_ns, seq;
static u32 payload[16384];
static atomic_t in_cs;
static bool enabled(int id)
{
	return id == H ? cfg.pause : id == M ? cfg.bg : true;
}

static void notrace observe_switch(void *arg, bool preempt, struct task_struct *prev,
				   struct task_struct *next, unsigned int state)
{
	int id, k;

	for (id = 0; id <= H; ++id) {
		struct client *c = &client[id];
		struct request *r = READ_ONCE(c->live);

		if (!r || READ_ONCE(r->got) || !READ_ONCE(r->request))
			continue;
		if (prev == c->task && !preempt && state && READ_ONCE(prev->pi_blocked_on)) {
			struct task_struct *holder = rt_mutex_owner(&A->rtmutex);

			r->sleeps++;
			if (!r->slept) {
				for (k = 0; k <= H; ++k)
					if (holder && holder == client[k].task)
						r->owner = holder->pid;
				r->sleep_cpu = raw_smp_processor_id();
				r->slept = ktime_get_ns();
			}
		}
		if (next == c->task && r->slept && !r->sw) {
			r->sw_cpu = raw_smp_processor_id();
			r->sw_class = ka_class(next);
			r->sw = ktime_get_ns();
		}
	}
}
static void notrace observe_pi(void *arg, struct task_struct *p, struct task_struct *donor)
{
	int id;

	for (id = 0; id < H; ++id) {
		struct request *r = READ_ONCE(client[id].live);
		int prio;

		if (p != client[id].task || !r)
			continue;
		prio = donor ? min(donor->prio, p->normal_prio) : p->normal_prio;
		if (prio < p->prio)
			r->pi_up++;
		if (prio > p->prio)
			r->pi_down++;
	}
}
static void until_ns(u64 deadline)
{
	while (ktime_get_ns() < deadline) {
		ktime_t when = ns_to_ktime(deadline);

		set_current_state(TASK_UNINTERRUPTIBLE);
		schedule_hrtimeout(&when, HRTIMER_MODE_ABS);
	}
}

static void transact(struct client *c, struct request *r, u64 planned)
{
	u64 sum = 0;
	u32 i;

	r->planned = planned;
	r->usage = ka_usage_now();
	r->prev_cpu = raw_smp_processor_id();
	WRITE_ONCE(c->live, r);
	r->request = ktime_get_ns();
	if (c->id == H)
		KA_CHECK(!mutex_lock_interruptible(A));
	else if (cfg.trylock && mutex_trylock(A))
		r->fast = 1;
	else
		mutex_lock(A);
	r->got = ktime_get_ns();
	r->cpu = raw_smp_processor_id();
	r->cls = ka_class(current);
	r->prio = current->prio;
	KA_CHECK(rt_mutex_owner(&A->rtmutex) == current);
	KA_CHECK(!atomic_cmpxchg(&in_cs, 0, current->pid));
	r->serial = ++seq;
	for (i = 0; i < cfg.hot; i++) {
		sum += payload[i];
		payload[i] = r->serial + i;
	}
	r->sum = sum;
	r->work = ka_work(c->id == H ? cfg.work / 8 : cfg.work, &r->gap, r->got);
	r->end_cpu = raw_smp_processor_id();
	r->end_cls = ka_class(current);
	r->end_prio = current->prio;
	r->finish = ktime_get_ns();
	KA_CHECK(atomic_cmpxchg(&in_cs, current->pid, 0) == current->pid);
	mutex_unlock(A);
	r->done = ktime_get_ns();
	WRITE_ONCE(c->live, NULL);
	ka_usage_diff(&r->usage);
	KA_CHECK(current->prio == current->normal_prio);
}
static int run_client(void *arg)
{
	struct client *c = arg;
	u64 next, period = (u64)cfg.pause * NSEC_PER_MSEC;

	ka_pin(c->mask);
	complete(&c->ready);
	ka_wait(&go);
	next = begin_ns + (c->id == H ? period / 2 : 0);
	until_ns(next);
	c->usage = ka_usage_now();
	while (ktime_get_ns() < end_ns) {
		if (c->id == M) {
			struct pulse *p;

			KA_CHECK(c->total < ARRAY_SIZE(pulses));
			p = &pulses[c->total++];
			p->begin = ktime_get_ns();
			p->work = ka_work(cfg.bg, &p->gap, p->begin);
			p->end = ktime_get_ns();
			continue;
		}
		KA_CHECK(c->total < LIMIT);
		transact(c, &data[c->id][c->total++], next);
		if (c->id == H) {
			next += period;
			while (next < end_ns && next <= ktime_get_ns()) {
				next += period;
				++c->skipped;
			}
			if (next >= end_ns)
				break;
			until_ns(next);
		} else {
			/* Identical closed-loop think work for all ordinary clients. */
			u64 peak;

			ka_work(cfg.flag, &peak, ktime_get_ns());
			next = ktime_get_ns();
		}
	}
	ka_usage_diff(&c->usage);
	ka_restored();
	complete(&c->done);
	return 0;
}

void ka_stream_run(void)
{
	unsigned int i, total = 0;
	u32 ordinary = ka_class(current);

	KA_CHECK(cfg.window && cfg.flag<=100000000 && cfg.work >= 100000 &&
		 !cfg.warm && !cfg.reuse && (cfg.mask & BIT(2)));
	pr_info("KA_LOCK a=%px ab=%px b=%px bb=%px\n", A, &A->rtmutex, &ka_lock_b, &ka_lock_b.rtmutex);
	for (i=0; i<cfg.hot; i++)
		payload[i]=i;
	for (i=0; i<ALL; ++i) {
		struct client *c = &client[i];
		struct task_struct *t;

		if (!enabled(i))
			continue;
		c->id = i;
		c->mask = i == X ? cfg.mask : i == Y ? ((cfg.mask & ~BIT(2)) | BIT(4)) : BIT(home[i]);
		init_completion(&c->ready);
		init_completion(&c->done);
		t = c->task = ka_start(run_client, c, home[i], i==H ? 80 : 0, names[i]);
		ka_wait(&c->ready);
		KA_CHECK(ka_class(t) == (i==H ? KA_RT : ordinary));
		pr_info("KA_ACTOR role=%s tid=%d birth=%llu normal=%d class=%u mask=%u\n",
			names[i], t->pid, t->start_boottime, t->normal_prio, ka_class(t), c->mask);
	}
	KA_CHECK(!register_trace_sched_switch(observe_switch,NULL));
	KA_CHECK(!register_trace_sched_pi_setprio(observe_pi,NULL));
	if (!IS_ENABLED(KA_DIAG))
		ka_clocks(0);
	begin_ns = ktime_get_ns() + 20000000;
	end_ns = begin_ns + (u64)cfg.window * NSEC_PER_SEC;
	complete_all(&go);
	for (i=0; i<ALL; ++i)
		if (enabled(i))
			KA_CHECK(wait_for_completion_timeout(&client[i].done, (cfg.window + 10)*HZ));
	if (!IS_ENABLED(KA_DIAG))
		ka_clocks(1);
	unregister_trace_sched_pi_setprio(observe_pi,NULL);
	unregister_trace_sched_switch(observe_switch,NULL);
	tracepoint_synchronize_unregister();
	KA_CHECK(!atomic_read(&in_cs) && !mutex_is_locked(A));
	for (i=0; i<ALL; ++i) {
		struct client *c = &client[i];
		u64 phys;
		size_t stride;

		if (!enabled(i))
			continue;
		KA_CHECK(!kthread_stop_put(c->task) && c->total);
		if (i==M) {
			phys=__pa(pulses);
			stride=sizeof(*pulses);
		} else {
			phys=__pa(data[i]);
			stride=sizeof(struct request);
			total+=c->total;
		}
		pr_info("KA_USAGE role=%s cpu=%llu switches=%llu migrations=%llu skipped=%u\n",
			names[i], c->usage.cpu, c->usage.switches, c->usage.migrations, c->skipped);
		pr_info("KA_DUMP %s addr=%llx bytes=%zu rows=%u stride=%zu\n",
			files[i], phys, c->total * stride, c->total, stride);
	}
	KA_CHECK(seq==total);
	pr_info("KA_WINDOW begin=%llu end=%llu requests=%u\n",begin_ns,end_ns,total);
}
