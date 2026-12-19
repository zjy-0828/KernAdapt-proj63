// SPDX-License-Identifier: GPL-2.0-only
/*
 * KernAdapt proj63，AI 辅助编写。仅供 Linux 6.18 临时诊断客体。
 * 沿用 tests/proj63/latency16/guard.c 的实际等待边、同实例和排他检查。
 * 注册、取消和释放均走公开 rwsem API。探针只量本实例的禁抢占区间。
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/random.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/sort.h>
#include <uapi/linux/sched/types.h>

#include "rtmutex_common.h"

void ka_cancel_probe(struct rw_semaphore *sem, int stage);

#if defined(CONFIG_SMP) && defined(CONFIG_PROJ63_RWSEM_READER_PI)
enum ka_actor { FILL, READ_A, READ_B, FIRST, SECOND, WORKERS };
enum ka_event { SIG_FIRST, GRANT_FIRST, RACE, NO_SIG };
enum ka_read { HOLD, RUN, ANONYMOUS, DOWNGRADE };

#define LIMIT (5 * HZ)
#define RELEASE_N 10000
#define CHECK(test) do { if (unlikely(!(test))) \
	panic("KA_CANCEL FAIL n=%u line=%d test=%s send=%llu sent=%llu now=%llu", \
	      serial, __LINE__, #test, send_ns, sent_ns, ktime_get_ns()); \
} while (0)

static const char * const events[] = { "signal", "grant", "race", "none" };
static const int priority[] = { 10, 10, 10, 80, 40 };
static struct rw_semaphore subject;
static struct proj63_rwsem_reader_bank bank;
static struct rt_mutex_base * const gate = &subject.rwbase.rtmutex;
static atomic_t inside, entries;
static u64 send_ns, sent_ns;
static unsigned int serial, cancelled, timely, rechecked;
static char mode[16];

struct ka_worker {
	struct task_struct *task;
	struct completion go, ready, leave, done;
	int id, cpu, base, kind, rc, order, final;
	bool stop, release;
	u64 ret_ns, unlock_ns, out_ns;
};

static struct ka_worker work[WORKERS];
static struct ka_worker * const first = &work[FIRST];
static struct ka_worker * const second = &work[SECOND];

/* 每次仅一个任务在该实例释放。协调器在 done 后消费，不跨轮共享写者。 */
static struct {
	u64 begin, ns[RELEASE_N];
	unsigned int n, depth, path, slow, deferred;
	bool active;
} probe;

void ka_cancel_probe(struct rw_semaphore *sem, int stage)
{
	u64 now;

	if (sem != &subject || !READ_ONCE(probe.active))
		return;
	now = ktime_get_ns();
	if (stage == 1) {
		CHECK(!probe.begin && probe.n < RELEASE_N);
		probe.begin = now;
		probe.depth = preempt_count();
		CHECK(probe.depth == PREEMPT_OFFSET);
		probe.path = 0;
	} else if (stage == 0) {
		CHECK(probe.begin && probe.depth == preempt_count());
		CHECK(probe.path == 2 || probe.path == 3);
		probe.ns[probe.n++] = now - probe.begin;
		probe.begin = 0;
	} else {
		CHECK(probe.begin && !probe.path);
		probe.path = stage;
		probe.slow += stage == 2;
		probe.deferred += stage == 3;
	}
}

static int __init select_cancel(char *arg)
{
	CHECK(strscpy(mode, arg, sizeof(mode)) > 0);
	return 1;
}
__setup("ka_cancel=", select_cancel);

static void await(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, LIMIT));
}

static void check_write(void)
{
	CHECK(rt_mutex_owner(gate) == current);
	CHECK(atomic_read(&subject.rwbase.readers) == WRITER_BIAS);
	CHECK(!atomic_read(&inside));
}

