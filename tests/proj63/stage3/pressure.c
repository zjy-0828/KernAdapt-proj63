// SPDX-License-Identifier: GPL-2.0-only
/*
 * KernAdapt proj63, disposable six-vCPU guest. AI-assisted adaptation of
 * tests/proj63/auto-reader-perf-vm/fixture.c and latency16/fair.c.
 * The public operations are identical in all arms. No scheduler changes.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/hrtimer.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/rwsem.h>
#include <linux/pid.h>
#include <linux/sched.h>
#include <linux/sched/task.h>
#include <linux/sort.h>
#include <linux/vmalloc.h>
#include <uapi/linux/sched/types.h>

/* Read the guest's actual RT bandwidth, including the default if unchanged. */
extern int sysctl_sched_rt_runtime;
extern int sysctl_sched_rt_period;

#define NR_READ 8
#define NR_WRITE 3
#define NR_ROLE (NR_READ + NR_WRITE)
#define WARMUP 8
#define SAMPLES 1024
#define TOTAL (SAMPLES + WARMUP)
#define PACE_NS 200000ULL
#define SHORT_NS 250000000ULL
#define EXT_NS 2000000000ULL
#define CHECK(x) do { if (unlikely(!(x))) \
	panic("KA_PRESSURE FAIL test=%d line=%d check=%s", test, __LINE__, #x); \
} while (0)

static int mode, test = -1;
static struct rw_semaphore subject;
#ifdef CONFIG_PROJ63_RWSEM_PI
static struct proj63_rwsem_reader_bank bank;
#endif
static atomic_t occupied = ATOMIC_INIT(0);

static int __init select_pressure(char *s)
{
	return !kstrtoint(s, 10, &mode);
}
__setup("ka_pressure=", select_pressure);

static u32 work(u32 seed, int n)
{
	while (n--) {
		seed = seed * 1664525U + 1013904223U;
		asm volatile("" : "+r" (seed));
	}
	return seed;
}

struct role {
	struct task_struct *task;
	struct completion ready, go, done;
	int id, cpu, fifo, pid;
} ____cacheline_aligned;
static struct role team[NR_ROLE];

static void check_role(struct role *r)
{
	CHECK(raw_smp_processor_id() == r->cpu && current == r->task);
	CHECK(cpumask_weight(current->cpus_ptr) == 1);
	CHECK(current->policy == SCHED_FIFO && current->rt_priority == r->fifo);
	CHECK(current->normal_prio == 99 - r->fifo);
	CHECK(READ_ONCE(current->prio) == current->normal_prio);
}

static void prepare(int id, int cpu, int fifo, int (*fn)(void *))
{
	struct sched_param param = { .sched_priority = fifo };
	struct role *r = &team[id];
	struct task_struct *t;

	init_completion(&r->ready);
	init_completion(&r->go);
	init_completion(&r->done);
	r->id = id;
	r->cpu = cpu;
	r->fifo = fifo;
	t = kthread_create(fn, r, "ka23/%d", id);
	CHECK(!IS_ERR(t));
	r->task = get_task_struct(t);
	r->pid = task_pid_nr(t);
	kthread_bind(t, cpu);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
}

static void await(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, 5 * HZ));
}

static void join(int n)
{
	int i;

	for (i = 0; i < n; i++)
		CHECK(!kthread_stop_put(team[i].task));
	CHECK(!atomic_read(&occupied) && !rwsem_is_locked(&subject));
#ifdef CONFIG_PROJ63_RWSEM_PI
	CHECK(!atomic64_read(&bank.progress.writer_expires));
	CHECK(!atomic64_read(&bank.progress.spare_expires));
	CHECK(!rt_mutex_base_is_locked(&bank.progress.writer_admission));
	CHECK(!rt_mutex_base_is_locked(&bank.progress.writer_spare));
	CHECK(list_empty(&bank.progress.reader_waiters));
	CHECK(list_empty(&bank.progress.reader_grants));
	CHECK(!bank.progress.sleeping_for_count);
#endif
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		CHECK(!bank.slots[i].task && !bank.slots[i].depth);
		CHECK(!rt_mutex_base_is_locked(&bank.slots[i].guard));
	}
