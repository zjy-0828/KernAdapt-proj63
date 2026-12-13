// SPDX-License-Identifier: GPL-2.0-only
/* Explicitly gated disposable six-CPU guest functional fixture, not benchmark.
 * Production uses only the four new typed APIs. Backend/guard reads below
 * are test-only witnesses, never alternate acquisition or release paths.
 */
#include <linux/atomic.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/interrupt.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/moduleparam.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <linux/spinlock.h>
#include <linux/timer.h>
#include <uapi/linux/sched/types.h>
#include "../sched/sched.h"
#include "rtmutex_common.h"

#define LIMIT_NS (5ULL * NSEC_PER_SEC)
#define PI_BACKEND IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI)
#define SLOT_PI IS_ENABLED(CONFIG_PROJ63_RWLOCK_READER_PI)
#define HIGH_PRIO 19
#define BASE_PRIO 120
#define MAX_READERS 3
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
static_assert(PROJ63_RWSEM_READER_SLOTS == 2);
#endif

struct tr_case;
struct tr_reader {
	struct tr_case *c;
	struct task_struct *task;
	struct completion done;
	int index, held, permit, released, pre_prio, post_prio;
	int witness_tid, final_prio;
};

struct tr_actor_witness {
	int tid, base, eff, class, released;
};
struct tr_stage_witness {
	u64 ns;
	int first, left, writer, entered, gate_owner, backend_count;
	unsigned int raw_cnts;
	int raw_wait_lock;
	void *backend, *gate, *blocked;
	struct tr_actor_witness actor[MAX_READERS];
};
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
struct tr_slot_witness {
	void *guard;
	int reader, owner;
	unsigned long depth;
};
#endif

struct tr_case {
	struct proj63_thread_rwlock_reader lock;
	struct tr_reader r[MAX_READERS];
	struct task_struct *writer;
	struct completion writer_done;
	atomic_t readers;
	int n, attempted, entered;
	struct tr_stage_witness stage[MAX_READERS];
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	struct tr_slot_witness slot[PROJ63_RWSEM_READER_SLOTS];
#endif
};

static struct tr_case two, overflow;
static struct proj63_thread_rwlock_reader other;
static struct proj63_thread_rwlock legacy;
/* Strict RT-compatible lock nesting: hard IRQ uses a raw spinlock;
 * BH uses an independent native rwlock. No typed API in either callback.
 */
static DEFINE_RAW_SPINLOCK(raw_hard_control);
static DEFINE_RWLOCK(raw_soft_control);
static DECLARE_COMPLETION(soft_done);
static struct timer_list raw_timer;
static int started, hard_seen, irq_off, hard_try, soft_seen, soft_try;
static int hard_held, hard_irq_held, hard_released;
static int raw_hard_value, raw_soft_value = 67;

static void wait_flag(int *flag)
{
	u64 start = ktime_get_ns();

	while (!smp_load_acquire(flag)) {
		BUG_ON(ktime_get_ns() - start > LIMIT_NS);
		usleep_range(50, 120);
	}
}

static void busy_flag(int *flag)
{
	u64 start = ktime_get_ns();

	/* Must not sleep while holding this typed lock in either macro arm. */
	while (!smp_load_acquire(flag)) {
		BUG_ON(ktime_get_ns() - start > LIMIT_NS);
		cpu_relax();
	}
}

static void wait_done(struct completion *done)
{
	BUG_ON(!wait_for_completion_timeout(done, 5 * HZ));
}

static struct task_struct *spawn(int (*fn)(void *), void *arg, int cpu,
				int fifo, const char *name)
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *p = kthread_create(fn, arg, "%s", name);

	BUG_ON(IS_ERR(p));
	get_task_struct(p);
	kthread_bind(p, cpu);
	BUG_ON(sched_setscheduler_nocheck(p, fifo ? SCHED_FIFO : SCHED_NORMAL,
					&param));
	return p;
}

