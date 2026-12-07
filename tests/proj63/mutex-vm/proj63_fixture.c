// SPDX-License-Identifier: GPL-2.0-only
/* Disposable guest fixture. Scheduling parameters are set once before each
 * thread starts. All inheritance and deboosts come from the lock under test.
 */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/mutex.h>
#include <linux/rtmutex.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/smp.h>
#include <uapi/linux/sched/types.h>

#define TEST_CPU 1
#define GATE_TIMEOUT (5 * HZ)
#define CRITICAL_ITERS 250000U
#define INTERFERENCE_ITERS 12000000U

enum scenario { UNCONTENDED, INVERSION, MULTIPLE, CANCEL, FATAL, CHAIN_RELEASE, CHAIN_CANCEL, CHAIN_RETRY };
static const char *const cases[] = {
	"uncontended", "inversion", "multiple", "cancel", "fatal", "chain_release", "chain_cancel", "chain_retry"
};
static bool enabled, use_rt, chain, retry_chain;
static enum scenario active_case;
static struct mutex native_lock;
static struct rt_mutex control_lock;
static struct completion go_l, go_m;
static atomic_t in_lock, violations;

struct actor {
	struct task_struct *task;
	struct completion ready, done;
	const char *role;
};

struct event {
	const char *name, *role;
	u64 ns;
	int tid, cpu, base, effective, value, lock_id;
};
static struct actor low, medium, high, second;
static struct event events[64];
static atomic_t event_count;

static int __init parse_lock(char *s)
{
	if (!strcmp(s, "rtmutex"))
		use_rt = true;
	else if (strcmp(s, "native"))
		return 0;
	enabled = true;
	return 1;
}
__setup("proj63.lock=", parse_lock);

static int __init parse_chain(char *s)
{
	if (strcmp(s, "1"))
		return 0;
	chain = true;
	return 1;
}
__setup("proj63.chain=", parse_chain);

/* Structured records are buffered until after the workload. When task is a
 * remote subject, the controller samples it only at a synchronized gate.
 */
static void record_lock(const char *name, struct actor *a, int value, int lock_id)
{
	struct task_struct *p = a->task;
	int i = atomic_fetch_inc(&event_count);

	if (i >= ARRAY_SIZE(events))
		panic("P63 fixture event buffer full");
	events[i] = (struct event){
		.name = name, .role = a->role, .ns = ktime_get_ns(),
		.tid = task_pid_nr(p), .cpu = task_cpu(p),
		.base = READ_ONCE(p->normal_prio), .effective = READ_ONCE(p->prio),
		.value = value, .lock_id = lock_id,
	};
}

static void record(const char *name, struct actor *a, int value)
{
	record_lock(name, a, value, use_rt ? 2 : 1);
}

static void take_lock(void)
{
	if (use_rt)
		rt_mutex_lock(&control_lock);
	else
		mutex_lock(&native_lock);
}

static int try_lock(void)
{
	return use_rt ? rt_mutex_trylock(&control_lock) : mutex_trylock(&native_lock);
}

static void drop_lock(void)
{
	if (use_rt)
		rt_mutex_unlock(&control_lock);
	else
		mutex_unlock(&native_lock);
}

static void entered(void)
{
	if (atomic_inc_return(&in_lock) != 1)
		atomic_inc(&violations);
}

static void leaving(void)
{
	if (atomic_dec_return(&in_lock) != 0)
		atomic_inc(&violations);
}

/* Equal instruction workload, independent of wall-clock preemption. */
static noinline u32 work(u32 iters)
{
	u32 x = 1;

	while (iters--) {
		x = x * 1664525U + 1013904223U;
		asm volatile("" : "+r" (x));
	}
	return x;
}

static void await_gate(struct completion *gate, const char *name)
{
	if (!wait_for_completion_timeout(gate, GATE_TIMEOUT))
		panic("P63 timeout case=%s gate=%s", cases[active_case], name);
}

