// SPDX-License-Identifier: GPL-2.0-only
/* Built into disposable P/C guests only. No activity without p63.check=1. */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/mutex.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if defined(CONFIG_PROJ63_MUTEX_PI) && defined(CONFIG_PROJ63_RWSEM_PI) && \
    defined(CONFIG_PROJ63_RWSEM_READER_PI) && defined(CONFIG_PROJ63_RWLOCK_PI) && \
    defined(CONFIG_PROJ63_RWLOCK_READER_PI)

#define CHECK(x) do { if (!(x)) panic("P63CHECK FAIL line=%d", __LINE__); } while (0)
#define LIMIT (5 * HZ)
#define ROUNDS 256

static bool enabled;

static int __init select_check(char *s)
{
	enabled = !strcmp(s, "1");
	return 1;
}
__setup("p63.check=", select_check);

static DEFINE_MUTEX(mx);
static struct rw_semaphore sem;
static struct proj63_rwsem_reader_bank bank;
static struct proj63_thread_rwlock_reader typed;
static DECLARE_COMPLETION(run_pair);
static atomic_t occupancy = ATOMIC_INIT(0);

enum op { MX_WAIT, WR_WAIT, T_READ, T_WRITE, RD_LOOP, WR_LOOP, RD_PROBE };

struct actor {
	struct task_struct *task;
	struct completion ready, done;
	enum op op;
	int base, final, count;
	bool release;
};

static struct actor a, b, c;

static void gate(struct completion *event)
{
	CHECK(wait_for_completion_timeout(event, LIMIT));
}

static void progress(struct actor *p)
{
	bool writer = p->op == WR_LOOP;
	int i;

	complete(&p->ready);
	gate(&run_pair);
	for (i = 0; i < ROUNDS; i++) {
		if (writer)
			down_write(&sem);
		else
			down_read(&sem);
		CHECK(atomic_inc_return(&occupancy) == 1);
		p->count++;
		udelay(2);
		CHECK(!atomic_dec_return(&occupancy));
		if (writer)
			up_write(&sem);
		else
			up_read(&sem);
	}
}

static int worker(void *arg)
{
	struct actor *p = arg;
	unsigned long until;
	int ret = 0;

	p->base = current->normal_prio;
	switch (p->op) {
	case MX_WAIT:
		allow_signal(SIGUSR1);
		ret = mutex_lock_interruptible(&mx);
		if (!ret)
			mutex_unlock(&mx);
		break;
	case WR_WAIT:
		allow_signal(SIGKILL);
		ret = down_write_killable(&sem);
		if (!ret)
			up_write(&sem);
		break;
	case T_READ:
		proj63_thread_reader_read_lock(&typed);
		until = jiffies + LIMIT;
		complete(&p->ready);
		/* The typed contract forbids sleeping inside this section. */
		while (!smp_load_acquire(&p->release)) {
			CHECK(time_before(jiffies, until));
			cpu_relax();
		}
		proj63_thread_reader_read_unlock(&typed);
		break;
	case T_WRITE:
		proj63_thread_reader_write_lock(&typed);
		CHECK(smp_load_acquire(&a.release) && smp_load_acquire(&b.release));
		proj63_thread_reader_write_unlock(&typed);
		break;
	case RD_PROBE:
		CHECK(!down_write_trylock(&sem));
		CHECK(down_read_trylock(&sem));
		up_read(&sem);
		break;
	case RD_LOOP:
	case WR_LOOP:
		progress(p);
		break;
	}
	p->final = READ_ONCE(current->prio);
	complete(&p->done);
	return ret;
}

static void spawn(struct actor *p, enum op op, int cpu, int fifo)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *t;

	*p = (struct actor){ .op = op };
	init_completion(&p->ready);
	init_completion(&p->done);
	t = kthread_create(worker, p, "p63check/%d", cpu);
	CHECK(!IS_ERR(t));
	p->task = get_task_struct(t);
	kthread_bind(t, cpu);
	CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &param));
	wake_up_process(t);
}

static void join(struct actor *p, int expected)
{
	gate(&p->done);
	CHECK(kthread_stop_put(p->task) == expected);
	CHECK(p->final == p->base);
}

static void donation(struct task_struct *owner, struct actor *waiter)
{
	unsigned long until = jiffies + LIMIT;

	for (;;) {
		if (READ_ONCE(waiter->task->pi_blocked_on) &&
		    READ_ONCE(owner->prio) == READ_ONCE(waiter->task->normal_prio))
			return;
		CHECK(time_before(jiffies, until));
		usleep_range(100, 250);
	}
}

