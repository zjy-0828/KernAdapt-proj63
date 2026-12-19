// SPDX-License-Identifier: GPL-2.0-only
/*
 * KernAdapt stage 3, AI-assisted. Built into disposable non-RT x86 guests.
 * Inspect existing queues. No scheduler, lock implementation or ABI changes.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/proj63_thread_rwlock_reader.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/ww_mutex.h>
#include <uapi/linux/sched/types.h>

#include "mutex.h"
#include "rtmutex_common.h"

#define LIMIT (5 * HZ)
#define CHECK(x) do { if (unlikely(!(x))) \
	panic("KA_CONFIG FAIL i=%u line=%d check=%s", round_id, __LINE__, #x); \
} while (0)

enum operation {
	MUTEX_REQ, READ_REQ, WRITE_REQ, TRANSFER, HOLD, TYPED_READ, TYPED_WRITE,
	TYPED_WAIT, WOUND, DIE, RETIRE
};
enum route { BLOCKING, KILLABLE, INTERRUPTIBLE };

struct job {
	struct task_struct *task;
	struct completion go, ready, leave, done;
	enum operation op;
	enum route route;
	bool nested, entered, held, release;
	int rc;
};

static struct job a, b, high;
static struct mutex mx;
static struct rw_semaphore sem, inner;
static struct proj63_rwsem_reader_bank bank, second;
static struct proj63_thread_rwlock_reader typed;
static DEFINE_WW_CLASS(ww);
static DEFINE_WD_CLASS(wd);
static struct ww_mutex left, right;
static unsigned int round_id;
static char mode[16];
static bool may_enter;

static int __init select_config(char *s)
{
	CHECK(strscpy(mode, s, sizeof(mode)) > 0);
	return 1;
}
__setup("ka_config=", select_config);

static void take(struct completion *c)
{
	CHECK(wait_for_completion_timeout(c, LIMIT));
}

static void pause_until(unsigned long end)
{
	CHECK(time_before(jiffies, end));
	usleep_range(20, 60);
}

static unsigned long blocker(struct task_struct *t)
{
#ifdef CONFIG_DETECT_HUNG_TASK_BLOCKER
	return READ_ONCE(t->blocker);
#else
	return 0;
#endif
}

static bool ka_config_idle(struct task_struct *t)
{
	return !READ_ONCE(t->pi_blocked_on) && !blocker(t) &&
		READ_ONCE(t->prio) == t->normal_prio;
}

/* A waiter is stack allocated. Never follow one after dropping wait_lock. */
static bool __maybe_unused edge(struct rt_mutex_base *r, struct task_struct *owner)
{
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&r->wait_lock, flags);
	ok = rt_mutex_owner(r) == owner && rt_mutex_has_waiters(r) &&
		rt_mutex_top_waiter(r)->task == high.task &&
		READ_ONCE(high.task->pi_blocked_on) == rt_mutex_top_waiter(r) &&
		READ_ONCE(owner->prio) == high.task->normal_prio;
	raw_spin_unlock_irqrestore(&r->wait_lock, flags);
	return ok;
}

static bool writer_is_current(void)
{
#ifdef CONFIG_DETECT_HUNG_TASK_BLOCKER
	if (rwsem_owner(&sem) != current || is_rwsem_reader_owned(&sem))
		return false;
#endif
#ifdef CONFIG_PROJ63_RWSEM_PI
	return rt_mutex_owner(&sem.rwbase.rtmutex) == current &&
		atomic_read(&sem.rwbase.readers) == WRITER_BIAS;
#else
	/* A sleeping writer may leave the RWSEM_NONSPINNABLE bit set. */
	return (atomic_long_read(&sem.owner) & ~3UL) == (unsigned long)current;
#endif
}

