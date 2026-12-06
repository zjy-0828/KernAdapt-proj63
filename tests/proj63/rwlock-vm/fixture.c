// SPDX-License-Identifier: GPL-2.0-only
/* AI-assisted proj63 experimental fixture. Discard the guest after each boot. */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

struct actor {
	const char *role;
	bool write;
	struct task_struct *task;
	struct completion done;
	int started, entered, release, baseline, held_pc, exit_prio, exit_pc;
};

struct observation {
	const char *role, *phase;
	int tid, cpu, base, eff, readers, writers, state, evidence;
};

static struct proj63_thread_rwlock lock;
static DEFINE_RWLOCK(native);
static atomic_t readers, writers, violations;
static struct observation obs[20];
static int used;
static bool enabled;
static atomic_t ran = ATOMIC_INIT(0);

static int __init select_test(char *value)
{
	enabled = !strcmp(value, "1");
	return 1;
}
__setup("proj63.rwlock=", select_test);

static void check(bool ok)
{
	if (!ok)
		atomic_inc(&violations);
}

/* Bounded: actor spins while holding the native lock, never sleeps or prints. */
static bool spin_gate(int *word)
{
	unsigned long limit = jiffies + 3 * HZ;

	while (!smp_load_acquire(word)) {
		if (time_after(jiffies, limit))
			return false;
		cpu_relax();
	}
	return true;
}

static int worker(void *arg)
{
	struct actor *a = arg;

	a->baseline = preempt_count();
	smp_store_release(&a->started, 1);
	if (a->write) {
		proj63_thread_write_lock(&lock);
		check(atomic_inc_return(&writers) == 1 && !atomic_read(&readers));
	} else {
		proj63_thread_read_lock(&lock);
		atomic_inc(&readers);
		check(!atomic_read(&writers));
	}
	a->held_pc = preempt_count() - a->baseline;
	smp_store_release(&a->entered, 1);
	check(spin_gate(&a->release));
	if (a->write) {
		atomic_dec(&writers);
		proj63_thread_write_unlock(&lock);
	} else {
		atomic_dec(&readers);
		proj63_thread_read_unlock(&lock);
	}
	a->exit_prio = READ_ONCE(current->prio);
	a->exit_pc = preempt_count() - a->baseline;
	complete(&a->done);
	return 0;
}

static void prepare(struct actor *a, const char *role, bool write, int fifo, int cpu)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *p;

	*a = (struct actor){ .role = role, .write = write };
	init_completion(&a->done);
	p = kthread_create(worker, a, "p63tl-%s", role);
	if (IS_ERR(p))
		panic("P63TL kthread %s", role);
	a->task = get_task_struct(p);
	kthread_bind(p, cpu);
	if (sched_setscheduler_nocheck(p, SCHED_FIFO, &param))
		panic("P63TL priority %s", role);
}

/* A freshly created kthread can run briefly before kthread_bind(). Finish
 * all creations first so no bootstrap work is starved by a FIFO holder.
 */
static void start(struct actor *a)
{
	wake_up_process(a->task);
	if (!spin_gate(&a->started))
		panic("P63TL worker not started %s", a->role);
}

/* Controller on CPU 0 is the only producer and prints after all workers exit. */
static void record(struct actor *a, const char *phase, int evidence)
{
	struct task_struct *p = a->task;
	struct observation *o;

	if (used >= ARRAY_SIZE(obs))
		panic("P63TL observation overflow");
	o = &obs[used++];
	*o = (struct observation) {
		.role = a->role, .phase = phase, .tid = task_pid_nr(p),
		.cpu = task_cpu(p), .base = READ_ONCE(p->normal_prio),
		.eff = READ_ONCE(p->prio), .state = READ_ONCE(p->__state),
		.readers = atomic_read(&readers), .writers = atomic_read(&writers),
		.evidence = evidence,
	};
}

static void acquired(struct actor *a)
{
	if (!spin_gate(&a->entered))
		panic("P63TL no acquisition %s", a->role);
	record(a, "acquired", a->held_pc);
}

static void release(struct actor *a)
{
	smp_store_release(&a->release, 1);
	if (!wait_for_completion_timeout(&a->done, 3 * HZ))
		panic("P63TL join timeout %s", a->role);
	/* Keep the task reference through the snapshot; task may have exited. */
	record(a, "released", a->exit_pc);
	obs[used - 1].eff = a->exit_prio;
	check(kthread_stop_put(a->task) == 0);
}

