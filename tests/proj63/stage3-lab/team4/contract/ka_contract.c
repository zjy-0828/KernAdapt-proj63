// SPDX-License-Identifier: GPL-2.0-only
/*
 * AI-assisted isolated x86 KVM test for the stage-three candidate.
 * The checks below are a fixture policy, not public lock API return values.
 * Never call a mismatched release or recurse on a held semaphore.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/lockdep.h>
#include <linux/module.h>
#include <linux/rwsem.h>
#include <linux/sched/task.h>

#if !defined(CONFIG_PROJ63_RWSEM_READER_PI) || !defined(CONFIG_LOCKDEP) || \
    !defined(CONFIG_PROVE_LOCKING) || !defined(CONFIG_DEBUG_RWSEMS) || \
    !defined(CONFIG_DETECT_HUNG_TASK_BLOCKER) || defined(CONFIG_PREEMPT_RT)
#error Requires the smoke02 full-debug non-RT kernel
#endif

struct subject {
	struct rw_semaphore sem;
	struct proj63_rwsem_reader_bank bank;
};

enum ct_action { CT_FOREIGN_UP, CT_XFER_UP, CT_WAIT_READ, CT_WAIT_WRITE, CT_FINISH };
enum ct_request { CT_GET, CT_TRY_GET, CT_PUT, CT_NONOWNER_PUT };
enum ct_observed { CT_BAD, CT_EMPTY, CT_LOCAL_READ, CT_OTHER_READ, CT_LOCAL_TRY, CT_UNMAPPED, CT_DRAIN };

static int mode;
module_param(mode, int, 0);
static struct subject first, second;
static struct task_struct *controller, *peer;
static struct subject *target;
static enum ct_action command;
static DECLARE_COMPLETION(go);
static DECLARE_COMPLETION(done);
static int peer_rc;
static unsigned int iteration;
static atomic_t failed = ATOMIC_INIT(0);

static void report_error(int line, const char *expr)
{
	if (atomic_cmpxchg(&failed, 0, 1) == 0)
		pr_err("KA_CT FAIL mode=%d round=%u line=%d pid=%d expr=%s\n",
		       mode, READ_ONCE(iteration), line, current->pid, expr);
}

#define EXPECT(expr) do { if (unlikely(!(expr))) report_error(__LINE__, #expr); } while (0)

static bool no_waiters(struct rt_mutex_base *m)
{
	return RB_EMPTY_ROOT(&m->waiters.rb_root) && !m->waiters.rb_leftmost;
}

static bool vacant(struct rt_mutex_base *m)
{
	return !rt_mutex_base_is_locked(m) && no_waiters(m);
}

static bool unused_slot(struct proj63_rwsem_reader *s)
{
	return !s->task && !s->depth && vacant(&s->guard);
}

/* Only at synchronized points with no waiter modifying either queue. */
static bool quiet(struct subject *o)
{
	struct proj63_rwsem_progress *p = &o->bank.progress;

	return o->sem.read_progress == p && o->sem.reader_pi == o->bank.slots &&
		p->writer_admission_ready && !p->sleeping_for_count && !p->assist &&
		list_empty(&p->reader_waiters) && list_empty(&p->reader_grants) &&
		p->reader_waiters.prev == &p->reader_waiters &&
		p->reader_grants.prev == &p->reader_grants &&
		vacant(&p->writer_admission) && vacant(&p->writer_spare) &&
		!atomic64_read(&p->writer_expires) && !atomic64_read(&p->spare_expires);
}

static bool held(struct subject *o, int read)
{
	return READ_ONCE(debug_locks) &&
		lockdep_is_held_type(&o->sem, read) == LOCK_STATE_HELD &&
		lockdep_is_held_type(&o->sem, !read) == LOCK_STATE_NOT_HELD;
}

static bool unheld(struct subject *o)
{
	return READ_ONCE(debug_locks) &&
		lockdep_is_held(&o->sem) == LOCK_STATE_NOT_HELD;
}