static void do_reader(struct ka_worker *w)
{
	unsigned int before = preempt_count();

	if (w->kind == ANONYMOUS) {
		CHECK(down_read_trylock(&subject));
	} else if (w->kind == DOWNGRADE) {
		down_write(&subject);
		check_write();
		downgrade_write(&subject);
	} else {
		down_read(&subject);
	}
	CHECK(atomic_inc_return(&inside) <= 2);
	complete(&w->ready);
	if (w->kind == RUN) {
		while (!smp_load_acquire(&w->release))
			cpu_relax();
	} else {
		/* 协调器用独立的五秒计时断言，持锁者不自行提前放行。 */
		wait_for_completion(&w->leave);
	}
	CHECK(atomic_dec_return(&inside) >= 0);
	w->unlock_ns = ktime_get_ns();
	up_read(&subject);
	w->out_ns = ktime_get_ns();
	CHECK(preempt_count() == before);
}

static void do_writer(struct ka_worker *w)
{
	if (w == first) {
		CHECK(!signal_pending(current));
		w->rc = down_write_killable(&subject);
	} else {
		down_write(&subject);
	}
	/* 写者自己记录 API 返回，先于唤醒控制器、排他断言和日志。 */
	w->ret_ns = ktime_get_ns();
	if (!w->rc) {
		check_write();
		CHECK(atomic_cmpxchg(&inside, 0, 100) == 0);
		w->order = atomic_inc_return(&entries);
	}
	if (w == first) {
		complete(&w->ready);
		wait_for_completion(&w->leave);
	}
	if (!w->rc) {
		CHECK(atomic_cmpxchg(&inside, 100, 0) == 100);
		w->unlock_ns = ktime_get_ns();
		up_write(&subject);
		w->out_ns = ktime_get_ns();
	}
	if (w == first)
		flush_signals(current);
}

static int worker(void *arg)
{
	struct ka_worker *w = arg;

	w->base = current->normal_prio;
	CHECK(w->base == 99 - priority[w->id]);
	if (w == first)
		allow_signal(SIGKILL);
	complete(&w->done);
	for (;;) {
		wait_for_completion(&w->go);
		if (READ_ONCE(w->stop))
			return 0;
		CHECK(raw_smp_processor_id() == w->cpu);
		CHECK(current->prio == w->base && !current->pi_blocked_on);
		if (w->id < FIRST)
			do_reader(w);
		else
			do_writer(w);
		w->final = READ_ONCE(current->prio);
		CHECK(w->final == w->base && !current->pi_blocked_on);
		complete(&w->done);
	}
}

static void start_workers(void)
{
	int i;

	for (i = 0; i < WORKERS; i++) {
		struct sched_param p = { .sched_priority = priority[i] };
		struct ka_worker *w = &work[i];
		struct task_struct *task;

		w->id = i;
		w->cpu = i == FILL ? 0 : 1;
		if (i >= FIRST && num_online_cpus() >= 4)
			w->cpu = i == FIRST ? 2 : 3;
		init_completion(&w->go);
		init_completion(&w->ready);
		init_completion(&w->leave);
		init_completion(&w->done);
		task = kthread_create(worker, w, "ka_cancel/%d", i);
		CHECK(!IS_ERR(task));
		w->task = get_task_struct(task);
		kthread_bind(task, w->cpu);
		CHECK(!sched_setscheduler_nocheck(task, SCHED_FIFO, &p));
		wake_up_process(task);
		await(&w->done);
	}
}

static void launch(struct ka_worker *w, int kind)
{
	w->kind = kind;
	w->rc = w->order = 0;
	w->ret_ns = w->unlock_ns = w->out_ns = 0;
	WRITE_ONCE(w->release, false);
	complete(&w->go);
	if (w->id < FIRST)
		await(&w->ready);
}

static void release_reader(struct ka_worker *w)
{
	if (w->kind == RUN)
		smp_store_release(&w->release, true);
	else
		complete(&w->leave);
}

/* 只在所属树的 wait_lock 下解引用栈上 waiter。 */
static void await_edge(struct rt_mutex_base *lock, struct ka_worker *owner,
		       struct ka_worker *waiter)
{
	unsigned long flags, until = jiffies + LIMIT;
	struct task_struct *o = owner->task, *t = waiter->task;
	bool match;