static bool queued(enum operation op)
{
	if (op == MUTEX_REQ) {
		if (mutex_get_owner(&mx) != (unsigned long)current)
			return false;
#ifdef CONFIG_PROJ63_MUTEX_PI
		return edge(&mx.rtmutex, current);
#else
		{
			unsigned long flags;
			bool found;

			raw_spin_lock_irqsave(&mx.wait_lock, flags);
			found = !list_empty(&mx.wait_list) &&
				list_first_entry(&mx.wait_list, struct mutex_waiter,
						 list)->task == high.task;
			raw_spin_unlock_irqrestore(&mx.wait_lock, flags);
			return found && !READ_ONCE(high.task->pi_blocked_on);
		}
#endif
	}
	if (!writer_is_current() || !rwsem_is_contended(&sem))
		return false;
#ifdef CONFIG_PROJ63_RWSEM_PI
	return edge(&sem.rwbase.rtmutex, current);
#else
	return !READ_ONCE(high.task->pi_blocked_on);
#endif
}

static void cleared(void)
{
	CHECK(!mutex_is_locked(&mx) && !mutex_get_owner(&mx));
	CHECK(!rwsem_is_locked(&sem) && !rwsem_is_contended(&sem));
	CHECK(!rwsem_is_locked(&inner) && !rwsem_is_contended(&inner));
	CHECK(ka_config_idle(current) && !task_has_pi_waiters(current));
#ifdef CONFIG_PROJ63_MUTEX_PI
	CHECK(!rt_mutex_has_waiters(&mx.rtmutex));
#else
	CHECK(list_empty(&mx.wait_list));
#endif
#ifdef CONFIG_PROJ63_RWSEM_PI
	CHECK(!rt_mutex_owner(&sem.rwbase.rtmutex));
	CHECK(!rt_mutex_owner(&inner.rwbase.rtmutex));
	CHECK(!bank.progress.sleeping_for_count);
	CHECK(list_empty(&bank.progress.reader_waiters));
	CHECK(list_empty(&bank.progress.reader_grants));
	CHECK(!rt_mutex_base_is_locked(&bank.progress.writer_admission));
	CHECK(!rt_mutex_base_is_locked(&bank.progress.writer_spare));
#endif
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	{
		int i;

		for (i = 0; i < PROJ63_RWSEM_READER_SLOTS; i++) {
			struct proj63_rwsem_reader *s = &bank.slots[i];
			struct proj63_rwsem_reader *t = &second.slots[i];

			CHECK(!s->task && !s->depth && !rt_mutex_owner(&s->guard));
			CHECK(!t->task && !t->depth && !rt_mutex_owner(&t->guard));
			CHECK(!rt_mutex_has_waiters(&s->guard));
			CHECK(!rt_mutex_has_waiters(&t->guard));
		}
	}
#endif
}

static void request(struct job *j)
{
	int rc = 0;

	if (j->op == MUTEX_REQ) {
		CHECK(!mutex_trylock(&mx));
		if (j->route == INTERRUPTIBLE)
			rc = j->nested ? mutex_lock_interruptible_nested(&mx, 1) :
				mutex_lock_interruptible(&mx);
		else if (j->route == KILLABLE)
			rc = j->nested ? mutex_lock_killable_nested(&mx, 1) :
				mutex_lock_killable(&mx);
		else if (j->nested)
			mutex_lock_nested(&mx, 1);
		else
			mutex_lock(&mx);
	} else if (j->op == READ_REQ) {
		CHECK(!down_read_trylock(&sem));
		if (j->route == INTERRUPTIBLE)
			rc = down_read_interruptible(&sem);
		else if (j->route == KILLABLE)
			rc = j->nested ? down_read_killable_nested(&sem, 1) :
				down_read_killable(&sem);
		else if (j->nested)
			down_read_nested(&sem, 1);
		else
			down_read(&sem);
	} else {
		CHECK(!down_write_trylock(&sem));
		if (j->route == KILLABLE)
			rc = j->nested ? down_write_killable_nested(&sem, 1) :
				down_write_killable(&sem);
		else if (j->nested)
			down_write_nested(&sem, 1);
		else
			down_write(&sem);
	}
	j->rc = rc;
	CHECK(!blocker(current) && !current->pi_blocked_on);
	if (!rc) {
		CHECK(smp_load_acquire(&may_enter));
		WRITE_ONCE(j->entered, true);
		if (j->op == MUTEX_REQ) {
			CHECK(mutex_get_owner(&mx) == (unsigned long)current);
			mutex_unlock(&mx);
		} else if (j->op == READ_REQ) {
			up_read(&sem);
		} else {
			CHECK(writer_is_current());
			up_write(&sem);
		}
	}
}