static bool released(struct subject *o)
{
	return unheld(o) && !rwsem_is_locked(&o->sem) && !rwsem_is_contended(&o->sem) &&
		atomic_read(&o->sem.rwbase.readers) == READER_BIAS &&
		!o->sem.write_owner && vacant(&o->sem.rwbase.rtmutex) &&
		quiet(o) && unused_slot(&o->bank.slots[0]) && unused_slot(&o->bank.slots[1]);
}

static bool clean_task(void)
{
	return !READ_ONCE(current->pi_blocked_on) && !READ_ONCE(current->blocker) &&
		READ_ONCE(current->prio) == current->normal_prio && READ_ONCE(debug_locks);
}

/*
 * The writer has closed admission while the controller holds the only
 * registered read. Take gate and guard wait locks separately. A sampled
 * waiter never escapes the relevant lock. Do not access private rtmutex
 * waiter structures or rely on non-exported kernel helpers.
 */
static bool closed(struct subject *o)
{
	struct proj63_rwsem_progress *p = &o->bank.progress;
	struct proj63_rwsem_reader *s = &o->bank.slots[0];
	struct rt_mutex_base *g = &o->sem.rwbase.rtmutex;
	unsigned long flags;
	bool ok;

	raw_spin_lock_irqsave(&g->wait_lock, flags);
	ok = rt_mutex_owner(g) == peer && !READ_ONCE(o->sem.write_owner) &&
		atomic_read(&o->sem.rwbase.readers) == 1 && no_waiters(g) &&
		list_empty(&p->reader_grants) && list_empty(&p->reader_waiters) &&
		!p->sleeping_for_count;
	raw_spin_unlock_irqrestore(&g->wait_lock, flags);
	if (!ok)
		return false;
	raw_spin_lock_irqsave(&s->guard.wait_lock, flags);
	ok = rt_mutex_owner(&s->guard) == current && s->task == current &&
		s->depth == 1 && s->guard.waiters.rb_leftmost &&
		!RB_EMPTY_ROOT(&s->guard.waiters.rb_root) &&
		READ_ONCE(peer->pi_blocked_on) &&
		READ_ONCE(peer->blocker) == ((unsigned long)&o->sem | BLOCKER_TYPE_RWSEM_WRITER);
	raw_spin_unlock_irqrestore(&s->guard.wait_lock, flags);
	return ok && held(o, 1) && unused_slot(&o->bank.slots[1]);
}

/* A single controlled reader only. No anonymous ownership inference in general. */
static enum ct_observed observe(struct subject *o)
{
	struct proj63_rwsem_reader *s = &o->bank.slots[0];
	unsigned int count = atomic_read(&o->sem.rwbase.readers);

	if (count == 1)
		return closed(o) ? CT_DRAIN : CT_BAD;
	if (count == READER_BIAS)
		return released(o) ? CT_EMPTY : CT_BAD;
	if (count != READER_BIAS + 1 || o->sem.write_owner ||
	    !vacant(&o->sem.rwbase.rtmutex) || !quiet(o) ||
	    !unused_slot(&o->bank.slots[1]))
		return CT_BAD;
	if (unused_slot(s)) {
		if (held(o, 1))
			return CT_LOCAL_TRY;
		return unheld(o) ? CT_UNMAPPED : CT_BAD;
	}
	if (!s->task || s->depth != 1 || rt_mutex_owner(&s->guard) != s->task ||
	    !no_waiters(&s->guard))
		return CT_BAD;
	if (s->task == current && held(o, 1))
		return CT_LOCAL_READ;
	if (current == peer && s->task == controller && unheld(o))
		return CT_OTHER_READ;
	return CT_BAD;
}