static int owner_fn(void *arg)
{
	struct actor *a = arg;

	record("attempt", a, 0);
	take_lock();
	entered();
	record("held", a, 0);
	complete(&a->ready);
	if (active_case != UNCONTENDED)
		await_gate(&go_l, "release owner");
	record("work_start", a, 0);
	record("before_unlock", a, (int)work(CRITICAL_ITERS));
	leaving();
	drop_lock();
	record("after_unlock", a, 0);
	if (active_case == UNCONTENDED) {
		if (!try_lock())
			atomic_inc(&violations);
		else {
			entered();
			record("try_acquired", a, 0);
			leaving();
			drop_lock();
		}
	}
	complete(&a->done);
	return 0;
}

static int medium_fn(void *arg)
{
	struct actor *a = arg;

	complete(&a->ready);
	await_gate(&go_m, "release interferer");
	record("work_start", a, 0);
	record("work_end", a, (int)work(INTERFERENCE_ITERS));
	complete(&a->done);
	return 0;
}

static int waiter_fn(void *arg)
{
	struct actor *a = arg;
	int rc = 0;

	/* The owner is parked holding the test lock. */
	if (try_lock()) {
		atomic_inc(&violations);
		drop_lock();
	}
	if (active_case == CANCEL)
		allow_signal(SIGUSR1);
	if (active_case == FATAL)
		allow_signal(SIGKILL);
	complete(&a->ready);
	record("attempt", a, 0);
	if (active_case == FATAL)
		rc = use_rt ? rt_mutex_lock_killable(&control_lock) :
			      mutex_lock_killable(&native_lock);
	else if (active_case == CANCEL)
		rc = use_rt ? rt_mutex_lock_interruptible(&control_lock) :
			      mutex_lock_interruptible(&native_lock);
	else
		take_lock();
	if (rc) {
		record("interrupted", a, rc);
	} else {
		record("acquired", a, 0);
		entered();
		leaving();
		drop_lock();
	}
	complete(&a->done);
	return rc;
}

static void spawn(struct actor *a, const char *role, int fifo, int (*fn)(void *))
{
	struct sched_param param = { .sched_priority = fifo };
	struct task_struct *p;

	a->role = role;
	init_completion(&a->ready);
	init_completion(&a->done);
	p = kthread_create(fn, a, "proj63-%s", role);
	if (IS_ERR(p))
		panic("P63 kthread_create %s %ld", role, PTR_ERR(p));
	a->task = get_task_struct(p);
	kthread_bind(p, TEST_CPU);
	if (sched_setscheduler_nocheck(p, SCHED_FIFO, &param))
		panic("P63 cannot set FIFO on %s", role);
	wake_up_process(p);
	await_gate(&a->ready, role);
}

static void join(struct actor *a, int expected)
{
	int result;

	await_gate(&a->done, a->role);
	/* task remains valid even if threadfn has already returned. */
	result = kthread_stop_put(a->task);
	a->task = NULL;
	if (result != expected) {
		pr_err("P63 bad_exit role=%s expected=%d actual=%d\n",
		       a->role, expected, result);
		atomic_inc(&violations);
	}
}

/* Ready is announced immediately before the acquisition. There is no other
 * sleeping operation between that announcement and the lock call. With L's
 * gate closed, a matching off-runqueue sleep is evidence of actual blocking.
 */
static void wait_blocked(struct actor *a, int state)
{
	unsigned long limit = jiffies + GATE_TIMEOUT;

	while (!wait_task_inactive(a->task, state)) {
		if (time_after_eq(jiffies, limit))
			panic("P63 no blocked waiter case=%s role=%s", cases[active_case], a->role);
		usleep_range(50, 100);
	}
}

static void blocked(struct actor *a, int state, const char *snapshot)
{
	wait_blocked(a, state);
	record("blocked", a, state);
	record(snapshot, &low, task_pid_nr(a->task));
}

static void cancel_and_join(struct actor *a, int sig, const char *snapshot)
{
	int tid = task_pid_nr(a->task);

	record("signal", a, sig);
	if (send_sig(sig, a->task, 1))
		panic("P63 could not signal waiter");
	join(a, -EINTR);
	/* Waiter has exited; retain only its numeric tid in this record. */
	record(snapshot, &low, tid);
}

/* Both workers become runnable on CPU1 within the same IPI. Neither can
 * consume its workload before the other has been released.
 */