/* No completions, scheduling or other lock acquisitions inside typed holds. */
static void typed_hold(struct job *j)
{
	unsigned long end = jiffies + LIMIT;
	bool write = j->op == TYPED_WRITE;

	if (write)
		proj63_thread_reader_write_lock(&typed);
	else
		proj63_thread_reader_read_lock(&typed);
	smp_store_release(&j->held, true);
	while (!smp_load_acquire(&j->release)) {
		CHECK(time_before(jiffies, end));
		cpu_relax();
	}
	if (write)
		proj63_thread_reader_write_unlock(&typed);
	else
		proj63_thread_reader_read_unlock(&typed);
}

/* Younger owns right. Force real contention before any debug injection. */
static void younger(struct job *j)
{
	struct ww_acquire_ctx ctx;
	unsigned long end = jiffies + LIMIT;

	ww_acquire_init(&ctx, j->op == WOUND ? &ww : &wd);
	CHECK(!ww_mutex_lock(&right, &ctx));
	CHECK(left.ctx && left.ctx->stamp < ctx.stamp);
	CHECK(!ww_mutex_trylock(&left, &ctx));
	complete(&j->ready);
	if (j->op == WOUND)
		while (!READ_ONCE(ctx.wounded))
			pause_until(end);
	j->rc = ww_mutex_lock_interruptible(&left, &ctx);
	CHECK(j->rc == -EDEADLK && ctx.acquired == 1 && right.ctx == &ctx);
	ww_mutex_unlock(&right);
	CHECK(!ctx.acquired);
	complete(&j->ready);
	take(&j->leave);
	complete(&j->ready);
	if (j->op == WOUND)
		ww_mutex_lock_slow(&left, &ctx);
	else
		CHECK(!ww_mutex_lock_slow_interruptible(&left, &ctx));
	CHECK(ctx.acquired == 1 && left.ctx == &ctx);
	CHECK(ww_mutex_trylock(&right, &ctx));
	CHECK(ctx.acquired == 2 && right.ctx == &ctx);
	ww_acquire_done(&ctx);
	ww_mutex_unlock(&right);
	ww_mutex_unlock(&left);
	CHECK(!ctx.acquired);
	ww_acquire_fini(&ctx);
}

static int worker(void *arg)
{
	struct job *j = arg;

	if (j == &high) {
		allow_signal(SIGKILL);
		allow_signal(SIGUSR1);
	}
	complete(&j->done);
	for (;;) {
		unsigned int depth;

		wait_for_completion(&j->go);
		depth = preempt_count();
		CHECK(ka_config_idle(current));
		if (j->op == RETIRE) {
			/* kthread_stop() may already have set TIF_NOTIFY_SIGNAL. */
			CHECK(!task_sigpending(current));
			return 0;
		}
		CHECK(!signal_pending(current));
		switch (j->op) {
		case TRANSFER:
			up_read_non_owner(&sem);
			break;
		case HOLD:
			down_read(&sem);
			complete(&j->ready);
			take(&j->leave);
			up_read(&sem);
			break;
		case TYPED_WRITE:
		case TYPED_READ:
			typed_hold(j);
			break;
		case TYPED_WAIT:
			proj63_thread_reader_write_lock(&typed);
			CHECK(smp_load_acquire(&may_enter));
			WRITE_ONCE(j->entered, true);
			proj63_thread_reader_write_unlock(&typed);
			break;
		case WOUND:
		case DIE:
			younger(j);
			break;
		default:
			request(j);
			flush_signals(current);
		}
		CHECK(ka_config_idle(current) && !task_has_pi_waiters(current));
		CHECK(depth == preempt_count());
		complete(&j->done);
	}
}