static int reader_fn(void *arg)
{
	struct tr_reader *r = arg;
	struct tr_case *c = r->c;

	BUG_ON(READ_ONCE(current->normal_prio) != BASE_PRIO);
	proj63_thread_reader_read_lock(&c->lock);
	atomic_inc(&c->readers);
	r->pre_prio = READ_ONCE(current->prio);
	smp_store_release(&r->held, 1);
	busy_flag(&r->permit);
	atomic_dec(&c->readers);
	proj63_thread_reader_read_unlock(&c->lock);
	r->post_prio = READ_ONCE(current->prio);
	smp_store_release(&r->released, 1);
	complete(&r->done);
	return 0;
}

static int writer_fn(void *arg)
{
	struct tr_case *c = arg;

	BUG_ON(READ_ONCE(current->normal_prio) != HIGH_PRIO);
	smp_store_release(&c->attempted, 1);
	proj63_thread_reader_write_lock(&c->lock);
	BUG_ON(atomic_read(&c->readers));
	smp_store_release(&c->entered, 1);
	proj63_thread_reader_write_unlock(&c->lock);
	complete(&c->writer_done);
	return 0;
}

#ifdef CONFIG_PROJ63_RWLOCK_PI
static struct rt_mutex_base *blocked_on(struct task_struct *p)
{
	struct rt_mutex_waiter *w;
	struct rt_mutex_base *lock = NULL;
	unsigned long flags;

	raw_spin_lock_irqsave(&p->pi_lock, flags);
	w = p->pi_blocked_on;
	if (w && w->task == p)
		lock = w->lock;
	raw_spin_unlock_irqrestore(&p->pi_lock, flags);
	return lock;
}
#endif

#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
static bool slot_matches(struct tr_case *c, int i, struct task_struct *p)
{
	struct proj63_rwsem_reader *s = &c->lock.bank.slots[i];
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&s->guard.wait_lock, flags);
	ok = READ_ONCE(s->task) == p && rt_mutex_owner(&s->guard) == p &&
	     READ_ONCE(s->depth) == (p ? 1UL : 0UL);
	raw_spin_unlock_irqrestore(&s->guard.wait_lock, flags);
	return ok;
}

/* The reader is held at its test gate; capture actual identity under wait_lock.
 * Never dereference an unexpected owner, and don't print while holding it.
 */
static void capture_slot(struct tr_case *c, int i)
{
	struct proj63_rwsem_reader *s = &c->lock.bank.slots[i];
	struct task_struct *p = c->r[i].task;
	struct tr_slot_witness *v = &c->slot[i];
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&s->guard.wait_lock, flags);
	ok = READ_ONCE(s->task) == p && rt_mutex_owner(&s->guard) == p &&
	     READ_ONCE(s->depth) == 1UL;
	if (ok) {
		v->guard = &s->guard;
		v->reader = task_pid_nr(READ_ONCE(s->task));
		v->owner = task_pid_nr(rt_mutex_owner(&s->guard));
		v->depth = READ_ONCE(s->depth);
	}
	raw_spin_unlock_irqrestore(&s->guard.wait_lock, flags);
	BUG_ON(!ok);
}
#endif

static void check_selected_layout(struct proj63_thread_rwlock_reader *l)
{
#ifdef CONFIG_PROJ63_RWLOCK_PI
	BUG_ON(l->backend.read_progress != &l->bank.progress);
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	BUG_ON(l->backend.reader_pi != l->bank.slots);
#else
	BUG_ON(l->backend.reader_pi != NULL);
#endif
#endif
#endif
}

/* At every witness all remaining readers are parked at a fixed busy gate.
 * No release permission changes until the coordinator has captured it.
 */
