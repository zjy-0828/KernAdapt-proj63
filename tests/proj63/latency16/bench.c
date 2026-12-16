// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt proj63, AI-assisted Linux 6.18 guest-only experiment.
 * Work recurrence and clock checks follow Dot's classic/typed drafts.
 * No userspace, no logging or allocation between the measured endpoints.
 */
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/completion.h>
#include <linux/sched.h>
#include <linux/pid.h>
#include <linux/delay.h>
#include <linux/ktime.h>
#include <linux/hrtimer.h>
#include <linux/clocksource_ids.h>
#include <linux/mutex.h>
#include <linux/rtmutex.h>
#include <linux/rwsem.h>
#include <linux/spinlock.h>
#include <linux/io.h>
#include <uapi/linux/sched/types.h>
#ifdef CONFIG_PROJ63_RWLOCK_PI
#include <linux/proj63_thread_rwlock_reader.h>
#endif

enum family { MU, SEM, RW, RT };
enum mode { SOLO, INV, MULTI, CHAIN, WW, READ_W, W_READ, TWO, MIX, INV2 };
struct spec { int family, mode; };
static const struct spec cases[] = {
	{MU,SOLO}, {MU,INV}, {MU,MULTI}, {MU,CHAIN}, {MU,WW},
	{SEM,SOLO}, {SEM,WW}, {SEM,READ_W}, {SEM,W_READ}, {SEM,TWO},
	{SEM,MIX}, {SEM,INV}, {SEM,INV2},
	{RW,SOLO}, {RW,WW}, {RW,READ_W}, {RW,W_READ}, {RW,TWO},
	{RW,MIX}, {RW,INV}, {RW,INV2},
	{RT,SOLO}, {RT,INV}, {RT,WW},
	/* Mirror both placements: exactly one medium-priority interferer. */
	{SEM,INV2}, {SEM,INV2}, {RW,INV2}, {RW,INV2},
};
static unsigned int n, u = 10000, mask = 0xffffff, short_work = 32000,
	long_work = 320000, interference = 1500000, warm = 32;
#define PARAM(k, v) static int __init parse_##k(char *s) { \
	return !kstrtouint(s, 0, &v); } __setup("p63." #k "=", parse_##k)
PARAM(n,n);
PARAM(u,u);
PARAM(mask,mask);
PARAM(short,short_work);
PARAM(long,long_work);
PARAM(med,interference);
PARAM(warm,warm);

struct owner_record {
	u64 held, start, end, released, cpu, boosted, restored, sum;
};
struct record {
	u64 id, loops, seq, attempt, got, hpid, hcpu, obj;
	struct owner_record l[2];
	u64 xtry, xgot, xdrop, xcpu, xprio;
	u64 mstart[2], mend[2], msum[2], mcpu[2];
	u64 hdone, aftercpu, xsum;
	/* Explicit object identity and switch counters outside the H endpoints. */
	u64 lpid[2], lobj[2], lnv[2], lniv[2], ldelay[2];
	u64 xpid, xobj, xrestore, hrestore, hnv, hniv, hdelay;
};
static struct record data[110000] __aligned(4096);
static struct record *row;
static struct mutex primary, bridge;
static struct rt_mutex reference;
static struct rw_semaphore sem;
#ifdef CONFIG_PROJ63_RWSEM_PI
static struct proj63_rwsem_reader_bank bank;
#endif
#ifdef CONFIG_PROJ63_RWLOCK_PI
static struct proj63_thread_rwlock_reader typed;
#else
static rwlock_t typed;
#endif
static int kind, mode;
static unsigned int loops;

static atomic_t inside = ATOMIC_INIT(0);
enum role { L0, L1, X, M0, M1, H, ROLES };
static const int cpus[] = {1,2,4,1,2,3};
static const int priorities[] = {10,10,20,40,40,80};
struct worker {
	struct completion run, ready, done;
	struct task_struct *task;
} ____cacheline_aligned;
static struct worker workers[ROLES];
static noinline u32 burn(unsigned int count)
{
	u32 x = 1;
	while (count--) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r"(x));
	}
	return x;
}