#endif
}

/* Only called while all primed readers wait for the same unreleased gate. */
static void primed(int n)
{
	CHECK(atomic_read(&occupied) == n);
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	CHECK(bank.slots[0].task == team[0].task && bank.slots[0].depth == 1);
	CHECK(bank.slots[1].task == (n > 1 ? team[1].task : NULL));
	CHECK(bank.slots[1].depth == (n > 1));
#endif
}

struct fixed_case {
	int medium, steps[2];
};
static const struct fixed_case handoffs[] = {
	{ 1, { 8192, 8192 } },	/* Original single interferer */
	{ 0, { 8192, 8192 } },
	{ 2, { 8192, 8192 } },
	{ 2, { 16384, 2048 } },
	{ 2, { 2048, 16384 } },
};

struct sample {
	u64 gate, req, got, drop;
	u64 start[2], pre[2], mstart[2], mend[2];
	int prio[2];
};
static struct sample *trace_rows;
static int gate_seq;
static u64 solo[2][16];
static u32 solo_sum[2][16], sums[5];

static void single_thread(bool writer)
{
	int batch, i;

	for (batch = -1; batch < 16; batch++) {
		u32 sum = 0;
		u64 begin = ktime_get_ns();

		for (i = 0; i < 2048; i++) {
			if (writer)
				down_write(&subject);
			else
				down_read(&subject);
			sum += work(i, 16);
			if (writer)
				up_write(&subject);
			else
				up_read(&subject);
		}
		if (batch >= 0) {
			solo[writer][batch] = ktime_get_ns() - begin;
			solo_sum[writer][batch] = sum;
		}
	}
}

/* IDs 0/1 are R0/R1, 2 is H, 3/4 are M0/M1. */
static int peer(void *arg)
{
	struct role *r = arg;
	bool reader = r->id < 2;
	int i = reader ? r->id : r->id - 3;
	int n;

	check_role(r);
	for (n = 0; n < TOTAL; n++) {
		struct sample *s = &trace_rows[n];

		await(&r->go);
		if (reader) {
			down_read(&subject);
			CHECK(atomic_inc_return(&occupied) <= 2);
			complete(&r->ready);
		}
		while (smp_load_acquire(&gate_seq) != n + 1)
			cpu_relax();
		if (reader) {
			s->start[i] = ktime_get_ns();
			sums[r->id] += work((n - WARMUP) * 2 + i,
					    handoffs[test].steps[i]);
			s->prio[i] = READ_ONCE(current->prio);
			s->pre[i] = ktime_get_ns();
			CHECK(atomic_dec_return(&occupied) >= 0);
			up_read(&subject);
		} else {
			s->mstart[i] = ktime_get_ns();
			sums[r->id] += work(n - WARMUP, 48000);
			s->mend[i] = ktime_get_ns();
		}
		check_role(r);
		complete(&r->done);
	}
	return 0;
}

static int foreground(void *arg)
{
	struct role *r = arg;
	int n, i;

	check_role(r);
	if (!test) {
		single_thread(false);
		single_thread(true);
	}
	for (n = 0; n < TOTAL; n++) {
		struct sample *s = &trace_rows[n];

		for (i = 0; i < 2; i++) {
			complete(&team[i].go);
			await(&team[i].ready);
		}
		primed(2);
		for (i = 0; i < handoffs[test].medium; i++)
			complete(&team[i + 3].go);
		s->gate = ktime_get_ns();
		smp_store_release(&gate_seq, n + 1);
		s->req = ktime_get_ns();
		down_write(&subject);
		s->got = ktime_get_ns();
		CHECK(!atomic_read(&occupied));
		sums[2] += work(n - WARMUP, 64);
		up_write(&subject);
		s->drop = ktime_get_ns();
		check_role(r);
		for (i = 0; i < 3 + handoffs[test].medium; i++)
			if (i != 2)
				await(&team[i].done);
	}
	complete(&r->done);
	return 0;
}