static bool stage_ready(struct tr_case *c, int first)
{
	int i, left = c->n - first;

	if (!smp_load_acquire(&c->attempted) || smp_load_acquire(&c->entered))
		return false;
	if (atomic_read(&c->readers) != left)
		return false;
#ifdef CONFIG_PROJ63_RWLOCK_PI
	if (rt_mutex_owner(&c->lock.backend.rwbase.rtmutex) != c->writer ||
	    atomic_read(&c->lock.backend.rwbase.readers) != left)
		return false;
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	if (first < PROJ63_RWSEM_READER_SLOTS) {
		if (!slot_matches(c, first, c->r[first].task) ||
		    blocked_on(c->writer) != &c->lock.bank.slots[first].guard ||
		    READ_ONCE(c->r[first].task->sched_class) != &rt_sched_class)
			return false;
	} else
#endif
	if (blocked_on(c->writer))
		return false;
#else
	if (!arch_spin_is_locked(&c->lock.backend.raw_lock.wait_lock) ||
	    !(atomic_read(&c->lock.backend.raw_lock.cnts) & _QW_WAITING))
		return false;
#endif
	for (i = 0; i < c->n; i++) {
		int expected = SLOT_PI && first < 2 && i == first ?
				HIGH_PRIO : BASE_PRIO;

		if (READ_ONCE(c->r[i].task->normal_prio) != BASE_PRIO ||
		    READ_ONCE(c->r[i].task->prio) != expected)
			return false;
		if (i < first &&
		    (!smp_load_acquire(&c->r[i].released) ||
		     READ_ONCE(c->r[i].post_prio) != BASE_PRIO))
			return false;
	}
	return true;
}

/* These class numbers mirror the existing stage4 diagnostic. */
static int tr_task_class(struct task_struct *p)
{
	const struct sched_class *class = READ_ONCE(p->sched_class);

#ifdef CONFIG_SCHED_CLASS_EXT
	if (class == &ext_sched_class)
		return 2;
#endif
	return class == &rt_sched_class ? 3 :
	       class == &fair_sched_class ? 1 : 0;
}

static bool capture_stage(struct tr_case *c, int first)
{
	struct tr_stage_witness *v = &c->stage[first];
	int i;

	if (!stage_ready(c, first))
		return false;

	v->ns = ktime_get_ns();
	v->first = first;
	v->left = atomic_read(&c->readers);
	v->writer = task_pid_nr(c->writer);
	v->entered = smp_load_acquire(&c->entered);
	v->backend = &c->lock.backend;
	v->gate = NULL;
	v->blocked = NULL;
	v->gate_owner = 0;
	v->backend_count = -1;
	v->raw_cnts = 0;
	v->raw_wait_lock = 0;
#ifdef CONFIG_PROJ63_RWLOCK_PI
	v->gate = &c->lock.backend.rwbase.rtmutex;
	v->blocked = blocked_on(c->writer);
	if (rt_mutex_owner(&c->lock.backend.rwbase.rtmutex) != c->writer)
		return false;
	v->gate_owner = task_pid_nr(c->writer);
	v->backend_count = atomic_read(&c->lock.backend.rwbase.readers);
	if (v->backend_count != v->left)
		return false;
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	if (first < PROJ63_RWSEM_READER_SLOTS) {
		if (v->blocked != &c->lock.bank.slots[first].guard)
			return false;
	} else
#endif
	if (v->blocked)
		return false;
#else
	v->raw_cnts = (unsigned int)atomic_read(&c->lock.backend.raw_lock.cnts);
	v->raw_wait_lock = arch_spin_is_locked(&c->lock.backend.raw_lock.wait_lock);
	if (!v->raw_wait_lock || !(v->raw_cnts & _QW_WAITING))
		return false;
#endif
	if (v->left != c->n - first || v->entered)
		return false;

	for (i = 0; i < c->n; i++) {
		struct tr_actor_witness *a = &v->actor[i];
		struct task_struct *p = c->r[i].task;
		bool receiver = SLOT_PI && first < 2 && i == first;

		a->tid = task_pid_nr(p);
		a->base = READ_ONCE(p->normal_prio);
		a->eff = READ_ONCE(p->prio);
		a->class = tr_task_class(p);
		a->released = smp_load_acquire(&c->r[i].released);
		if (a->base != BASE_PRIO || a->eff != (receiver ? HIGH_PRIO : BASE_PRIO) ||
		    (receiver && a->class != 3) || a->released != (i < first))
			return false;
	}
	/* Permissions have not changed; require the same complete witness again.
	 * This is a stable checkpoint, not a physical sleep claim.
	 */
	return stage_ready(c, first);
}

static void observe_stage(struct tr_case *c, int first)
{
	u64 start = ktime_get_ns();

	while (!capture_stage(c, first)) {
		BUG_ON(smp_load_acquire(&c->entered));
		BUG_ON(ktime_get_ns() - start > LIMIT_NS);
		usleep_range(50, 120);
	}
}