static void cancel_top(enum op op)
{
	int base = current->normal_prio;
	int low, high;

	CHECK(current->prio == base);
	if (op == MX_WAIT)
		mutex_lock(&mx);
	else
		down_write(&sem);
	spawn(&a, op, 1, 40);
	donation(current, &a);
	low = READ_ONCE(current->prio);
	spawn(&b, op, 2, 75);
	donation(current, &b);
	high = READ_ONCE(current->prio);
	CHECK(high < low && low < base);
	CHECK(!send_sig(op == MX_WAIT ? SIGUSR1 : SIGKILL, b.task, 1));
	join(&b, -EINTR);
	donation(current, &a);
	CHECK(READ_ONCE(current->prio) == low && !completion_done(&a.done));
	if (op == MX_WAIT)
		mutex_unlock(&mx);
	else
		up_write(&sem);
	join(&a, 0);
	CHECK(READ_ONCE(current->prio) == base);
	pr_info("P63CHECK %s cancel rc=%d prio=%d,%d,%d,%d,%d\n",
		op == MX_WAIT ? "mutex" : "rwsem", -EINTR, base, low, high, low, base);
}

static void two_readers(void)
{
	int first, second, donated;

	proj63_thread_rwlock_reader_init(&typed);
	spawn(&a, T_READ, 1, 20);
	gate(&a.ready);
	spawn(&b, T_READ, 2, 25);
	gate(&b.ready);
	first = a.base;
	second = b.base;
	spawn(&c, T_WRITE, 3, 75);
	donation(a.task, &c);
	donated = READ_ONCE(a.task->prio);
	CHECK(donated < first && donated < second && READ_ONCE(b.task->prio) == second);
	smp_store_release(&a.release, true);
	join(&a, 0);
	donation(b.task, &c);
	CHECK(READ_ONCE(b.task->prio) == donated && !completion_done(&c.done));
	smp_store_release(&b.release, true);
	join(&b, 0);
	join(&c, 0);
	pr_info("P63CHECK typed readers=%d,%d donor=%d restored=%d,%d\n",
		first, second, donated, a.final, b.final);
}

/* Ensure the native non-RT API is still a spin lock in this PI guest. */
static DEFINE_RWLOCK(spin_control);

static void spin_context(void)
{
	unsigned long flags;
	int count = preempt_count();

	CHECK(!irqs_disabled() && preemptible() && !in_softirq());
	read_lock(&spin_control);
	CHECK(!preemptible() && preempt_count() > count && !irqs_disabled());
	read_unlock(&spin_control);
	CHECK(preempt_count() == count && !irqs_disabled());
	write_lock(&spin_control);
	CHECK(!preemptible() && preempt_count() > count && !irqs_disabled());
	write_unlock(&spin_control);
	CHECK(preempt_count() == count && !irqs_disabled());
	read_lock_irqsave(&spin_control, flags);
	CHECK(irqs_disabled() && preempt_count() > count);
	read_unlock_irqrestore(&spin_control, flags);
	CHECK(!irqs_disabled() && preempt_count() == count);
	write_lock_irqsave(&spin_control, flags);
	CHECK(irqs_disabled() && preempt_count() > count);
	write_unlock_irqrestore(&spin_control, flags);
	CHECK(!irqs_disabled() && preempt_count() == count);
	read_lock_bh(&spin_control);
	CHECK(in_softirq() && !irqs_disabled() && !preemptible());
	read_unlock_bh(&spin_control);
	CHECK(!in_softirq() && preempt_count() == count);
	write_lock_bh(&spin_control);
	CHECK(in_softirq() && !irqs_disabled() && !preemptible());
	write_unlock_bh(&spin_control);
	CHECK(!in_softirq() && preempt_count() == count && !irqs_disabled());
	pr_info("P63CHECK native rwlock read_write=1 preempt=1 irqsave=1 bh=1 restored=1\n");
}

static int __init regress(void)
{
	int cpu;
	cpumask_t saved;

	if (!enabled)
		return 0;
	for (cpu = 0; cpu < 6; cpu++)
		CHECK(cpu_online(cpu));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	spin_context();
	init_rwsem_reader_pi(&sem, &bank);
	cancel_top(MX_WAIT);
	cancel_top(WR_WAIT);
	down_write(&sem);
	downgrade_write(&sem);
	spawn(&a, RD_PROBE, 1, 40);
	join(&a, 0);
	up_read(&sem);
	CHECK(down_write_trylock(&sem));
	up_write(&sem);
	pr_info("P63CHECK rwsem downgrade shared=1 exclusive_after=1\n");
	spawn(&a, RD_LOOP, 1, 40);
	spawn(&b, WR_LOOP, 2, 40);
	gate(&a.ready);
	gate(&b.ready);
	complete_all(&run_pair);
	join(&a, 0);
	join(&b, 0);
	CHECK(a.count == ROUNDS && b.count == ROUNDS && !atomic_read(&occupancy));
	pr_info("P63CHECK progress reads=%d writes=%d\n", a.count, b.count);
	two_readers();
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	pr_info("P63CHECK PASS\n");
	return 0;
}
late_initcall(regress);
#endif