static void spawn(struct job *j, int cpu)
{
	struct sched_param p = { .sched_priority = 80 };
	struct task_struct *t;

	init_completion(&j->go);
	init_completion(&j->ready);
	init_completion(&j->leave);
	init_completion(&j->done);
	t = kthread_create(worker, j, "ka_cfg/%d", cpu);
	CHECK(!IS_ERR(t));
	j->task = get_task_struct(t);
	kthread_bind(t, cpu);
	if (j == &high)
		CHECK(!sched_setscheduler_nocheck(t, SCHED_FIFO, &p));
	wake_up_process(t);
	take(&j->done);
}

static void run(struct job *j, enum operation op)
{
	j->op = op;
	j->rc = 0;
	j->entered = j->held = j->release = false;
	complete(&j->go);
}

static void retire(struct job *j)
{
	run(j, RETIRE);
	CHECK(!kthread_stop_put(j->task));
}

static bool asleep(struct task_struct *t, unsigned int state)
{
	return !smp_load_acquire(&t->on_cpu) && (READ_ONCE(t->__state) & state);
}

static void test_wait(enum operation op, enum route route, bool nested)
{
	bool mutex = op == MUTEX_REQ;
	bool donate = mutex ? IS_ENABLED(CONFIG_PROJ63_MUTEX_PI) :
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI);
	unsigned long obj = mutex ? (unsigned long)&mx : (unsigned long)&sem;
	unsigned long tag = mutex ? BLOCKER_TYPE_MUTEX :
		op == READ_REQ ? BLOCKER_TYPE_RWSEM_READER : BLOCKER_TYPE_RWSEM_WRITER;
	bool tagged = IS_ENABLED(CONFIG_DETECT_HUNG_TASK_BLOCKER) &&
		(mutex || route == BLOCKING);
	unsigned int state = route == INTERRUPTIBLE ? TASK_INTERRUPTIBLE : TASK_UNINTERRUPTIBLE;
	unsigned int entered = 0, matched = 0;
	unsigned long observed = 0;
	int prio = 0;

	high.route = route;
	high.nested = nested;
	for (round_id = 0; round_id < 100; round_id++) {
		unsigned long end = jiffies + LIMIT;

		if (mutex)
			mutex_lock(&mx);
		else
			down_write(&sem);
		may_enter = false;
		run(&high, op);
		while (!queued(op) || !asleep(high.task, state))
			pause_until(end);
		CHECK(!READ_ONCE(high.entered));
		prio = READ_ONCE(current->prio);
		CHECK(prio == (donate ? high.task->normal_prio : current->normal_prio));
		observed = blocker(high.task);
		CHECK(observed == (tagged ? (obj | tag) : 0));
		matched++;
		if (route != BLOCKING) {
			CHECK(!send_sig(route == INTERRUPTIBLE ? SIGUSR1 : SIGKILL, high.task, 1));
			take(&high.done);
			CHECK(high.rc == -EINTR && !high.entered);
			CHECK(ka_config_idle(current) && ka_config_idle(high.task));
			CHECK(!task_has_pi_waiters(current));
			if (mutex)
				CHECK(mutex_get_owner(&mx) == (unsigned long)current);
			else
				CHECK(writer_is_current() && !rwsem_is_contended(&sem));
		}
		smp_store_release(&may_enter, true);
		if (mutex)
			mutex_unlock(&mx);
		else
			up_write(&sem);
		if (route == BLOCKING) {
			take(&high.done);
			CHECK(!high.rc && high.entered);
			entered++;
		}
		cleared();
		/* A fresh acquisition after every blocked or interrupted request. */
		if (mutex) {
			CHECK(mutex_trylock(&mx));
			mutex_unlock(&mx);
		} else {
			CHECK(down_write_trylock(&sem));
			up_write(&sem);
		}
		cleared();
	}
	pr_info("KA_CONFIG WAIT op=%d route=%d nested=%d obj=%lx observed=%lx owner=%d waiter=%d base=%d prio=%d matched=%u entered=%u rc=%d final=%d\n",
		op, route, nested, obj, observed, current->pid, high.task->pid,
		current->normal_prio, prio, matched, entered, high.rc, current->prio);
}