/* Print the fixed-size snapshots only after every actor has finished and
 * no test lock is held. No pointer is dereferenced from these snapshots.
 */
static void emit_case(struct tr_case *c)
{
	int first, i;

#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
		struct tr_slot_witness *s = &c->slot[i];

		pr_info("P63TR_SLOT n=%d slot=%d reader=%d guard=%px owner=%d depth=%lu\n",
			c->n, i, s->reader, s->guard, s->owner, s->depth);
	}
#endif
	for (first = 0; first < c->n; first++) {
		struct tr_stage_witness *v = &c->stage[first];

		pr_info("P63TR_STAGE n=%d first=%d left=%d writer=%d backend=%px gate=%px blocked=%px entered=%d ns=%llu gate_owner=%d backend_count=%d raw_cnts=0x%x raw_wait_lock=%d\n",
			c->n, v->first, v->left, v->writer, v->backend, v->gate,
			v->blocked, v->entered, v->ns, v->gate_owner,
			v->backend_count, v->raw_cnts, v->raw_wait_lock);
		for (i = 0; i < c->n; i++) {
			struct tr_actor_witness *a = &v->actor[i];

			pr_info("P63TR_ACTOR n=%d first=%d index=%d tid=%d base=%d eff=%d released=%d class=%d\n",
				c->n, first, i, a->tid, a->base, a->eff,
				a->released, a->class);
		}
	}
	for (i = 0; i < c->n; i++) {
		struct tr_reader *r = &c->r[i];

		pr_info("P63TR_READER_DONE n=%d index=%d tid=%d before=%d after=%d final=%d\n",
			c->n, i, r->witness_tid, r->pre_prio, r->post_prio, r->final_prio);
	}
}

static void reader_case(struct tr_case *c, int n)
{
	int i;

	c->n = n;
	atomic_set(&c->readers, 0);
	init_completion(&c->writer_done);
	proj63_thread_rwlock_reader_init(&c->lock);
	check_selected_layout(&c->lock);
	for (i = 0; i < n; i++) {
		struct tr_reader *r = &c->r[i];
		int cpu = i == 2 ? 4 : i + 1;

		r->c = c;
		r->index = i;
		init_completion(&r->done);
		r->task = spawn(reader_fn, r, cpu, 0, "p63tr/reader");
		wake_up_process(r->task);
		wait_flag(&r->held);
		BUG_ON(r->pre_prio != BASE_PRIO);
	}
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++)
		capture_slot(c, i);
#endif
	BUG_ON(atomic_read(&c->readers) != n);
	c->writer = spawn(writer_fn, c, 3, 80, "p63tr/writer");
	wake_up_process(c->writer);
	for (i = 0; i < n; i++) {
		observe_stage(c, i);
		smp_store_release(&c->r[i].permit, 1);
		wait_flag(&c->r[i].released);
		BUG_ON(c->r[i].post_prio != BASE_PRIO);
		if (i + 1 < n)
			BUG_ON(smp_load_acquire(&c->entered));
	}
	wait_done(&c->writer_done);
	BUG_ON(!smp_load_acquire(&c->entered) || atomic_read(&c->readers));
	for (i = 0; i < n; i++) {
		struct tr_reader *r = &c->r[i];

		wait_done(&r->done);
		r->witness_tid = task_pid_nr(r->task);
		r->final_prio = READ_ONCE(r->task->prio);
		BUG_ON(r->final_prio != BASE_PRIO || r->post_prio != BASE_PRIO);
		BUG_ON(kthread_stop_put(r->task));
	}
	BUG_ON(kthread_stop_put(c->writer));
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
	for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++)
		BUG_ON(!slot_matches(c, i, NULL));
#endif
#ifdef CONFIG_PROJ63_RWLOCK_PI
	BUG_ON(rwsem_is_locked(&c->lock.backend));
	BUG_ON(!list_empty(&c->lock.bank.progress.reader_waiters) ||
	       !list_empty(&c->lock.bank.progress.reader_grants));