static __always_inline void take(int k, bool read, bool second)
{
	switch (k) {
	case MU: mutex_lock(second ? &bridge : &primary); break;
	case RT: rt_mutex_lock(&reference); break;
	case SEM: if (read) down_read(&sem); else down_write(&sem); break;
	case RW:
#ifdef CONFIG_PROJ63_RWLOCK_PI
		if (read) proj63_thread_reader_read_lock(&typed);
		else proj63_thread_reader_write_lock(&typed);
#else
		if (read) read_lock(&typed); else write_lock(&typed);
#endif
		break;
	}
}

static __always_inline void drop(int k, bool read, bool second)
{
	switch (k) {
	case MU: mutex_unlock(second ? &bridge : &primary); break;
	case RT: rt_mutex_unlock(&reference); break;
	case SEM: if (read) up_read(&sem); else up_write(&sem); break;
	case RW:
#ifdef CONFIG_PROJ63_RWLOCK_PI
		if (read) proj63_thread_reader_read_unlock(&typed);
		else proj63_thread_reader_write_unlock(&typed);
#else
		if (read) read_unlock(&typed); else write_unlock(&typed);
#endif
		break;
	}
}

static void mark(bool read)
{
	int value = atomic_add_return(read ? 1 : 100, &inside);
	BUG_ON(read ? value > 2 : value != 100);
}
static void unmark(bool read)
{
	BUG_ON(atomic_sub_return(read ? 1 : 100, &inside) < 0);
}
static void gate(void)
{
	while (!smp_load_acquire(&row->attempt))
		cpu_relax();
}
static unsigned long target(bool second)
{
	if (kind == MU)
		return (unsigned long)(second ? &bridge : &primary);
	if (kind == SEM)
		return (unsigned long)&sem;
	if (kind == RW)
		return (unsigned long)&typed;
	return (unsigned long)&reference;
}
static void low(int i)
{
	struct owner_record *r = &row->l[i];
	bool read = mode == W_READ || mode == TWO || mode == INV2;

	unsigned long nv = current->nvcsw, niv = current->nivcsw;
	u64 delay = current->sched_info.run_delay;

	row->lpid[i] = task_pid_nr(current);
	row->lobj[i] = target(false);
	take(kind, read, false);
	mark(read);
	r->held = ktime_get_ns();
	r->cpu = raw_smp_processor_id();
	complete(&workers[i].ready);
	gate();
	r->start = ktime_get_ns();
	r->sum = burn(loops);
	r->boosted = READ_ONCE(current->prio);
	unmark(read);
	r->end = ktime_get_ns();
	drop(kind, read, false);
	r->released = ktime_get_ns();
	r->restored = READ_ONCE(current->prio);
	row->lnv[i] = current->nvcsw - nv;
	row->lniv[i] = current->nivcsw - niv;
	row->ldelay[i] = current->sched_info.run_delay - delay;
}
static void extra(void)
{
	bool read = mode == MIX;
	if (mode == CHAIN)
		mutex_lock(&bridge);
	row->xpid = task_pid_nr(current);
	row->xobj = target(false);
	row->xcpu = raw_smp_processor_id();
	complete(&workers[X].ready);
	smp_store_release(&row->xtry, ktime_get_ns());
	take(kind, read, false);
	row->xgot = ktime_get_ns();
	mark(read);
	row->xprio = READ_ONCE(current->prio);
	/* A real earlier request, with the same budget in every arm. */
	WRITE_ONCE(row->xsum, burn(loops));
	unmark(read);
	drop(kind, read, false);
	if (mode == CHAIN)
		mutex_unlock(&bridge);
	row->xdrop = ktime_get_ns();
	row->xrestore = READ_ONCE(current->prio);
}
static void medium(int i)
{
	row->mcpu[i] = raw_smp_processor_id();
	complete(&workers[M0+i].ready);
	gate();
	row->mstart[i] = ktime_get_ns();
	row->msum[i] = burn(interference);
	row->mend[i] = ktime_get_ns();
}
static void high(void)
{
	struct record *r = row;
	bool read = mode == READ_W, chain = mode == CHAIN;
	int k = kind;
	unsigned long nv = current->nvcsw, niv = current->nivcsw;
	u64 delay = current->sched_info.run_delay;

	r->hpid = task_pid_nr(current);
	r->hcpu = raw_smp_processor_id();
	r->obj = target(chain);
	/* Publish the timestamp itself as the go flag. No L can finish a
	 * short section before H timestamps its request, even if the H vCPU
	 * is descheduled before this point. Same release store in every arm.
	 */
	smp_store_release(&r->attempt, ktime_get_ns());
	take(k, read, chain);
	r->got = ktime_get_ns();
	r->aftercpu = raw_smp_processor_id();
	mark(read);
	unmark(read);
	drop(k, read, chain);
	r->hdone = ktime_get_ns();
	r->hrestore = READ_ONCE(current->prio);
	r->hnv = current->nvcsw - nv;
	r->hniv = current->nivcsw - niv;
	r->hdelay = current->sched_info.run_delay - delay;
}