/* The sole older transaction holds left. The peer must release right on
 * -EDEADLK and reacquire left first, in the same context. A separate native
 * slowpath debug injection can also force the older transaction to retry.
 */
static void test_ww(enum operation op)
{
	struct ww_class *class = op == WOUND ? &ww : &wd;
	unsigned int retries = 0, backed_off = 0;

	ww_mutex_init(&left, class);
	ww_mutex_init(&right, class);
	for (round_id = 0; round_id < 1000; round_id++) {
		struct ww_acquire_ctx ctx;
		unsigned long end = jiffies + LIMIT;

		ww_acquire_init(&ctx, class);
		CHECK(!ww_mutex_lock(&left, &ctx));
		run(&a, op);
		take(&a.ready);
		if (op == WOUND) {
			int rc = ww_mutex_lock(&right, &ctx);

			if (rc == -EDEADLK) {
				CHECK(IS_ENABLED(CONFIG_DEBUG_WW_MUTEX_SLOWPATH));
				CHECK(!IS_ENABLED(CONFIG_PROJ63_MUTEX_PI));
				retries++;
				ww_mutex_unlock(&left);
				CHECK(!ctx.acquired);
				ww_mutex_lock_slow(&right, &ctx);
				CHECK(ww_mutex_trylock(&left, &ctx));
			} else {
				CHECK(!rc);
			}
			CHECK(ctx.acquired == 2 && right.ctx == &ctx);
		}
		take(&a.ready);
		CHECK(a.rc == -EDEADLK && left.ctx == &ctx);
		backed_off++;
		ww_acquire_done(&ctx);
		complete(&a.leave);
		take(&a.ready);
		/* No hidden success while left is still owned by the older task. */
		while (!asleep(a.task, op == WOUND ? TASK_UNINTERRUPTIBLE :
			      TASK_INTERRUPTIBLE))
			pause_until(end);
		CHECK(!completion_done(&a.done) && left.ctx == &ctx);
		if (op == WOUND)
			ww_mutex_unlock(&right);
		ww_mutex_unlock(&left);
		CHECK(!ctx.acquired);
		ww_acquire_fini(&ctx);
		take(&a.done);
		CHECK(!left.ctx && !right.ctx && !ww_mutex_is_locked(&left));
		CHECK(!ww_mutex_is_locked(&right) && ka_config_idle(current));
	}
	ww_mutex_destroy(&left);
	ww_mutex_destroy(&right);
	pr_info("KA_CONFIG WW kind=%s conflict=%u rc=%d retry=%u recovered=%u\n",
		op == WOUND ? "wound" : "die", backed_off, a.rc, retries, round_id);
}