static void open_gates(void *unused)
{
	record("gates_open", &low, 0);
	complete(&go_m);
	complete(&go_l);
}

static void emit_case(enum scenario c)
{
	int i;

	for (i = 0; i < atomic_read(&event_count); i++) {
		const struct event *e = &events[i];

		pr_info("P63 event case=%s lock_id=%d role=%s tid=%d cpu=%d name=%s ns=%llu base=%d eff=%d value=%d\n",
			cases[c], e->lock_id, e->role, e->tid, e->cpu, e->name,
			e->ns, e->base, e->effective, e->value);
	}
	pr_info("P63 end case=%s violations=%d in_lock=%d\n",
		cases[c], atomic_read(&violations), atomic_read(&in_lock));
}

static void run_case(enum scenario c)
{
	int state = TASK_UNINTERRUPTIBLE;

	active_case = c;
	atomic_set(&event_count, 0);
	atomic_set(&violations, 0);
	atomic_set(&in_lock, 0);
	init_completion(&go_l);
	init_completion(&go_m);
	pr_info("P63 begin case=%s lock_id=%d\n", cases[c], use_rt ? 2 : 1);
	spawn(&low, "L", 20, owner_fn);
	if (c == INVERSION)
		spawn(&medium, "M", 50, medium_fn);
	if (c == CANCEL)
		state = TASK_INTERRUPTIBLE;
	if (c == FATAL)
		state = TASK_KILLABLE;
	if (c == CANCEL) {
		spawn(&second, "W", 60, waiter_fn);
		blocked(&second, state, "after_W_blocked");
	}
	if (c != UNCONTENDED) {
		spawn(&high, "H", 80, waiter_fn);
		blocked(&high, state, "after_H_blocked");
		if (c == MULTIPLE) {
			/* A later, lower-priority donor must not replace H. */
			spawn(&second, "W", 60, waiter_fn);
			blocked(&second, state, "after_W_blocked");
		}
		if (c == CANCEL || c == FATAL)
			cancel_and_join(&high, c == FATAL ? SIGKILL : SIGUSR1, "after_H_exit");
		if (c == CANCEL)
			cancel_and_join(&second, SIGUSR1, "after_W_exit");
		if (c == INVERSION) {
			if (smp_call_function_single(TEST_CPU, open_gates, NULL, 1))
				panic("P63 gate IPI failed");
		} else {
			complete(&go_l);
		}
		if (c != CANCEL && c != FATAL)
			join(&high, 0);
		if (c == MULTIPLE)
			join(&second, 0);
		if (c == INVERSION)
			join(&medium, 0);
	}
	join(&low, 0);
	emit_case(c);
}

/* A and B are distinct, ordinary, sleepable struct mutex instances. */
enum chain_lock_id { LOCK_A = 3, LOCK_B = 4 };
static DEFINE_MUTEX(chain_a);
static DEFINE_MUTEX(chain_b);
static struct completion release_b, release_a, acquired_b, returned_b, finish_l2;
static atomic_t owner_a, owner_b;
static struct completion cleared, retry_gate, retry_ready;

static int chain_a_owner(void)
{
	struct task_struct *owner = (struct task_struct *)mutex_get_owner(&chain_a);

	return owner ? task_pid_nr(owner) : 0;
}

static void owner_update(atomic_t *owner, int old, int new)
{
	if (atomic_cmpxchg(owner, old, new) != old)
		atomic_inc(&violations);
}

static int chain_l2(void *arg)
{
	struct actor *a = arg;

	mutex_lock(&chain_b);
	owner_update(&owner_b, 0, current->pid);
	record_lock("held_B", a, 0, LOCK_B);
	complete(&a->ready);
	await_gate(&release_b, "release B");
	record_lock("before_B_unlock", a, 0, LOCK_B);
	owner_update(&owner_b, current->pid, 0);
	mutex_unlock(&chain_b);
	record_lock("after_B_unlock", a, 0, LOCK_B);
	complete(&returned_b);
	/* Keep a live task for the control CPU's post-handoff snapshot. */
	await_gate(&finish_l2, "sample L2 after release");
	complete(&a->done);
	return 0;
}