static void fixed(int id)
{
	const struct fixed_case *c = &handoffs[id];
	int i, n;

	test = id;
	gate_seq = 0;
	memset(sums, 0, sizeof(sums));
	memset(trace_rows, 0, TOTAL * sizeof(*trace_rows));
	prepare(0, 1, 10, peer);
	prepare(1, 2, 15, peer);
	prepare(2, 3, 80, foreground);
	for (i = 0; i < c->medium; i++)
		prepare(i + 3, i + 1, 45, peer);
	for (i = 0; i < 3 + c->medium; i++)
		wake_up_process(team[i].task);
	await(&team[2].done);
	join(3 + c->medium);
	if (!id)
		for (i = 0; i < 2; i++)
			for (n = 0; n < 16; n++)
				pr_info("KA_PRESSURE SOLO %d %d %llu %u\n",
					i, n, solo[i][n], solo_sum[i][n]);
	pr_info("KA_PRESSURE FIX %d %d %d %d %u %u %u %u %u\n",
		id, c->medium, c->steps[0], c->steps[1],
		sums[0], sums[1], sums[2], sums[3], sums[4]);
	for (n = WARMUP; n < TOTAL; n++) {
		struct sample *s = &trace_rows[n];
		u64 g = s->gate;

		/* Nanoseconds since release of the readers. Absent M = 0, 0. */
		pr_info("KA_PRESSURE H %d %d %llu %llu %llu %llu %llu %llu %d %llu %llu %d %llu %llu %llu %llu\n",
			id, n - WARMUP, g, s->req - g, s->got - g, s->drop - g,
			s->start[0] - g, s->pre[0] - g, s->prio[0],
			s->start[1] - g, s->pre[1] - g, s->prio[1],
			c->medium ? s->mstart[0] - g : 0,
			c->medium ? s->mend[0] - g : 0,
			c->medium == 2 ? s->mstart[1] - g : 0,
			c->medium == 2 ? s->mend[1] - g : 0);
	}
}

/* An actor cannot spend 100 us waiting more than 20,000 times in 2 s,
 * plus one request crossing the cutoff. Keep exact nanoseconds, no bins
 * wider than 1 ns, and sort only after all operations have drained.
 */
#define SMALL 100000
struct waits {
	u32 hist[SMALL];
	u64 tail[EXT_NS / SMALL + 1];
	unsigned int ntail;
};

struct load {
	int readers;
	bool mixed, paced;
	int slow;  /* -1: 2048 per reader, otherwise the primed long reader */
};
static const struct load loads[] = {
	{ 2, false, false, -1 }, { 2, true, false, -1 },
	{ 2, false, true,  -1 }, { 2, true, true,  -1 },
	{ 2, true, false, -1 },	/* Same as mixed, only the duration changes */
	{ 1, true, false, -1 },
	{ 2, true, false, 0 }, { 2, true, false, 1 },
	{ 3, true, false, 0 }, { 3, true, false, 1 },
	{ 8, true, false, 0 }, { 8, true, false, 1 },
};

struct record {
	u64 prime, first, req, acq, rel;
	u64 peak_req, peak_acq, observed, retry_req, retry_acq, retry_rel, gap;
	u32 first_half, second_half, pending, sum, boosts;
} ____cacheline_aligned;
static struct record records[NR_ROLE];
static struct waits *waits;
static u64 begin_ns, end_ns;

static int order(const void *pa, const void *pb)
{
	u64 a = *(const u64 *)pa, b = *(const u64 *)pb;

	return (a > b) - (a < b);
}

static u64 percentile(int id)
{
	struct record *v = &records[id];
	struct waits *d = &waits[id];
	u64 n = (u64)v->first_half + v->second_half + v->pending;
	u64 rank = (99 * n + 99) / 100;
	int i;

	CHECK(n);
	for (i = 0; i < SMALL; i++) {
		if (rank <= d->hist[i])
			return i;
		rank -= d->hist[i];
	}
	CHECK(rank && rank <= d->ntail);
	sort(d->tail, d->ntail, sizeof(d->tail[0]), order, NULL);
	return d->tail[rank - 1];
}