static void test_typed(bool write)
{
	unsigned int count = 0;
	int prio = 0;

	for (round_id = 0; round_id < 100; round_id++) {
		unsigned long end = jiffies + LIMIT;

		may_enter = false;
		run(&a, write ? TYPED_WRITE : TYPED_READ);
		while (!smp_load_acquire(&a.held))
			pause_until(end);
		run(&high, TYPED_WAIT);
#ifdef CONFIG_PROJ63_RWLOCK_PI
		if (write) {
			while (!edge(&typed.backend.rwbase.rtmutex, a.task))
				pause_until(end);
		} else {
#ifdef CONFIG_PROJ63_RWLOCK_READER_PI
			while (!edge(&typed.bank.slots[0].guard, a.task))
				pause_until(end);
			CHECK(typed.bank.slots[0].task == a.task);
#else
			while (!asleep(high.task, TASK_UNINTERRUPTIBLE) ||
			       rt_mutex_owner(&typed.backend.rwbase.rtmutex) != high.task ||
			       atomic_read(&typed.backend.rwbase.readers) != 1)
				pause_until(end);
			CHECK(!READ_ONCE(high.task->pi_blocked_on));
#endif
		}
		CHECK(blocker(high.task) == (IS_ENABLED(CONFIG_DETECT_HUNG_TASK_BLOCKER) ?
			((unsigned long)&typed.backend | BLOCKER_TYPE_RWSEM_WRITER) : 0));
#else
		while (!(atomic_read(&typed.backend.raw_lock.cnts) & _QW_WAITING))
			pause_until(end);
		CHECK(ka_config_idle(high.task));
#endif
		prio = READ_ONCE(a.task->prio);
		CHECK(prio == ((write ? IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI) :
				IS_ENABLED(CONFIG_PROJ63_RWLOCK_READER_PI)) ?
				high.task->normal_prio : a.task->normal_prio));
		CHECK(!READ_ONCE(high.entered));
		smp_store_release(&may_enter, true);
		smp_store_release(&a.release, true);
		take(&a.done);
		take(&high.done);
		CHECK(high.entered && ka_config_idle(a.task) && ka_config_idle(high.task));
		count++;
	}
	pr_info("KA_CONFIG TYPED write=%d obj=%px owner=%d waiter=%d base=%d prio=%d final=%d blocked=%u\n",
		write, &typed, a.task->pid, high.task->pid, a.task->normal_prio,
		prio, a.task->prio, count);
}

#ifdef CONFIG_PROJ63_RWSEM_READER_PI
static void check_slot(struct proj63_rwsem_reader *s, struct task_struct *owner)
{
	CHECK(s->task == owner && s->depth == !!owner);
	CHECK(rt_mutex_owner(&s->guard) == owner);
}

static void pairs(void)
{
	for (round_id = 0; round_id < 1000; round_id++) {
		down_read(&sem);
		check_slot(&bank.slots[0], current);
		down_read_nested(&inner, 1);
		check_slot(&bank.slots[0], current);
		check_slot(&second.slots[0], current);
		up_read(&inner);
		check_slot(&second.slots[0], NULL);
		check_slot(&bank.slots[0], current);
		up_read(&sem);
		cleared();

		CHECK(!down_read_killable(&sem));
		check_slot(&bank.slots[0], current);
		up_read(&sem);
		cleared();
		CHECK(!down_read_interruptible(&sem));
		check_slot(&bank.slots[0], current);
		up_read(&sem);
		cleared();
		down_write(&sem);
		downgrade_write(&sem);
		check_slot(&bank.slots[0], current);
		up_read(&sem);
		cleared();

		CHECK(down_read_trylock(&sem));
		check_slot(&bank.slots[0], NULL);
		check_slot(&bank.slots[1], NULL);
		CHECK(atomic_read(&sem.rwbase.readers) == READER_BIAS + 1);
		up_read(&sem);
		cleared();

		down_read_non_owner(&sem);
		check_slot(&bank.slots[0], NULL);
		check_slot(&bank.slots[1], NULL);
		CHECK(atomic_read(&sem.rwbase.readers) == READER_BIAS + 1);
		run(&b, TRANSFER);
		take(&b.done);
		cleared();
	}
	pr_info("KA_CONFIG PAIRS rounds=%u read nested kill intr downgrade try transfer depth=1,0\n",
		round_id);
}

static bool last_reader(void)
{
	struct rt_mutex_base *gate = &sem.rwbase.rtmutex;
	unsigned long flags;
	bool match;

	raw_spin_lock_irqsave(&gate->wait_lock, flags);
	match = rt_mutex_owner(gate) == high.task && bank.progress.sleeping_for_count &&
		atomic_read(&sem.rwbase.readers) == 1 && !READ_ONCE(high.task->pi_blocked_on) &&
		asleep(high.task, TASK_UNINTERRUPTIBLE);
	raw_spin_unlock_irqrestore(&gate->wait_lock, flags);
	return match;
}

