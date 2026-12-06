// SPDX-License-Identifier: GPL-2.0-only
/* Built only in disposable guests. All printk calls run after all windows. */
#include <linux/completion.h>
#include <linux/hrtimer.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/moduleparam.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#ifndef DECLARE_RWSEM_READER_PI
#define DECLARE_RWSEM_READER_PI(name) DECLARE_RWSEM(name)
#endif
static DECLARE_RWSEM_READER_PI(sem);

#define BATCHES 16
#define OPS 2048
#define WARM 8
#define SAMPLES 1024
#define TOTAL (WARM + SAMPLES)
#define BINS 8
#define WINDOW_NS 250000000ULL
#define CAP 32768
#define RECOVERY_NS 200000ULL

struct role {
	int id, cpu, fifo;
	struct completion ready, done;
};

struct chunk {
	u64 start, end;
	u32 sum;
};

struct transaction {
	u64 req, acq, rel;
	u32 live, sum;
};

struct read_sample {
	u64 held, start, pre, rel;
	int prio;
	u32 sum;
};

struct latency_sample {
	struct transaction writer;
	struct read_sample reader[2];
	u64 gate, mstart, mend;
	u32 msum;
};

struct reader_bin {
	u64 first, last;
	u32 count, overlap, sum;
};

struct admissions {
	u64 prime, first_req, last_req, late_acq;
	unsigned int attempted, admitted, late;
};

static const char *const cases[] = {
	"equal", "mixed", "equal_paced", "mixed_paced"
};

struct fair_case {
	bool paced;
	struct admissions admission[2];
	u64 start, cut, drain;
	struct transaction writer[3][CAP];
	unsigned int n[3];
	struct reader_bin reader[2][BINS];
};

static struct chunk solo[2][BATCHES];
static struct latency_sample latency[TOTAL];
static struct fair_case fair[ARRAY_SIZE(cases)], *window;
static struct role low[2], middle, high, fr[2], fw[3];
static struct completion low_go[2], mid_go;
static DECLARE_COMPLETION(all_done);
static atomic_t active_readers = ATOMIC_INIT(0);
static int gate_seq, started;
static bool enabled;

static int __init opt_in(char *value)
{
	enabled = value && !strcmp(value, "1");
	return 1;
}
__setup("proj63.reader_perf=", opt_in);

static u32 work(u32 seed, unsigned int steps)
{
	while (steps--) {
		seed = seed * 1664525U + 1013904223U;
		asm volatile("" : "+r" (seed));
	}
	return seed;
}

static void launch(struct role *r, int id, int cpu, int fifo, int (*fn)(void *))
{
	struct sched_param attr = { .sched_priority = fifo };
	struct task_struct *task;

	r->id = id;
	r->cpu = cpu;
	r->fifo = fifo;
	init_completion(&r->ready);
	init_completion(&r->done);
	task = kthread_create(fn, r, "readerbench/%d", cpu);
	BUG_ON(IS_ERR(task));
	kthread_bind(task, cpu);
	BUG_ON(sched_setscheduler_nocheck(task, SCHED_FIFO, &attr));
	wake_up_process(task);
}

static void check_role(struct role *r)
{
	BUG_ON(raw_smp_processor_id() != r->cpu ||
	       current->policy != SCHED_FIFO || current->rt_priority != r->fifo ||
	       cpumask_weight(current->cpus_ptr) != 1);
}

static void run_solo(bool write)
{
	int batch, i;
	struct chunk warm = { };

	for (batch = -1; batch < BATCHES; batch++) {
		struct chunk *s = batch < 0 ? &warm : &solo[write][batch];
		u32 sum = 0;

		s->start = ktime_get_ns();
		for (i = 0; i < OPS; i++) {
			if (write) {
				down_write(&sem);
				sum += work(i, 16);
				up_write(&sem);
			} else {
				down_read(&sem);
				sum += work(i, 16);
				up_read(&sem);
			}
		}
		s->end = ktime_get_ns();
		s->sum = sum;
	}
}

static void await_gate(int round)
{
	while (smp_load_acquire(&gate_seq) != round + 1)
		cpu_relax();
}

static int fixed_reader(void *arg)
{
	struct role *r = arg;
	int n;

	check_role(r);
	for (n = 0; n < TOTAL; n++) {
		struct read_sample *s = &latency[n].reader[r->id];

		wait_for_completion(&low_go[r->id]);
		down_read(&sem);
		s->held = ktime_get_ns();
		atomic_inc(&active_readers);
		complete(&r->ready);
		await_gate(n);
		s->start = ktime_get_ns();
		s->sum = work((n - WARM) * 2 + r->id, 8192);
		s->prio = READ_ONCE(current->prio);
		s->pre = ktime_get_ns();
		atomic_dec(&active_readers);
		up_read(&sem);
		s->rel = ktime_get_ns();
		complete(&r->done);
	}
	return 0;
}