/* The protocol only authorizes the explicit peer handoff. */
static int boundary(struct subject *from, struct subject *to, enum ct_request op)
{
	enum ct_observed state = observe(from);

	if (state == CT_BAD)
		return -EIO;
	if (from != to)
		return state == CT_LOCAL_READ && released(to) ? -EXDEV : -EIO;
	if (state == CT_EMPTY)
		return op == CT_GET || op == CT_TRY_GET ? 0 : -ENOENT;
	if (state == CT_OTHER_READ)
		return -EPERM;
	if (op == CT_GET || op == CT_TRY_GET) {
		if (state == CT_UNMAPPED)
			return -EINVAL;
		return (op == CT_GET) == (state != CT_LOCAL_TRY) ? -EDEADLK : -EINVAL;
	}
	if (op == CT_NONOWNER_PUT)
		return state == CT_UNMAPPED && current == peer && command == CT_XFER_UP ? 0 : -EINVAL;
	return state == CT_UNMAPPED ? -EINVAL : 0;
}

static int worker(void *unused)
{
	unsigned int baseline = lockdep_depth(current);

	complete(&done);
	for (;;) {
		struct subject *o;

		wait_for_completion(&go);
		o = target;
		peer_rc = 0;
		switch (command) {
		case CT_FINISH:
			return 0;
		case CT_FOREIGN_UP:
			EXPECT(observe(o) == CT_OTHER_READ);
			peer_rc = boundary(o, o, CT_PUT);
			EXPECT(peer_rc == -EPERM && observe(o) == CT_OTHER_READ);
			break;
		case CT_XFER_UP:
			EXPECT(observe(o) == CT_UNMAPPED);
			peer_rc = boundary(o, o, CT_NONOWNER_PUT);
			if (!peer_rc)
				up_read_non_owner(&o->sem);
			EXPECT(!peer_rc && released(o));
			break;
		case CT_WAIT_READ:
			down_read(&o->sem);
			EXPECT(observe(o) == CT_LOCAL_READ);
			up_read(&o->sem);
			break;
		case CT_WAIT_WRITE:
			down_write(&o->sem);
			EXPECT(held(o, 0) && o->sem.write_owner == current);
			EXPECT(atomic_read(&o->sem.rwbase.readers) == WRITER_BIAS);
			up_write(&o->sem);
			break;
		}
		EXPECT(lockdep_depth(current) == baseline && clean_task());
		complete(&done);
	}
}

static void start_peer(enum ct_action op, struct subject *o)
{
	target = o;
	command = op;
	complete(&go);
}

/* Waits do not time out into an unload with a live worker. guest.py owns
 * the outer deadline and can tear down this disposable guest safely.
 */
static int join_peer(void)
{
	wait_for_completion(&done);
	return peer_rc;
}

static void both_clean(unsigned int baseline)
{
	EXPECT(released(&first) && released(&second));
	EXPECT(lockdep_depth(current) == baseline && clean_task());
}