static void overflow(void)
{
	unsigned int checked = 0;

	CHECK(PROJ63_RWSEM_READER_SLOTS == 2);
	high.route = BLOCKING;
	high.nested = false;
	for (round_id = 0; round_id < 1000; round_id++) {
		unsigned long end = jiffies + LIMIT;

		may_enter = false;
		run(&a, HOLD);
		take(&a.ready);
		run(&b, HOLD);
		take(&b.ready);
		down_read(&sem);
		check_slot(&bank.slots[0], a.task);
		check_slot(&bank.slots[1], b.task);
		CHECK(atomic_read(&sem.rwbase.readers) == READER_BIAS + 3);
		run(&high, WRITE_REQ);
		while (!edge(&bank.slots[0].guard, a.task))
			pause_until(end);
		CHECK(atomic_read(&sem.rwbase.readers) == 3 && ka_config_idle(b.task));
		CHECK(!READ_ONCE(high.entered) && ka_config_idle(current));
		complete(&a.leave);
		take(&a.done);
		while (!edge(&bank.slots[1].guard, b.task))
			pause_until(end);
		CHECK(atomic_read(&sem.rwbase.readers) == 2 && ka_config_idle(a.task));
		CHECK(!READ_ONCE(high.entered) && ka_config_idle(current));
		complete(&b.leave);
		take(&b.done);
		while (!last_reader())
			pause_until(end);
		CHECK(!READ_ONCE(high.entered) && ka_config_idle(current));
		CHECK(!task_has_pi_waiters(current));
		check_slot(&bank.slots[0], NULL);
		check_slot(&bank.slots[1], NULL);
#if defined(CONFIG_DETECT_HUNG_TASK_BLOCKER) || defined(CONFIG_DEBUG_RWSEMS)
		CHECK(!sem.write_owner);
#endif
		checked++;
		smp_store_release(&may_enter, true);
		up_read(&sem);
		take(&high.done);
		CHECK(high.entered && !high.rc);
		cleared();
	}
	pr_info("KA_CONFIG SLOTS rounds=%u first=%d second=%d anon=%d writer=%d base=%d final=%d counts=3,2,1,0 late=%u\n",
		round_id, a.task->pid, b.task->pid, current->pid, high.task->pid,
		current->normal_prio, current->prio, checked);
}
#endif

/*
 * Reject an illegal request at the fixture boundary, before it can corrupt
 * the real lock. These diagnostics do not claim that public void unlock APIs
 * themselves return errors. Use a separate boot for this suite.
 */
enum pairing { SAME_TASK, ANON_TRY, NON_OWNER };

struct ticket {
	struct rw_semaphore *object;
	struct task_struct *task;
	enum pairing kind;
	bool valid;
};

static int release_check(const struct ticket *t, struct rw_semaphore *obj,
			 struct task_struct *caller, bool transferred)
{
	if (!t->valid)
		return -ENOENT;
	if (obj != t->object)
		return -EXDEV;
	if (transferred != (t->kind == NON_OWNER))
		return -EINVAL;
	if (!transferred && caller != t->task)
		return -EPERM;
	return 0;
}

static int acquire_check(const struct ticket *t, struct rw_semaphore *obj,
			 enum pairing next)
{
	if (!t->valid || t->object != obj)
		return 0;
	return next == t->kind ? -EDEADLK : -EINVAL;
}