static int actor(void *p)
{
	int i = (long)p;
	struct worker *w = &workers[i];
	for (;;) {
		wait_for_completion(&w->run);
		BUG_ON(raw_smp_processor_id() != cpus[i]);
		switch (i) {
		case L0: case L1: low(i); break;
		case M0: case M1: medium(i - M0); break;
		case X: extra(); break;
		case H: high(); break;
		}
		complete(&w->done);
	}
	return 0;
}
static void setup_workers(void)
{
	int i;
	for (i = 0; i < ROLES; ++i) {
		struct worker *w = &workers[i];
		struct sched_attr attr = { .size = sizeof(attr), .sched_policy = SCHED_FIFO,
			.sched_priority = priorities[i] };

		init_completion(&w->run);
		init_completion(&w->ready);
		init_completion(&w->done);
		w->task = kthread_create(actor, (void *)(long)i, "p63-%d", i);
		BUG_ON(IS_ERR(w->task));
		kthread_bind(w->task, cpus[i]);
		BUG_ON(sched_setattr_nocheck(w->task, &attr));
		wake_up_process(w->task);
		pr_info("P63ACT role=%d pid=%d cpu=%d fifo=%d\n", i,
			task_pid_nr(w->task), cpus[i], priorities[i]);
	}
}
static void await(struct completion *c)
{
	if (!wait_for_completion_timeout(c, 5 * HZ))
		panic("P63 timeout id=%llu seq=%llu", row->id, row->seq);
}
static void trial(unsigned int id, unsigned int seq)
{
	int i, holders = mode == SOLO ? 0 : (mode == TWO || mode == INV2 ? 2 : 1);
	bool with_x = mode == MULTI || mode == CHAIN || mode == MIX;
	bool with_m = mode == INV || mode == INV2;

	/* Each record is used once. Its attempt field starts at zero. */
	row->id = id;
	row->loops = loops;
	row->seq = seq;
	for (i = 0; i < holders; ++i) {
		complete(&workers[i].run);
		await(&workers[i].ready);
	}
	if (with_x) {
		complete(&workers[X].run);
		await(&workers[X].ready);
		/* Positive acknowledgement from X. A wake alone does not imply
		 * that X reached its request. The host still bounds the boot.
		 */
		while (!smp_load_acquire(&row->xtry))
			cpu_relax();
		/* Give the earlier request a head start outside H's window. */
		udelay(12);
	}
	if (with_m) {
		for (i = 0; i < holders; ++i) {
			if (id >= 24 && i != (id & 1))
				continue;
			complete(&workers[M0+i].run);
			/* Native non-RT spin holders cannot be preempted here. */
			if (kind != RW)
				await(&workers[M0+i].ready);
		}
	}
	complete(&workers[H].run);
	await(&workers[H].done);
	for (i = 0; i < holders; ++i) {
		await(&workers[i].done);
		if (with_m && (id < 24 || i == (id & 1))) {
			await(&workers[M0+i].done);
			if (kind == RW)
				await(&workers[M0+i].ready);
		}
	}
	if (with_x)
		await(&workers[X].done);
	BUG_ON(atomic_read(&inside));
}

static enum hrtimer_restart never_arm(struct hrtimer *timer)
{
	return HRTIMER_NORESTART;
}
/* Keep all six probes away from the serial writes. Sample immediately
 * after a tick, with IRQs enabled. Record all pairs, including preemption.
 */