static void waiting(struct actor *a, struct actor *owner)
{
	unsigned long began = jiffies;
	unsigned long limit = began + 2 * HZ;
	int evidence, contended = 0, blocker_match = -1, inactive = -1;

	for (;;) {
#ifdef CONFIG_PROJ63_RWLOCK_PI
		unsigned long tag = a->write ? BLOCKER_TYPE_RWSEM_WRITER :
					       BLOCKER_TYPE_RWSEM_READER;
		blocker_match = READ_ONCE(a->task->blocker) == ((unsigned long)&lock.backend | tag);
		contended = rwsem_is_contended(&lock.backend);
		inactive = 0;
		if (READ_ONCE(a->task->__state) == TASK_UNINTERRUPTIBLE &&
		    blocker_match && contended && !READ_ONCE(a->task->on_cpu))
			inactive = !!wait_task_inactive(a->task, TASK_UNINTERRUPTIBLE);
		evidence = inactive;
#else
		struct qrwlock *q = &lock.backend.raw_lock;
		int bits = atomic_read(&q->cnts);

		evidence = 0;
		contended = arch_rwlock_is_contended(q);
		if (READ_ONCE(a->task->__state) == TASK_RUNNING &&
		    READ_ONCE(a->task->on_cpu) && contended &&
		    (a->write ? !!(bits & _QW_WAITING) :
		     ((bits & _QW_LOCKED) && (bits >> _QR_SHIFT) == 1)))
			evidence = bits;
#endif
		if (evidence)
			break;
		if (time_after(jiffies, limit))
			panic("P63TL no wait %s state=%u on_cpu=%d blocker_match=%d contended=%d inactive=%d started=%d entered=%d owner_cpu_active=%d owner_release=%d readers=%d writers=%d elapsed_jiffies=%lu",
			      a->role, READ_ONCE(a->task->__state), READ_ONCE(a->task->on_cpu),
			      blocker_match, contended, inactive, smp_load_acquire(&a->started),
			      smp_load_acquire(&a->entered), READ_ONCE(owner->task->on_cpu),
			      smp_load_acquire(&owner->release), atomic_read(&readers),
			      atomic_read(&writers), jiffies - began);
		usleep_range(100, 200);
	}
	check(!smp_load_acquire(&a->entered));
	record(a, "waiting", evidence);
}

static void holder(struct actor *a, const char *phase)
{
	int identity;
#ifdef CONFIG_PROJ63_RWLOCK_PI
	identity = a->write ? rwsem_owner(&lock.backend) == a->task :
		!rwsem_owner(&lock.backend) && is_rwsem_reader_owned(&lock.backend);
#else
	identity = a->write ? READ_ONCE(lock.backend.owner) == a->task :
		(atomic_read(&lock.backend.raw_lock.cnts) >> _QR_SHIFT) ==
			atomic_read(&readers);
#endif
	record(a, phase, identity);
}

static void dump(const char *scenario)
{
	int i;

	check(!atomic_read(&readers) && !atomic_read(&writers));
	for (i = 0; i < used; i++) {
		const struct observation *o = &obs[i];

		pr_info("P63TL case=%s role=%s phase=%s tid=%d cpu=%d base=%d eff=%d readers=%d writers=%d state=%d evidence=%d\n",
			scenario, o->role, o->phase, o->tid, o->cpu, o->base, o->eff,
			o->readers, o->writers, o->state, o->evidence);
	}
	pr_info("P63TL_END case=%s violations=%d\n", scenario, atomic_xchg(&violations, 0));
	used = 0;
}

/* rtmutex may legally spin on a running owner on SMP. The same FIFO90 task
 * becomes runnable on CPU1 in both images. It preempts a sleepable holder;
 * a native rwlock holder cannot be preempted until it drops its lock.
 */
struct pulse {
	struct task_struct *task;
	struct completion done;
	int active, release, cpu, base;
};

static int preempt_holder(void *arg)
{
	struct pulse *p = arg;

	p->cpu = task_cpu(current);
	p->base = READ_ONCE(current->normal_prio);
	smp_store_release(&p->active, 1);
	check(spin_gate(&p->release));
	complete(&p->done);
	return 0;
}

static void prepare_pulse(struct pulse *p)
{
	struct sched_param param = { .sched_priority = 90 };

	*p = (struct pulse){};
	init_completion(&p->done);
	p->task = kthread_create(preempt_holder, p, "p63tl-pulse");
	if (IS_ERR(p->task))
		panic("P63TL pulse create");
	get_task_struct(p->task);
	kthread_bind(p->task, 1);
	if (sched_setscheduler_nocheck(p->task, SCHED_FIFO, &param))
		panic("P63TL pulse priority");
}