static int chain_l1(void *arg)
{
	struct actor *a = arg;

	mutex_lock(&chain_a);
	owner_update(&owner_a, 0, current->pid);
	record_lock("held_A", a, 0, LOCK_A);
	record_lock("attempt_B", a, atomic_read(&owner_b), LOCK_B);
	complete(&a->ready);
	mutex_lock(&chain_b);
	owner_update(&owner_b, 0, current->pid);
	record_lock("acquired_B", a, 0, LOCK_B);
	complete(&acquired_b);
	await_gate(&release_a, "retain A and B until snapshots");
	owner_update(&owner_b, current->pid, 0);
	mutex_unlock(&chain_b);
	record_lock("after_B_unlock", a, 0, LOCK_B);
	record_lock("before_A_unlock", a, 0, LOCK_A);
	owner_update(&owner_a, current->pid, 0);
	mutex_unlock(&chain_a);
	record_lock("after_A_unlock", a, 0, LOCK_A);
	complete(&a->done);
	return 0;
}

static int chain_h(void *arg)
{
	struct actor *a = arg;
	int rc = 0;

	if (active_case == CHAIN_CANCEL || active_case == CHAIN_RETRY)
		allow_signal(SIGUSR1);
	record_lock("attempt_A", a, atomic_read(&owner_a), LOCK_A);
	complete(&a->ready);
	if (active_case == CHAIN_CANCEL || active_case == CHAIN_RETRY)
		rc = mutex_lock_interruptible(&chain_a);
	else
		mutex_lock(&chain_a);
	if (rc)
		record_lock("interrupted", a, rc, LOCK_A);
	if (active_case == CHAIN_RETRY) {
		if (rc != -EINTR || !signal_pending(current))
			panic("P63 missing test interruption");
		/* This private kthread accepts only our injected SIGUSR1. */
		flush_signals(current);
		record_lock("signal_cleared", a, signal_pending(current), LOCK_A);
		complete(&cleared);
		await_gate(&retry_gate, "allow H to retry A");
		record_lock("retry_attempt_A", a, chain_a_owner(), LOCK_A);
		complete(&retry_ready);
		rc = mutex_lock_interruptible(&chain_a);
	}
	if (!rc) {
		owner_update(&owner_a, 0, current->pid);
		record_lock("acquired_A", a, active_case == CHAIN_RETRY ?
			    chain_a_owner() : 0, LOCK_A);
		owner_update(&owner_a, current->pid, 0);
		mutex_unlock(&chain_a);
		if (active_case == CHAIN_RETRY)
			record_lock("after_retry_unlock", a, chain_a_owner(), LOCK_A);
	}
	complete(&a->done);
	return rc;
}