static void observe(int id, u64 req, u64 got, u64 drop)
{
	struct record *v = &records[id];
	struct waits *d = &waits[id];
	u64 wait = got - req, visible = min(got, end_ns) - req;

	CHECK(req >= begin_ns && req < end_ns && req <= got && got <= drop);
	if (!v->first)
		v->first = req;
	if (v->rel) {
		u64 gap = req - v->rel;

		CHECK(req >= v->rel);
		v->gap = min(v->gap, gap);
	}
	v->req = req;
	v->acq = got;
	v->rel = drop;
	if (got >= end_ns)
		v->pending++;
	else if (got < begin_ns + (end_ns - begin_ns) / 2)
		v->first_half++;
	else
		v->second_half++;
	if (!v->peak_req || wait > v->peak_acq - v->peak_req) {
		v->peak_req = req;
		v->peak_acq = got;
	}
	v->observed = max(v->observed, visible);
	if (wait < SMALL)
		d->hist[wait]++;
	else {
		CHECK(d->ntail < ARRAY_SIZE(d->tail));
		d->tail[d->ntail++] = wait;
	}
}

static void pace(u64 target)
{
	ktime_t next = ns_to_ktime(target);

	while (ktime_before(ktime_get(), next)) {
		set_current_state(TASK_UNINTERRUPTIBLE);
		schedule_hrtimeout(&next, HRTIMER_MODE_ABS);
	}
}

static void read_section(struct role *r, u32 seq)
{
	struct record *v = &records[r->id];
	int steps = r->id == loads[test].slow ? 16384 : 2048;

	v->sum += work(seq + r->id, steps);
	v->boosts += READ_ONCE(current->prio) < current->normal_prio;
	CHECK(atomic_dec_return(&occupied) >= 0);
	up_read(&subject);
}

static int compete(void *arg)
{
	struct role *r = arg;
	struct record *v = &records[r->id];
	const struct load *l = &loads[test];
	bool reader = r->id < l->readers;
	u32 seq = 0;
	u64 req, got, drop;

	check_role(r);
	v->gap = U64_MAX;
	if (reader) {
		down_read(&subject);
		v->prime = ktime_get_ns();
		CHECK(atomic_inc_return(&occupied) <= l->readers);
	}
	complete(&r->ready);
	/* A sleeping barrier permits eight simultaneous *holders* on two
	 * reader vCPUs. There is no assistance service or spin backend here.
	 */
	await(&r->go);
	while (ktime_get_ns() < begin_ns)
		cpu_relax();
	if (reader) {
		read_section(r, seq++);
		check_role(r);
	}
	for (;;) {
		if (reader && l->readers > 2)
			yield(); /* share a reader CPU with equal FIFO peers */
		req = ktime_get_ns();
		if (req >= end_ns)
			break;
		if (reader) {
			down_read(&subject);
			got = ktime_get_ns();
			CHECK(atomic_inc_return(&occupied) <= l->readers);
			if (got < end_ns) {
				read_section(r, seq++);
			} else {
				CHECK(atomic_dec_return(&occupied) >= 0);
				up_read(&subject);
			}
		} else {
			down_write(&subject);
			got = ktime_get_ns();
			CHECK(atomic_cmpxchg(&occupied, 0, 32) == 0);
			v->sum += work(seq++ + r->id - l->readers, 512);
			v->boosts += READ_ONCE(current->prio) < current->normal_prio;
			CHECK(atomic_cmpxchg(&occupied, 32, 0) == 32);
			up_write(&subject);
		}
		drop = ktime_get_ns();
		check_role(r);
		observe(r->id, req, got, drop);
		if (!reader && l->paced) {
			if (drop + PACE_NS >= end_ns)
				break;
			pace(drop + PACE_NS);
		}
	}
	complete(&r->done);
	/* Same task, after every outstanding acquisition has completed. */
	if (!reader) {
		await(&r->go);
		v->retry_req = ktime_get_ns();
		down_write(&subject);
		v->retry_acq = ktime_get_ns();
		CHECK(!atomic_read(&occupied));
		up_write(&subject);
		v->retry_rel = ktime_get_ns();
		check_role(r);
		complete(&r->done);
	}
	return 0;
}