struct probe {
	struct system_time_snapshot a, b;
	u64 d[512], lo, hi;
	int hres, bad, actual;
};
static struct probe probes[6];
static void clocks(int phase)
{
	int cpu;
	for (cpu = 0; cpu < 6; ++cpu) {
		struct probe *q = &probes[cpu];
		struct hrtimer timer;
		u64 last = 0;
		unsigned long tick;
		int i;

		BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(cpu)));
		q->actual = raw_smp_processor_id();
		hrtimer_setup_on_stack(&timer, never_arm, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
		q->hres = hrtimer_is_hres_active(&timer);
		destroy_hrtimer_on_stack(&timer);
		q->lo = U64_MAX;
		q->hi = q->bad = 0;
		/* Warm the clock path on this vCPU. The unabridged 512 probe
		 * pairs below are used for the full maximum-cost gate. */
		for (i = 0; i < 128; ++i)
			(void)ktime_get_ns();
		tick = jiffies;
		while (READ_ONCE(jiffies) == tick)
			cpu_relax();
		ktime_get_snapshot(&q->a);
		for (i = 0; i < 512; i++) {
			u64 x = ktime_get_ns(), y = ktime_get_ns();
			q->d[i] = y - x;
			q->bad += x < last || y <= x;
			q->lo = min(q->lo, y-x);
			q->hi = max(q->hi, y-x);
			last = y;
		}
		ktime_get_snapshot(&q->b);
	}
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	for (cpu = 0; cpu < 6; ++cpu) {
		struct probe *q = &probes[cpu];
		struct system_time_snapshot a = q->a, b = q->b;
		char buf[385];
		int i, j;

		pr_info("P63CLOCK phase=%d cpu=%d cs=%u seq=%u set=%u hres=%d min=%llu max=%llu bad=%d change=%d\n",
			phase, q->actual, a.cs_id, a.cs_was_changed_seq,
			a.clock_was_set_seq, q->hres, q->lo, q->hi, q->bad,
			a.cs_id != b.cs_id || a.cs_was_changed_seq != b.cs_was_changed_seq ||
			a.clock_was_set_seq != b.clock_was_set_seq || a.raw >= b.raw);
		for (i = 0; i < 512; i += 32) {
			int pos = 0;
			for (j = i; j < i + 32; j++)
				pos += scnprintf(buf+pos, sizeof(buf)-pos, "%s%llu", j == i ? "" : ",", q->d[j]);
			pr_info("P63D %d %d %d %s\n", phase, cpu, i, buf);
		}
	}
}

static int __init bench_init(void)
{
	unsigned int id, count = 0, stage, i;
	if (!n)
		return 0;
	BUG_ON(num_online_cpus() != 6 || n > 4096 || u > 20000 || warm > 256);
	mutex_init(&primary);
	mutex_init(&bridge);
	rt_mutex_init(&reference);
#ifdef CONFIG_PROJ63_RWSEM_PI
	init_rwsem_reader_pi(&sem, &bank);
#else
	init_rwsem(&sem);
#endif
#ifdef CONFIG_PROJ63_RWLOCK_PI
	proj63_thread_rwlock_reader_init(&typed);
#else
	rwlock_init(&typed);
#endif
	pr_info("P63BEGIN n=%u u=%u warm=%u mask=%x short=%u long=%u med=%u pi=%d%d%d%d%d\n",
		n, u, warm, mask, short_work, long_work, interference,
		IS_ENABLED(CONFIG_PROJ63_MUTEX_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI), IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI),
		IS_ENABLED(CONFIG_PROJ63_RWLOCK_READER_PI));
	msleep(650);
	clocks(0);
	setup_workers();
	for (id = 0; id < ARRAY_SIZE(cases); id++) {
		if (!(mask & BIT(id)))
			continue;
		kind = cases[id].family;
		mode = cases[id].mode;
		for (stage = 0; stage < (mode == SOLO ? 1 : 2); stage++) {
			unsigned int total = warm + (mode == SOLO ? u : n);
			loops = mode == SOLO ? 0 : (stage ? long_work : short_work);
			BUG_ON(count + total > ARRAY_SIZE(data));
			for (i = 0; i < total; i++) {
				row = data + count++;
				trial(id, i);
			}
			pr_info("P63DONE id=%u loops=%u rows=%u\n", id, loops, count);
			msleep(10);
		}
	}
	clocks(1);
	pr_info("P63DUMP addr=%llx bytes=%zu rows=%u stride=%zu\n",
		(unsigned long long)__pa_symbol(data), count * sizeof(*data), count, sizeof(*data));
	for (;;)
		msleep(1000);
	return 0;
}
late_initcall(bench_init);