static void pairs(unsigned int baseline)
{
	struct subject *a = &first, *b = &second;
	int mix, recurse, other, foreign, transfer, twice, inverse, plain;
	int rc, try_map, nonowner_map;

	for (iteration = 1; iteration <= 1000 && !atomic_read(&failed); iteration++) {
		EXPECT(boundary(a, a, CT_GET) == 0);
		down_read(&a->sem);
		EXPECT(observe(a) == CT_LOCAL_READ && released(b));
		mix = boundary(a, a, CT_TRY_GET);
		recurse = boundary(a, a, CT_GET);
		other = boundary(a, b, CT_PUT);
		transfer = boundary(a, a, CT_NONOWNER_PUT);
		EXPECT(mix == -EINVAL && recurse == -EDEADLK);
		EXPECT(other == -EXDEV && transfer == -EINVAL);
		start_peer(CT_FOREIGN_UP, a);
		foreign = join_peer();
		EXPECT(foreign == -EPERM && observe(a) == CT_LOCAL_READ && released(b));
		down_read_nested(&b->sem, 1);
		EXPECT(observe(a) == CT_LOCAL_READ && observe(b) == CT_LOCAL_READ);
		EXPECT(lockdep_depth(current) == baseline + 2);
		if (iteration == 1)
			pr_info("KA_CT NEST pid=%d map=%d,%d count=%u,%u depth=%lu,%lu owners=%d,%d\n",
				current->pid, lockdep_is_held_type(&a->sem, 1),
				lockdep_is_held_type(&b->sem, 1),
				atomic_read(&a->sem.rwbase.readers) - READER_BIAS,
				atomic_read(&b->sem.rwbase.readers) - READER_BIAS,
				a->bank.slots[0].depth, b->bank.slots[0].depth,
				a->bank.slots[0].task == current, b->bank.slots[0].task == current);
		up_read(&b->sem);
		EXPECT(released(b) && observe(a) == CT_LOCAL_READ);
		EXPECT(lockdep_depth(current) == baseline + 1 && boundary(a, a, CT_PUT) == 0);
		up_read(&a->sem);
		twice = boundary(a, a, CT_PUT);
		EXPECT(twice == -ENOENT);
		both_clean(baseline);

		/* A second read is legal only AFTER matching the prior release.
		 * include/linux/rwsem.h prohibits recursive use of one instance.
		 */
		EXPECT(boundary(a, a, CT_GET) == 0);
		down_read(&a->sem);
		EXPECT(observe(a) == CT_LOCAL_READ && lockdep_depth(current) == baseline + 1);
		up_read(&a->sem);
		both_clean(baseline);

		rc = down_read_trylock(&a->sem);
		EXPECT(rc == 1);
		if (!rc)
			return;
		EXPECT(observe(a) == CT_LOCAL_TRY && boundary(a, a, CT_PUT) == 0);
		try_map = lockdep_is_held_type(&a->sem, 1);
		inverse = boundary(a, a, CT_GET);
		EXPECT(inverse == -EINVAL && observe(a) == CT_LOCAL_TRY);
		up_read(&a->sem);
		both_clean(baseline);

		down_read_non_owner(&a->sem);
		nonowner_map = lockdep_is_held(&a->sem);
		EXPECT(observe(a) == CT_UNMAPPED && lockdep_depth(current) == baseline);
		plain = boundary(a, a, CT_PUT);
		EXPECT(plain == -EINVAL && observe(a) == CT_UNMAPPED);
		start_peer(CT_XFER_UP, a);
		rc = join_peer();
		if (rc) {
			/* The worker refused the handoff before issuing any up. */
			up_read_non_owner(&a->sem);
			EXPECT(!rc);
		}
		both_clean(baseline);
		if (iteration == 1) {
			pr_info("KA_CT REJECT scope=fixture mix=%d recurse=%d object=%d foreign=%d transfer=%d twice=%d inverse=%d plain=%d\n",
				mix, recurse, other, foreign, transfer, twice, inverse, plain);
			pr_info("KA_CT ANON try_map=%d nonowner_map=%d releaser=%d transfer_rc=%d\n",
				try_map, nonowner_map, peer->pid, rc);
		}
	}
	pr_info("KA_CT PAIRS rounds=%u\n", iteration - 1);
}

/* The FIFO node lives on the peer's stack. Inspect only under gate wait_lock. */
static bool queued_reader(struct subject *o)
{
	struct proj63_rwsem_progress *p = &o->bank.progress;
	struct rt_mutex_base *g = &o->sem.rwbase.rtmutex;
	struct proj63_queued_reader *r;
	unsigned long flags;
	bool ok = false;

	raw_spin_lock_irqsave(&g->wait_lock, flags);
	if (list_is_singular(&p->reader_waiters)) {
		r = list_first_entry(&p->reader_waiters, struct proj63_queued_reader, entry);
		ok = r->task == peer && !r->granted && list_empty(&p->reader_grants) &&
			!p->sleeping_for_count && rt_mutex_owner(g) == current &&
			READ_ONCE(o->sem.write_owner) == current &&
			atomic_read(&o->sem.rwbase.readers) == WRITER_BIAS &&
			!RB_EMPTY_ROOT(&g->waiters.rb_root) && g->waiters.rb_leftmost &&
			READ_ONCE(peer->pi_blocked_on) &&
			READ_ONCE(peer->blocker) == ((unsigned long)&o->sem | BLOCKER_TYPE_RWSEM_READER);
	}
	raw_spin_unlock_irqrestore(&g->wait_lock, flags);
	return ok && held(o, 0) && unused_slot(&o->bank.slots[0]) &&
		unused_slot(&o->bank.slots[1]);
}