static void pressure(int id)
{
	const struct load *l = &loads[id];
	int count = l->readers + NR_WRITE;
	int i;
	u64 drain;

	test = id;
	memset(records, 0, sizeof(records));
	memset(waits, 0, count * sizeof(*waits));
	for (i = 0; i < l->readers; i++)
		prepare(i, 1 + (i & 1), 30, compete);
	for (i = 0; i < NR_WRITE; i++)
		prepare(l->readers + i, 3 + i, l->mixed ? 60 - 10 * i : 50, compete);
	/* Start in order. The same R0 and R1 take the first two slots even
	 * when their work lengths are exchanged. Re-entry is unconstrained.
	 */
	for (i = 0; i < count; i++) {
		wake_up_process(team[i].task);
		await(&team[i].ready);
	}
	primed(l->readers);
	begin_ns = ktime_get_ns() + 5000000ULL;
	end_ns = begin_ns + (id < 4 ? SHORT_NS : EXT_NS);
	for (i = 0; i < count; i++)
		complete(&team[i].go);
	for (i = 0; i < count; i++)
		await(&team[i].done);
	drain = ktime_get_ns();
	CHECK(drain >= end_ns && !atomic_read(&occupied));
	for (i = count - 1; i >= l->readers; i--) {
		complete(&team[i].go);
		await(&team[i].done);
	}
	join(count);
	pr_info("KA_PRESSURE WINDOW %d %d %d %d %d %llu %llu %llu\n",
		id, l->readers, l->mixed, l->paced, l->slow, begin_ns, end_ns, drain);
	for (i = 0; i < count; i++) {
		struct role *r = &team[i];
		struct record *v = &records[i];

		CHECK(v->pending <= 1 && v->first);
		pr_info("KA_PRESSURE ROW %d %d %d %d %d %llu %u %u %u %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %u %u\n",
			id, i, r->pid, r->cpu, r->fifo, v->prime,
			v->first_half, v->second_half, v->pending,
			v->first, v->req, v->acq, v->rel, v->peak_req, v->peak_acq,
			v->observed, percentile(i), v->gap == U64_MAX ? 0 : v->gap,
			v->retry_req, v->retry_acq, v->retry_rel, v->sum, v->boosts);
	}
}

static int __init run_pressure(void)
{
	cpumask_t saved;
	int i;

	if (!mode)
		return 0;
	CHECK(mode >= 1 && mode <= 3 && num_online_cpus() == 6);
	for (i = 0; i < 6; i++)
		CHECK(cpu_online(i));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
#ifdef CONFIG_PROJ63_RWSEM_PI
	init_rwsem_reader_pi(&subject, &bank);
#else
	init_rwsem(&subject);
#endif
	trace_rows = vzalloc(array_size(TOTAL, sizeof(*trace_rows)));
	waits = vzalloc(array_size(NR_ROLE, sizeof(*waits)));
	CHECK(trace_rows && waits);
	pr_info("KA_PRESSURE BEGIN %d %d %d %d %d %px\n", mode,
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI),
		READ_ONCE(sysctl_sched_rt_runtime), READ_ONCE(sysctl_sched_rt_period), &subject);
	if (mode & 1) {
		fixed(0);
		for (i = 0; i < 4; i++)
			pressure(i);
	}
	if (mode & 2) {
		for (i = 1; i < ARRAY_SIZE(handoffs); i++)
			fixed(i);
		for (i = 4; i < ARRAY_SIZE(loads); i++)
			pressure(i);
	}
	vfree(waits);
	vfree(trace_rows);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("KA_PRESSURE END\n");
	return 0;
}
late_initcall(run_pressure);