#endif
	/* Reacquire once through the public new API; no private unlock calls. */
	proj63_thread_reader_write_lock(&c->lock);
	proj63_thread_reader_write_unlock(&c->lock);
	emit_case(c);
	pr_info("P63TR_CASE n=%d exclusive=1 drained=1 restored=%d reacquire=1\n",
		n, n);
}

static void check_distinct(void)
{
	proj63_thread_rwlock_reader_init(&other);
	check_selected_layout(&other);
	proj63_thread_rwlock_init(&legacy);
#ifdef CONFIG_PROJ63_RWLOCK_PI
	BUG_ON(legacy.backend.read_progress != NULL);
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	BUG_ON(legacy.backend.reader_pi != NULL);
#endif
#endif
	proj63_thread_reader_read_lock(&other);
	proj63_thread_reader_read_unlock(&other);
	proj63_thread_reader_write_lock(&other);
	proj63_thread_reader_write_unlock(&other);
	proj63_thread_read_lock(&legacy);
	proj63_thread_read_unlock(&legacy);
	proj63_thread_write_lock(&legacy);
	proj63_thread_write_unlock(&legacy);
	pr_info("P63TR_DISTINCT legacy=%px new=%px legacy_unchanged=1 uncontended=1\n",
		&legacy, &other);
}

static void hard_fn(void *unused)
{
	hard_seen = !!in_hardirq();
	irq_off = irqs_disabled();
	raw_spin_lock(&raw_hard_control);
	hard_held = raw_spin_is_locked(&raw_hard_control);
	hard_irq_held = irqs_disabled();
	hard_try = raw_spin_trylock(&raw_hard_control);
	BUG_ON(hard_try);
	raw_hard_value = 67;
	raw_spin_unlock(&raw_hard_control);
	hard_released = !raw_spin_is_locked(&raw_hard_control);
}

static void soft_fn(struct timer_list *unused)
{
	soft_seen = !!in_serving_softirq();
	write_lock_bh(&raw_soft_control);
	soft_try = read_trylock(&raw_soft_control);
	BUG_ON(soft_try || raw_soft_value != 67);
	raw_soft_value++;
	write_unlock_bh(&raw_soft_control);
	complete(&soft_done);
}

static int run(const char *v, const struct kernel_param *kp)
{
	int cpu;

	if (!sysfs_streq(v, "1") ||
	    current->nr_cpus_allowed != 1 ||
	    !cpumask_test_cpu(0, current->cpus_ptr))
		return -EINVAL;
	for (cpu = 0; cpu < 6; cpu++)
		if (!cpu_online(cpu))
			return -ENODEV;
	if (xchg(&started, 1))
		return -EBUSY;

	pr_info("P63TR_START pi=%d slot_pi=%d cpus=6\n", PI_BACKEND, SLOT_PI);
	check_distinct();
	reader_case(&two, 2);
	reader_case(&overflow, 3);
	BUG_ON(smp_call_function_single(5, hard_fn, NULL, 1));
	timer_setup(&raw_timer, soft_fn, 0);
	mod_timer(&raw_timer, jiffies + 1);
	wait_done(&soft_done);
	timer_delete_sync(&raw_timer);
	BUG_ON(!hard_seen || !irq_off || !hard_held || !hard_irq_held ||
	       !hard_released || hard_try || !soft_seen ||
	       raw_hard_value != 67 || raw_soft_value != 68);
	pr_info("P63TR_RAW hard_kind=raw_spinlock soft_kind=native_rwlock hard=%d irq_off=%d hard_held=%d hard_irq_held=%d hard_try=%d hard_released=%d soft=%d soft_try=%d hard_value=%d soft_value=%d hard_lock=%px soft_lock=%px\n",
		hard_seen, irq_off, hard_held, hard_irq_held, hard_try, hard_released,
		soft_seen, soft_try, raw_hard_value, raw_soft_value,
		&raw_hard_control, &raw_soft_control);
	pr_info("P63TR_DONE cases=2 raw=1 legacy=1\n");
	return 0;
}
static const struct kernel_param_ops ops = { .set = run };
module_param_cb(run, &ops, NULL, 0200);