static bool await_state(struct subject *o, bool (*matches)(struct subject *))
{
	unsigned long limit = jiffies + 3 * HZ;

	do {
		if (matches(o))
			return true;
		usleep_range(40, 120);
	} while (time_before(jiffies, limit));
	return false;
}

static void queues(struct subject *a, struct subject *b, int id, unsigned int baseline)
{
	bool fifo, drain;
	int refused;

	for (iteration = 1; iteration <= 100 && !atomic_read(&failed); iteration++) {
		down_write(&a->sem);
		EXPECT(held(a, 0) && a->sem.write_owner == current && released(b));
		start_peer(CT_WAIT_READ, a);
		fifo = await_state(a, queued_reader);
		EXPECT(fifo && released(b));
		up_write(&a->sem);
		EXPECT(!join_peer());
		both_clean(baseline);
		if (atomic_read(&failed))
			return;

		down_read(&a->sem);
		EXPECT(observe(a) == CT_LOCAL_READ && released(b));
		start_peer(CT_WAIT_WRITE, a);
		drain = await_state(a, closed);
		/* Never call a second down_read while the writer drains us. */
		refused = drain ? boundary(a, a, CT_GET) : -ETIMEDOUT;
		EXPECT(drain && refused == -EDEADLK && observe(a) == CT_DRAIN && released(b));
		up_read(&a->sem);
		EXPECT(!join_peer());
		both_clean(baseline);
		if (iteration == 1)
			pr_info("KA_CT QUEUE id=%d obj=%px peer=%d fifo=%d guard=%d repeat=%d opposite_empty=%d\n",
				id, &a->sem, peer->pid, fifo, drain, refused, released(b));
	}
	pr_info("KA_CT DRAINED id=%d rounds=%u empty=%d,%d\n",
		id, iteration - 1, released(&first), released(&second));
}

static int __init contract_init(void)
{
	unsigned int baseline = lockdep_depth(current);
	int rc;

	if ((mode != 1 && mode != 2) || num_online_cpus() != 4 ||
	    PROJ63_RWSEM_READER_SLOTS != 2 || !debug_locks)
		return -EINVAL;
	controller = current;
	init_rwsem_reader_pi(&first.sem, &first.bank);
	init_rwsem_reader_pi(&second.sem, &second.bank);
	both_clean(baseline);
	if (atomic_read(&failed))
		return -EINVAL;
	peer = kthread_run(worker, NULL, "ka_contract");
	if (IS_ERR(peer))
		return PTR_ERR(peer);
	get_task_struct(peer);
	wait_for_completion(&done);
	pr_info("KA_CT START mode=%d current=%d peer=%d a=%px b=%px cpus=%u debug=%d\n",
		mode, current->pid, peer->pid, &first.sem, &second.sem,
		num_online_cpus(), READ_ONCE(debug_locks));
	if (mode == 1) {
		pairs(baseline);
	} else {
		queues(&first, &second, 0, baseline);
		if (!atomic_read(&failed))
			queues(&second, &first, 1, baseline);
	}
	start_peer(CT_FINISH, NULL);
	rc = kthread_stop_put(peer);
	EXPECT(!rc);
	both_clean(baseline);
	if (atomic_read(&failed))
		return -EINVAL;
	pr_info("KA_CT END mode=%d debug=%d empty=%d,%d\n", mode, READ_ONCE(debug_locks),
		released(&first), released(&second));
	return 0;
}

static void __exit contract_exit(void)
{
	pr_info("KA_CT UNLOAD debug=%d empty=%d,%d\n", READ_ONCE(debug_locks),
		released(&first), released(&second));
}

module_init(contract_init);
module_exit(contract_exit);
MODULE_DESCRIPTION("KernAdapt isolated live rwsem pairing and queue checks");
MODULE_LICENSE("GPL");