static void run_chain(enum scenario c)
{
	int l1, h;
	int h_state = c != CHAIN_RELEASE ? TASK_INTERRUPTIBLE : TASK_UNINTERRUPTIBLE;

	active_case = c;
	atomic_set(&event_count, 0);
	atomic_set(&violations, 0);
	atomic_set(&in_lock, 0);
	init_completion(&release_b);
	init_completion(&release_a);
	init_completion(&acquired_b);
	init_completion(&returned_b);
	init_completion(&finish_l2);
	if (c == CHAIN_RETRY) {
		init_completion(&cleared);
		init_completion(&retry_gate);
		init_completion(&retry_ready);
	}
	pr_info("P63 begin case=%s lock_id=%d\n", cases[c], LOCK_A);
	spawn(&second, "L2", 10, chain_l2);
	spawn(&low, "L1", 20, chain_l1);
	l1 = task_pid_nr(low.task);
	wait_blocked(&low, TASK_UNINTERRUPTIBLE);
	record_lock("blocked_B", &low, TASK_UNINTERRUPTIBLE, LOCK_B);
	record_lock("first_donation", &second, l1, LOCK_B);

	spawn(&high, "H", 80, chain_h);
	h = task_pid_nr(high.task);
	wait_blocked(&high, h_state);
	record_lock("blocked_A", &high, h_state, LOCK_A);
	wait_blocked(&low, TASK_UNINTERRUPTIBLE);
	record_lock("chain_wait_B", &low, TASK_UNINTERRUPTIBLE, LOCK_B);
	record_lock("full_chain", &low, h, LOCK_A);
	record_lock("full_chain", &second, l1, LOCK_B);
	if (c != CHAIN_RELEASE) {
		record_lock("signal", &high, SIGUSR1, LOCK_A);
		if (send_sig(SIGUSR1, high.task, 1))
			panic("P63 could not signal H");
		if (c == CHAIN_RETRY)
			await_gate(&cleared, "H cleared signal after -EINTR");
		else
			join(&high, -EINTR);
		wait_blocked(&low, TASK_UNINTERRUPTIBLE);
		record_lock("still_waiting_B", &low, TASK_UNINTERRUPTIBLE, LOCK_B);
		record_lock("after_cancel", &low, h, LOCK_A);
		record_lock("after_cancel", &second, l1, LOCK_B);
	}
	if (c == CHAIN_RETRY) {
		record_lock("retry_gate", &high, 2, LOCK_A);
		complete(&retry_gate);
		await_gate(&retry_ready, "second attempt on A");
		wait_blocked(&high, TASK_INTERRUPTIBLE);
		record_lock("retry_blocked_A", &high, TASK_INTERRUPTIBLE, LOCK_A);
		wait_blocked(&low, TASK_UNINTERRUPTIBLE);
		record_lock("retry_chain_wait_B", &low, TASK_UNINTERRUPTIBLE, LOCK_B);
		record_lock("retry_full_chain", &low, h, LOCK_A);
		record_lock("retry_full_chain", &second, l1, LOCK_B);
	}
	complete(&release_b);
	await_gate(&acquired_b, "L1 acquired B");
	await_gate(&returned_b, "L2 returned from unlock");
	if (atomic_read(&owner_a) != l1 || atomic_read(&owner_b) != l1)
		atomic_inc(&violations);
	if (c != CHAIN_CANCEL) {
		wait_blocked(&high, h_state);
		record_lock("still_waiting_A", &high, h_state, LOCK_A);
	}
	record_lock("post_B_release", &second, l1, LOCK_B);
	record_lock("post_B_release", &low, c == CHAIN_CANCEL ? 0 : h, LOCK_A);
	complete(&finish_l2);
	complete(&release_a);
	join(&second, 0);
	join(&low, 0);
	if (c != CHAIN_CANCEL)
		join(&high, 0);
	if (atomic_read(&owner_a) || atomic_read(&owner_b) ||
	    mutex_is_locked(&chain_a) || mutex_is_locked(&chain_b))
		atomic_inc(&violations);
	emit_case(c);
}

static int __init proj63_measure(void)
{
	cpumask_t saved;
	int c;

	if (!enabled)
		return 0;
	cpumask_copy(&saved, current->cpus_ptr);
	if (!cpu_online(TEST_CPU) || set_cpus_allowed_ptr(current, cpumask_of(0)))
		panic("P63 need CPU0 controller and CPU1 test workers");
	mutex_init(&native_lock);
	rt_mutex_init(&control_lock);
	pr_info("P63 start mode=%s rt=%d scx=%d proxy=%d pi_config=%d chain_protocol=%d cpus=%u critical_iters=%u medium_iters=%u\n",
		use_rt ? "rtmutex" : "native", IS_ENABLED(CONFIG_PREEMPT_RT),
		IS_ENABLED(CONFIG_SCHED_CLASS_EXT), IS_ENABLED(CONFIG_SCHED_PROXY_EXEC),
		IS_ENABLED(CONFIG_PROJ63_MUTEX_PI), chain, num_online_cpus(),
		CRITICAL_ITERS, INTERFERENCE_ITERS);
	for (c = UNCONTENDED; c <= FATAL; c++)
		run_case(c);
	if (chain) {
		if (use_rt)
			panic("P63 chain requires ordinary mutex");
		run_chain(CHAIN_RELEASE);
		run_chain(CHAIN_CANCEL);
		if (retry_chain)
			run_chain(CHAIN_RETRY);
	}
	mutex_destroy(&native_lock);
	if (set_cpus_allowed_ptr(current, &saved))
		panic("P63 cannot restore controller affinity");
	pr_info("P63 complete\n");
	return 0;
}
late_initcall(proj63_measure);