static void negative(void)
{
	struct ticket t = { &sem, current, SAME_TASK, true };

	down_read(&sem);
	CHECK(!release_check(&t, &sem, current, false));
	CHECK(!acquire_check(&t, &inner, SAME_TASK));
	CHECK(acquire_check(&t, &sem, ANON_TRY) == -EINVAL);
	CHECK(acquire_check(&t, &sem, SAME_TASK) == -EDEADLK);
	CHECK(release_check(&t, &inner, current, false) == -EXDEV);
	CHECK(release_check(&t, &sem, a.task, false) == -EPERM);
	CHECK(release_check(&t, &sem, current, true) == -EINVAL);
	up_read(&sem);
	t.valid = false;
	CHECK(release_check(&t, &sem, current, false) == -ENOENT);
	cleared();
	CHECK(down_read_trylock(&sem));
	t.valid = true;
	t.kind = ANON_TRY;
	CHECK(acquire_check(&t, &sem, SAME_TASK) == -EINVAL);
	CHECK(!release_check(&t, &sem, current, false));
	up_read(&sem);
	down_read_non_owner(&sem);
	t.kind = NON_OWNER;
	CHECK(release_check(&t, &sem, current, false) == -EINVAL);
	CHECK(!release_check(&t, &sem, b.task, true));
	run(&b, TRANSFER);
	take(&b.done);
	cleared();
	pr_info("KA_CONFIG REJECT scope=fixture mix=-22 recurse=-35 object=-18 owner=-1 transfer=-22 twice=-2 inverse=-22 plain=-22\n");
}

static int __init run_config(void)
{
	cpumask_t saved;
	int op, nested;

	if (!mode[0])
		return 0;
	CHECK(!strcmp(mode, "1") || !strcmp(mode, "negative"));
	CHECK(num_online_cpus() == 4 && !IS_ENABLED(CONFIG_PREEMPT_RT));
	cpumask_copy(&saved, current->cpus_ptr);
	CHECK(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	mutex_init(&mx);
	init_rwsem_reader_pi(&sem, &bank);
	init_rwsem_reader_pi(&inner, &second);
	proj63_thread_rwlock_reader_init(&typed);
	spawn(&a, 1);
	spawn(&b, 2);
	spawn(&high, 3);
	CHECK(high.task->normal_prio == 19 && current->normal_prio > 19);
	pr_info("KA_CONFIG START mode=%s cpus=%u pi=%d%d%d%d%d d=%d h=%d prove=%d rwdebug=%d wwdebug=%d spin=%d\n",
		mode, num_online_cpus(), IS_ENABLED(CONFIG_PROJ63_MUTEX_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI),
		IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI), IS_ENABLED(CONFIG_PROJ63_RWLOCK_READER_PI),
		IS_ENABLED(CONFIG_DEBUG_LOCK_ALLOC), IS_ENABLED(CONFIG_DETECT_HUNG_TASK_BLOCKER),
		IS_ENABLED(CONFIG_PROVE_LOCKING), IS_ENABLED(CONFIG_DEBUG_RWSEMS),
		IS_ENABLED(CONFIG_DEBUG_WW_MUTEX_SLOWPATH), IS_ENABLED(CONFIG_MUTEX_SPIN_ON_OWNER));
	pr_info("KA_CONFIG ABI mutex=%zu ww=%zu ctx=%zu rwsem=%zu typed=%zu mx=%px sem=%px owner=%d first=%d second=%d waiter=%d\n",
		sizeof(mx), sizeof(left), sizeof(struct ww_acquire_ctx), sizeof(sem),
		sizeof(typed), &mx, &sem, current->pid, a.task->pid, b.task->pid, high.task->pid);
	cleared();
	if (!strcmp(mode, "negative")) {
		negative();
	} else {
		for (op = MUTEX_REQ; op <= WRITE_REQ; op++) {
			for (nested = 0; nested <= 1; nested++) {
				test_wait(op, BLOCKING, nested);
				test_wait(op, KILLABLE, nested);
				if (op == MUTEX_REQ || (op == READ_REQ && !nested))
					test_wait(op, INTERRUPTIBLE, nested);
			}
		}
		test_typed(false);
		test_typed(true);
		test_ww(WOUND);
		test_ww(DIE);
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
		pairs();
		overflow();
#endif
	}
	retire(&high);
	retire(&b);
	retire(&a);
	cleared();
	mutex_destroy(&mx);
	CHECK(!set_cpus_allowed_ptr(current, &saved));
	CHECK(debug_locks);
	pr_info("KA_CONFIG END mode=%s\n", mode);
	return 0;
}
late_initcall(run_config);