	for (;;) {
		CHECK(time_before(jiffies, until));
		raw_spin_lock_irqsave(&lock->wait_lock, flags);
		match = rt_mutex_owner(lock) == o && rt_mutex_has_waiters(lock) &&
			rt_mutex_top_waiter(lock)->task == t &&
			READ_ONCE(t->pi_blocked_on) == rt_mutex_top_waiter(lock) &&
			rt_mutex_owner(gate) == (lock == gate ? o : t) &&
			atomic_read(&subject.rwbase.readers) == 1;
		if (lock != gate) {
			match = match && READ_ONCE(o->prio) == waiter->base;
			if (owner->kind == RUN)
				match = match && smp_load_acquire(&o->on_cpu);
			else
				match = match && !smp_load_acquire(&o->on_cpu) &&
					!smp_load_acquire(&t->on_cpu) &&
					(READ_ONCE(t->__state) & TASK_UNINTERRUPTIBLE);
		}
		raw_spin_unlock_irqrestore(&lock->wait_lock, flags);
		if (match)
			return;
		usleep_range(10, 40);
	}
}

static void await_count(struct ka_worker *w)
{
	unsigned long flags, until = jiffies + LIMIT;
	bool match;

	for (;;) {
		CHECK(time_before(jiffies, until));
		raw_spin_lock_irqsave(&gate->wait_lock, flags);
		match = rt_mutex_owner(gate) == w->task &&
			bank.progress.sleeping_for_count &&
			atomic_read(&subject.rwbase.readers) == 1 &&
			!smp_load_acquire(&w->task->on_cpu) &&
			(READ_ONCE(w->task->__state) & TASK_UNINTERRUPTIBLE) &&
			!READ_ONCE(w->task->pi_blocked_on);
		raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
		if (match)
			return;
		usleep_range(10, 40);
	}
}

static void send_kill(void)
{
	send_ns = ktime_get_ns();
	CHECK(!send_sig(SIGKILL, first->task, 1));
	sent_ns = ktime_get_ns();
	CHECK(fatal_signal_pending(first->task));
}

static void clean_lock(struct rt_mutex_base *lock)
{
	CHECK(!READ_ONCE(lock->owner) && !rt_mutex_has_waiters(lock));
}

static void check_empty(void)
{
	struct proj63_rwsem_progress *p = &bank.progress;
	int i;

	CHECK(!atomic_read(&inside));
	CHECK(atomic_read(&subject.rwbase.readers) == READER_BIAS);
	clean_lock(gate);
	for (i = 0; i < 2; i++) {
		CHECK(!bank.slots[i].task && !bank.slots[i].depth);
		clean_lock(&bank.slots[i].guard);
	}
	CHECK(!p->sleeping_for_count && list_empty(&p->reader_waiters));
	CHECK(list_empty(&p->reader_grants) && !p->assist);
	CHECK(!atomic64_read(&p->writer_expires) && !atomic64_read(&p->spare_expires));
	clean_lock(&p->writer_admission);
	clean_lock(&p->writer_spare);
}