static int medium_thread(void *arg)
{
	struct role *r = arg;
	int n;

	check_role(r);
	for (n = 0; n < TOTAL; n++) {
		struct latency_sample *s = &latency[n];

		wait_for_completion(&mid_go);
		await_gate(n);
		s->mstart = ktime_get_ns();
		s->msum = work(n - WARM, 48000);
		s->mend = ktime_get_ns();
		complete(&r->done);
	}
	return 0;
}

static int fixed_writer(void *arg)
{
	struct role *r = arg;
	int n, j;

	check_role(r);
	run_solo(false);
	run_solo(true);
	for (n = 0; n < TOTAL; n++) {
		struct latency_sample *s = &latency[n];
		struct transaction *w = &s->writer;

		/* Stable admission order. Neither reader waits for a writer to queue. */
		for (j = 0; j < 2; j++) {
			complete(&low_go[j]);
			wait_for_completion(&low[j].ready);
		}
		BUG_ON(atomic_read(&active_readers) != 2);
		complete(&mid_go);
		s->gate = ktime_get_ns();
		smp_store_release(&gate_seq, n + 1);
		w->live = atomic_read(&active_readers);
		w->req = ktime_get_ns();
		down_write(&sem);
		w->acq = ktime_get_ns();
		BUG_ON(atomic_read(&active_readers));
		w->sum = work(n - WARM, 64);
		up_write(&sem);
		w->rel = ktime_get_ns();
		for (j = 0; j < 2; j++)
			wait_for_completion(&low[j].done);
		wait_for_completion(&middle.done);
	}
	complete(&r->done);
	return 0;
}

/* Controller publishes a common future start after both read holders and all
 * three writers acknowledge readiness. Readers subsequently cycle freely.
 */
static u64 await_window(struct fair_case *f, struct role *r)
{
	u64 start;

	complete(&r->ready);
	while (!(start = smp_load_acquire(&f->start)))
		cpu_relax();
	while (ktime_get_ns() < start)
		cpu_relax();
	return start;
}

static int fair_reader(void *arg)
{
	struct role *r = arg;
	struct fair_case *f = window;
	struct admissions *a = &f->admission[r->id];
	u64 now, req, start;
	unsigned int i = 0;

	check_role(r);
	down_read(&sem);
	atomic_inc(&active_readers);
	start = await_window(f, r);
	a->prime = now = ktime_get_ns();
	for (;;) {
		if (now < f->cut) {
			struct reader_bin *bin = &f->reader[r->id][
				div_u64(now - start, WINDOW_NS / BINS)];

			if (!bin->count)
				bin->first = now;
			bin->last = now;
			bin->count++;
			bin->overlap += atomic_read(&active_readers) == 2;
			bin->sum += work(i++ + r->id, 2048);
		}
		atomic_dec(&active_readers);
		up_read(&sem);
		req = ktime_get_ns();
		if (req >= f->cut)
			break;
		down_read(&sem);
		now = ktime_get_ns();
		atomic_inc(&active_readers);
		if (!a->attempted++)
			a->first_req = req;
		a->last_req = req;
		if (now < f->cut) {
			a->admitted++;
		} else {
			a->late++;
			a->late_acq = now;
		}
	}
	complete(&r->done);
	return 0;
}

static int fair_writer(void *arg)
{
	struct role *r = arg;
	struct fair_case *f = window;
	unsigned int n = 0;

	check_role(r);
	await_window(f, r);
	for (;;) {
		struct transaction *w;
		u64 acq;
		u32 live = atomic_read(&active_readers);
		u64 req = ktime_get_ns();

		if (req >= f->cut)
			break;
		down_write(&sem);
		acq = ktime_get_ns();
		/* The sample cap is a failed run, never a silent truncation. */
		BUG_ON(n >= CAP || atomic_read(&active_readers));
		w = &f->writer[r->id][n];
		w->acq = acq;
		w->sum = work(n + r->id, 512);
		up_write(&sem);
		w->rel = ktime_get_ns();
		w->req = req;
		w->live = live;
		n++;
		if (f->paced) {
			ktime_t next = ns_to_ktime(w->rel + RECOVERY_NS);

			if (ktime_to_ns(next) >= f->cut)
				break;
			/* Absolute, interruptible by an external wake. Recheck the
			 * clock so any such wake cannot shorten the interval.
			 */
			while (ktime_before(ktime_get(), next)) {
				set_current_state(TASK_UNINTERRUPTIBLE);
				schedule_hrtimeout(&next, HRTIMER_MODE_ABS);
			}
		}
	}
	f->n[r->id] = n;
	complete(&r->done);
	return 0;
}