static void writer_case(bool high_writes)
{
	const char *name = high_writes ? "writer_writer" : "writer_reader";
	struct actor low, high;
	struct pulse pulse;
	int active, owner_running;

	prepare(&low, "L", true, 20, 1);
	prepare(&high, "H", high_writes, 80, 2);
	prepare_pulse(&pulse);
	start(&low);
	acquired(&low);
	wake_up_process(pulse.task);
	/* With preemption enabled, wait for positive proof of the preemption
	 * before letting H approach the lock. A native spin holder cannot allow
	 * the pulse to run yet. Both arms wake the same task at the same point.
	 */
	if (!low.held_pc && !spin_gate(&pulse.active))
		panic("P63TL preemptible owner did not yield CPU1 to FIFO90");
	start(&high);
	waiting(&high, &low);
	active = smp_load_acquire(&pulse.active);
	owner_running = READ_ONCE(low.task->on_cpu);
	holder(&low, "with_waiter");
	smp_store_release(&pulse.release, 1);
	release(&low);
	acquired(&high);
	release(&high);
	if (!wait_for_completion_timeout(&pulse.done, 3 * HZ))
		panic("P63TL no pulse completion");
	check(!kthread_stop_put(pulse.task));
	pr_info("P63TL_PULSE case=%s active=%d owner_on_cpu=%d done=1 cpu=%d base=%d\n",
		name, active, owner_running, pulse.cpu, pulse.base);
	dump(name);
}

static void reader_case(void)
{
	struct actor first, second, high;

	prepare(&first, "R1", false, 20, 1);
	prepare(&second, "R2", false, 40, 2);
	prepare(&high, "W", true, 80, 3);
	start(&first);
	acquired(&first);
	start(&second);
	acquired(&second);
	start(&high);
	waiting(&high, &first);
	holder(&first, "shared");
	holder(&second, "shared");
	release(&second);
	holder(&first, "last");
	check(!smp_load_acquire(&high.entered));
	release(&first);
	acquired(&high);
	release(&high);
	dump("readers_writer");
}

struct contract { const char *name; int held, irq, bh, after, restored; };
#define SAMPLE_NATIVE(label, take, drop) do {				\
	int before = preempt_count();					\
	bool start_irq = irqs_disabled();				\
	take;								\
	c = (struct contract){ label, preempt_count() - before,		\
		irqs_disabled(), !!softirq_count(), 0, 0 };		\
	drop;								\
	c.after = preempt_count() - before;				\
	c.restored = irqs_disabled() == start_irq;			\
	pr_info("P63TL_NATIVE op=%s held=%d irq=%d bh=%d after=%d restored=%d\n", \
		c.name, c.held, c.irq, c.bh, c.after, c.restored);	\
} while (0)

static void native_contracts(void)
{
	unsigned long flags;
	struct contract c;

	SAMPLE_NATIVE("read", read_lock(&native), read_unlock(&native));
	SAMPLE_NATIVE("write", write_lock(&native), write_unlock(&native));
	SAMPLE_NATIVE("read_irqsave", read_lock_irqsave(&native, flags),
		      read_unlock_irqrestore(&native, flags));
	SAMPLE_NATIVE("write_irqsave", write_lock_irqsave(&native, flags),
		      write_unlock_irqrestore(&native, flags));
	SAMPLE_NATIVE("read_bh", read_lock_bh(&native), read_unlock_bh(&native));
	SAMPLE_NATIVE("write_bh", write_lock_bh(&native), write_unlock_bh(&native));
}

static int run(const char *value, const struct kernel_param *kp)
{
	if (!enabled || !sysfs_streq(value, "1") || system_state != SYSTEM_RUNNING)
		return -EINVAL;
	if (atomic_xchg(&ran, 1))
		return -EBUSY;
	if (num_online_cpus() != 4 || set_cpus_allowed_ptr(current, cpumask_of(0)))
		return -EINVAL;
	proj63_thread_rwlock_init(&lock);
	pr_info("P63TL_BEGIN pi=%d control=%d\n", IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI),
		task_cpu(current));
	writer_case(false);
	writer_case(true);
	reader_case();
	native_contracts();
	return 0;
}

static const struct kernel_param_ops ops = { .set = run };
module_param_cb(run, &ops, NULL, 0200);