static void run_one(const char *group, unsigned int index, int kind, int slot,
		    int event, bool multi, int skew, int id, bool detail)
{
	struct ka_worker *r = &work[id];
	struct proj63_rwsem_reader *s = &bank.slots[slot];
	u64 response = 0;
	int boost, retained = -1;
	bool count = kind == ANONYMOUS;
	int writer_cpu;

	serial++;
	send_ns = sent_ns = 0;
	atomic_set(&entries, 0);
	if (slot)
		launch(&work[FILL], HOLD);
	launch(r, kind);
	if (slot) {
		release_reader(&work[FILL]);
		await(&work[FILL].done);
	}
	if (!count) {
		CHECK(s->task == r->task && s->depth == 1);
		CHECK(rt_mutex_owner(&s->guard) == r->task);
	} else {
		CHECK(!bank.slots[0].task && !bank.slots[1].task);
	}
	CHECK(atomic_read(&subject.rwbase.readers) == READER_BIAS + 1);
	launch(first, 0);
	if (count)
		await_count(first);
	else
		await_edge(&s->guard, r, first);
	if (multi) {
		launch(second, 0);
		await_edge(gate, first, second);
	}
	CHECK(atomic_read(&inside) == 1 && !atomic_read(&entries));
	boost = READ_ONCE(r->task->prio);
	CHECK(boost == (count ? r->base : first->base));
	writer_cpu = smp_load_acquire(&first->task->on_cpu);
	switch (event) {
	case SIG_FIRST:
		send_kill();
		await(&first->ready);
		CHECK(first->rc == -EINTR && !first->order);
		CHECK(!READ_ONCE(first->task->pi_blocked_on));
		if (multi) {
			if (count)
				await_count(second);
			else
				await_edge(&s->guard, r, second);
		} else {
			CHECK(atomic_read(&subject.rwbase.readers) == READER_BIAS + 1);
			clean_lock(gate);
			CHECK(!rt_mutex_has_waiters(&s->guard));
			CHECK(!bank.progress.sleeping_for_count);
		}
		CHECK(!atomic_read(&entries) && atomic_read(&inside) == 1);
		retained = READ_ONCE(r->task->prio);
		CHECK(retained == (multi && !count ? second->base : r->base));
		release_reader(r);
		break;
	case GRANT_FIRST:
		release_reader(r);
		await(&first->ready);
		CHECK(!first->rc && first->order == 1);
		CHECK(rt_mutex_owner(gate) == first->task && atomic_read(&inside) == 100);
		send_kill();
		break;
	case RACE:
		if (skew < 0) {
			send_kill();
			udelay(-skew);
			release_reader(r);
		} else {
			release_reader(r);
			udelay(skew);
			send_kill();
		}
		await(&first->ready);
		break;
	case NO_SIG:
		release_reader(r);
		await(&first->ready);
		CHECK(!first->rc);
		break;
	default:
		CHECK(false);
	}
	complete(&first->leave);
	await(&r->done);
	await(&first->done);
	if (multi)
		await(&second->done);
	CHECK(!signal_pending(first->task));
	CHECK(!first->rc || first->rc == -EINTR);
	if (first->rc) {
		CHECK(send_ns && first->ret_ns >= send_ns);
		CHECK(!first->order && !first->unlock_ns && !first->out_ns);
		response = first->ret_ns - send_ns;
		CHECK(response <= 5ULL * NSEC_PER_SEC);
		cancelled++;
		timely += response <= 100 * NSEC_PER_MSEC;
	} else {
		CHECK(first->order == 1 && first->ret_ns >= r->unlock_ns);
		CHECK(first->out_ns >= first->unlock_ns && first->unlock_ns >= first->ret_ns);
	}
	if (multi) {
		CHECK(second->order == (first->rc ? 1 : 2));
		CHECK(second->ret_ns >= (first->rc ? r->unlock_ns : first->unlock_ns));
	}
	CHECK(atomic_read(&entries) == multi + !first->rc);
	check_empty();
	CHECK(down_write_trylock(&subject));
	check_write();
	up_write(&subject);
	check_empty();
	rechecked++;
	if (detail)
		pr_info("KA_CANCEL ROW n=%u group=%s i=%u run=%d slot=%d rid=%d event=%s multi=%d skew_us=%d w_cpu=%d base=%d boost=%d retained=%d final=%d send=%llu sent=%llu ret=%llu rc=%d order=%d response=%llu rd_unlock=%llu rd_out=%llu wr_unlock=%llu wr_out=%llu second=%d next_ret=%llu next_out=%llu clean=1 reacquire=1\n",
			serial, group, index, kind == RUN, slot, r->task->pid,
			events[event], multi, skew, writer_cpu, r->base, boost,
			retained, r->final, send_ns, sent_ns, first->ret_ns, first->rc,
			first->order, response, r->unlock_ns, r->out_ns,
			first->unlock_ns, first->out_ns, multi ? second->order : 0,
			multi ? second->ret_ns : 0, multi ? second->out_ns : 0);
}

static int by_time(const void *a, const void *b)
{
	u64 x = *(const u64 *)a, y = *(const u64 *)b;

	return (x > y) - (x < y);
}