static void run_fair(int num)
{
	struct fair_case *f = &fair[num];
	int i;
	u64 start;

	f->paced = num >= 2;
	window = f;
	for (i = 0; i < 2; i++)
		launch(&fr[i], i, i + 1, 30, fair_reader);
	for (i = 0; i < 3; i++)
		launch(&fw[i], i, i + 3, (num & 1) ? 60 - 10 * i : 50, fair_writer);
	for (i = 0; i < 2; i++)
		wait_for_completion(&fr[i].ready);
	for (i = 0; i < 3; i++)
		wait_for_completion(&fw[i].ready);
	BUG_ON(atomic_read(&active_readers) != 2);
	start = ktime_get_ns() + 5000000;
	f->cut = start + WINDOW_NS;
	smp_store_release(&f->start, start);
	for (i = 0; i < 2; i++)
		wait_for_completion(&fr[i].done);
	for (i = 0; i < 3; i++)
		wait_for_completion(&fw[i].done);
	f->drain = ktime_get_ns();
}

static void dump_samples(void)
{
	int c, i, j;

	pr_info("P63AP CONFIG %d %d\n", IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI));
	for (c = 0; c < 2; c++)
		for (i = 0; i < BATCHES; i++) {
			struct chunk *s = &solo[c][i];

			pr_info("P63AP S %s %d %llu %llu %d %u\n",
				c ? "write" : "read", i, s->start, s->end, OPS, s->sum);
		}
	for (i = 0; i < SAMPLES; i++) {
		struct latency_sample *s = &latency[i + WARM];
		struct transaction *w = &s->writer;

		pr_info("P63AP L %d %llu %llu %llu %llu %u %u %llu %llu %u\n",
			i, s->gate, w->req, w->acq, w->rel, w->live, w->sum,
			s->mstart, s->mend, s->msum);
		for (j = 0; j < 2; j++) {
			struct read_sample *t = &s->reader[j];

			pr_info("P63AP LR %d %d %llu %llu %llu %llu %d %u\n",
				i, j, t->held, t->start, t->pre, t->rel, t->prio, t->sum);
		}
	}
	for (c = 0; c < ARRAY_SIZE(cases); c++) {
		struct fair_case *f = &fair[c];
		const char *name = cases[c];

		pr_info("P63AP F %s %llu %llu %llu\n", name, f->start, f->cut, f->drain);
		for (j = 0; j < 3; j++) {
			pr_info("P63AP FN %s %d %u\n", name, j, f->n[j]);
			for (i = 0; i < f->n[j]; i++) {
				struct transaction *w = &f->writer[j][i];

				pr_info("P63AP FW %s %d %d %llu %llu %llu %u %u\n",
					name, j, i, w->req, w->acq, w->rel, w->live, w->sum);
			}
		}
		for (j = 0; j < 2; j++) {
			struct admissions *a = &f->admission[j];

			pr_info("P63AP RA %s %d %llu %u %u %u %llu %llu %llu\n",
				name, j, a->prime, a->attempted, a->admitted,
				a->late, a->first_req, a->last_req, a->late_acq);
			for (i = 0; i < BINS; i++) {
				struct reader_bin *b = &f->reader[j][i];

				pr_info("P63AP FR %s %d %d %u %u %llu %llu %u\n",
					name, j, i, b->count, b->overlap,
					b->first, b->last, b->sum);
			}
		}
	}
	pr_info("P63AP_DONE\n");
}

static int controller(void *arg)
{
	struct role *r = arg;
	int i;

	check_role(r);
	for (i = 0; i < 2; i++) {
		init_completion(&low_go[i]);
		launch(&low[i], i, i + 1, i ? 15 : 10, fixed_reader);
	}
	init_completion(&mid_go);
	launch(&middle, 0, 1, 45, medium_thread);
	launch(&high, 0, 3, 80, fixed_writer);
	wait_for_completion(&high.done);
	for (i = 0; i < ARRAY_SIZE(cases); i++)
		run_fair(i);
	dump_samples();
	complete(&all_done);
	return 0;
}

/* PID 1 configures RT bandwidth before writing this boot-gated sysfs knob. */
static int run(const char *value, const struct kernel_param *param)
{
	static struct role coordinator;

	if (!enabled || !sysfs_streq(value, "1") || num_online_cpus() != 6)
		return -EINVAL;
	if (xchg(&started, 1))
		return -EALREADY;
	launch(&coordinator, 0, 0, 5, controller);
	wait_for_completion(&all_done);
	return 0;
}
static const struct kernel_param_ops run_ops = { .set = run };
module_param_cb(run, &run_ops, NULL, 0200);