static void releases(unsigned int n)
{
	unsigned int i;

	WRITE_ONCE(probe.active, true);
	for (i = 0; i < n; i++)
		run_one("release", i, HOLD, 0, i & 1 ? NO_SIG : SIG_FIRST,
			true, 0, READ_A, false);
	WRITE_ONCE(probe.active, false);
	CHECK(!probe.begin && probe.n == n && probe.slow + probe.deferred == n);
	sort(probe.ns, n, sizeof(*probe.ns), by_time, NULL);
	pr_info("KA_CANCEL RELEASE n=%u multi=%u slow=%u deferred=%u p99_ns=%llu max_ns=%llu balanced=1\n",
		n, n, probe.slow, probe.deferred,
		probe.ns[DIV_ROUND_UP(99 * n, 100) - 1], probe.ns[n - 1]);
}

static void ordered(int n)
{
	int kind, slot, event, i;

	for (kind = HOLD; kind <= RUN; kind++)
		for (slot = 0; slot < 2; slot++)
			for (event = SIG_FIRST; event <= GRANT_FIRST; event++)
				for (i = 0; i < n; i++)
					run_one("ordered", i, kind, slot, event,
						false, 0, READ_A, true);
}

static void races(int n)
{
	static const char * const groups[] = { "run", "sleep", "reuse" };
	int g, i;

	for (g = 0; g < 3; g++) {
		for (i = 0; i < n; i++) {
			u32 bits = get_random_u32();
			int kind = g == 0 || (g == 2 && (bits & 1)) ? RUN : HOLD;
			int slot = g == 2 ? 0 : !!(bits & 2);
			int id = g == 2 && (i & 1) ? READ_B : READ_A;
			int skew = (int)((bits >> 8) % 17) - 8;

			run_one(groups[g], i, kind, slot, i % 10 ? RACE : NO_SIG,
				i % 2 == 0, skew, id, true);
		}
	}
}

static void progress(int n)
{
	int i;

	for (i = 0; i < n; i++) {
		run_one("last", i, ANONYMOUS, 0, NO_SIG, true, 0, READ_A, false);
		run_one("cancel", i, ANONYMOUS, 0, SIG_FIRST, true, 0, READ_A, false);
		run_one("downgrade", i, DOWNGRADE, 0, NO_SIG, true, 0, READ_A, false);
	}
	pr_info("KA_CANCEL PROGRESS last=%d count_cancel=%d downgrade=%d empty_try=%d clean=1\n",
		n, n, n, n * 3);
}

static int __init cancel_test(void)
{
	cpumask_t saved;
	int i;

	if (!mode[0])
		return 0;
	pr_info("KA_CANCEL BEGIN mode=%s cpus=%u preempt=%d rt_debug=%d rwsem_debug=%d alloc_debug=%d\n",
		mode, num_online_cpus(), IS_ENABLED(CONFIG_PREEMPT_COUNT),
		IS_ENABLED(CONFIG_DEBUG_RT_MUTEXES), IS_ENABLED(CONFIG_DEBUG_RWSEMS),
		IS_ENABLED(CONFIG_DEBUG_LOCK_ALLOC));
	CHECK(num_online_cpus() >= 2 && cpu_online(0) && cpu_online(1));
	if (strcmp(mode, "release") && strcmp(mode, "progress"))
		CHECK(num_online_cpus() >= 4 && cpu_online(2) && cpu_online(3));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&subject, &bank);
	start_workers();
	if (!strcmp(mode, "smoke")) {
		ordered(1);
		races(3);
		progress(1);
		releases(4);
	} else if (!strcmp(mode, "ordered")) {
		ordered(100);
	} else if (!strcmp(mode, "race")) {
		races(50);
	} else if (!strcmp(mode, "release")) {
		releases(RELEASE_N);
	} else if (!strcmp(mode, "progress")) {
		progress(1000);
	} else {
		CHECK(false);
	}
	for (i = 0; i < WORKERS; i++) {
		WRITE_ONCE(work[i].stop, true);
		complete(&work[i].go);
		CHECK(!kthread_stop_put(work[i].task));
	}
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	CHECK(serial == rechecked);
	pr_info("KA_CANCEL END mode=%s total=%u cancel=%u within100ms=%u grants=%u reacquire=%u\n",
		mode, serial, cancelled, timely, serial - cancelled, rechecked);
	return 0;
}
late_initcall(cancel_test);
#else
void ka_cancel_probe(struct rw_semaphore *sem, int stage) { }
#endif
