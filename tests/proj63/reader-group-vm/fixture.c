// SPDX-License-Identifier: GPL-2.0-only
/* Boot-gated, two-CPU laboratory fixture. Controller and workers have
 * separate CPUs. All snapshot subjects remain live until the last sample.
 */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include "proj63_reader_group.h"

enum role { R1, R2, W, LATE, NROLE };
enum scenario { SEQUENCE, CANCEL_FIRST, CANCEL_SECOND };
struct actor {
	struct completion step, ack;
	struct task_struct *task;
};
static const char *const roles[] = { "R1", "R2", "W", "L" };
static const int fifo[] = { 10, 20, 80, 15 };
static const char *const names[] = { "sequence", "cancel_first", "cancel_second" };
static struct proj63_reader_group group;
static struct actor actors[NROLE];
static atomic_t reading, writing;
static enum scenario scenario;
static bool enabled;

static int __init select_fixture(char *value)
{
	enabled = !strcmp(value, "1");
	return 1;
}
__setup("proj63.readers=", select_fixture);

static void gate(struct completion *c)
{
	if (!wait_for_completion_timeout(c, 8 * HZ))
		panic("P63G timeout case=%s task=%s", names[scenario], current->comm);
}

static void expect(int value, int expected)
{
	if (value != expected)
		panic("P63G case=%s task=%s caller=%pS value=%d expected=%d",
		      names[scenario], current->comm, __builtin_return_address(0),
		      value, expected);
}

static void event(enum role role, const char *name, int rc)
{
	pr_info("P63G_ACT case=%s role=%s event=%s tid=%d cpu=%d base=%d eff=%d rc=%d\n",
		names[scenario], roles[role], name, task_pid_nr(current), task_cpu(current),
		READ_ONCE(current->normal_prio), READ_ONCE(current->prio), rc);
}

static void step(enum role role)
{
	gate(&actors[role].step);
}

static void ack(enum role role)
{
	complete(&actors[role].ack);
}

static void advance(enum role role)
{
	complete(&actors[role].step);
	gate(&actors[role].ack);
}

static void reader(enum role role)
{
	int rc;

	event(role, "attempt", 0);
	if (role == LATE)
		ack(role);
	expect(proj63_group_read(&group), 0);
	atomic_inc(&reading);
	expect(atomic_read(&writing), 0);
	rc = proj63_group_read(&group);
	expect(rc, -EDEADLK);
	event(role, "recursive", rc);
	event(role, "enter", 0);
	ack(role);
	step(role);
	event(role, "leave", 0);
	atomic_dec(&reading);
	expect(proj63_group_end_read(&group), 0);
	event(role, "released", 0);
	rc = proj63_group_end_read(&group);
	expect(rc, -EPERM);
	event(role, "double_release", rc);
	ack(role);
}

static void writer(void)
{
	bool cancel = scenario != SEQUENCE;
	int rc;

	if (cancel)
		allow_signal(SIGKILL);
	event(W, "attempt", 0);
	ack(W);
	rc = proj63_group_write(&group, cancel);
	if (cancel) {
		expect(rc, -EINTR);
		flush_signals(current);
		event(W, "cancel", rc);
		ack(W);
		step(W);
		event(W, "retry", 0);
		rc = proj63_group_write(&group, false);
	}
	expect(rc, 0);
	expect(atomic_inc_return(&writing), 1);
	expect(atomic_read(&reading), 0);
	event(W, "enter", 0);
	ack(W);
	step(W);
	event(W, "leave", 0);
	atomic_dec(&writing);
	expect(proj63_group_end_write(&group), 0);
	event(W, "released", 0);
	ack(W);
}

static int worker(void *arg)
{
	enum role role = (struct actor *)arg - actors;

	ack(role);
	step(role);
	if (role == W)
		writer();
	else
		reader(role);
	step(role);
	event(role, "done", 0);
	ack(role);
	return 0;
}

static void start(enum role role)
{
	struct sched_param p = { .sched_priority = fifo[role] };
	struct actor *a = &actors[role];
	struct task_struct *task;

	init_completion(&a->step);
	init_completion(&a->ack);
	task = kthread_create(worker, a, "p63rg-%s", roles[role]);
	if (IS_ERR(task))
		panic("P63G kthread role=%s", roles[role]);
	a->task = get_task_struct(task);
	kthread_bind(task, 1);
	expect(sched_setscheduler_nocheck(task, SCHED_FIFO, &p), 0);
	wake_up_process(task);
	gate(&a->ack);
}

static void parked(enum role role, unsigned long blocker, unsigned int state)
{
	struct task_struct *p = actors[role].task;
	unsigned long until = jiffies + 5 * HZ;

	while (!wait_task_inactive(p, state) || READ_ONCE(p->blocker) != blocker) {
		if (time_after_eq(jiffies, until))
			panic("P63G wait case=%s role=%s actual=%lx expected=%lx state=%x",
			      names[scenario], roles[role], READ_ONCE(p->blocker),
			      blocker, READ_ONCE(p->__state));
		usleep_range(100, 250);
	}
}

static void writer_parked(int slot)
{
	bool cancel = scenario != SEQUENCE;
	unsigned long blocker;

	if (IS_ENABLED(CONFIG_PROJ63_READER_GROUP_PI))
		blocker = (unsigned long)&group.slot[slot].guard | BLOCKER_TYPE_MUTEX;
	else if (!cancel)
		blocker = (unsigned long)&group.sem | BLOCKER_TYPE_RWSEM_WRITER;
	else
		blocker = 0; /* Existing rwsem only tags uninterruptible writes. */
	parked(W, blocker, cancel ? TASK_KILLABLE : TASK_UNINTERRUPTIBLE);
}

/* Only translate the four pinned task references. Bad non-NULL owners are
 * reported as -1 and rejected by the host without dereferencing a stranger.
 */
static int observed_tid(struct task_struct *owner)
{
	int i;

	if (!owner)
		return 0;
	for (i = 0; i < NROLE; i++)
		if (owner == actors[i].task)
			return task_pid_nr(actors[i].task);
	return -1;
}

static int mutex_tid(struct mutex *m)
{
	return observed_tid((struct task_struct *)mutex_get_owner(m));
}

static void snapshot(const char *phase)
{
	struct task_struct *r1 = actors[R1].task, *r2 = actors[R2].task;
	struct task_struct *w = actors[W].task, *l = actors[LATE].task;

	pr_info("P63G case=%s phase=%s cpu=%d e1=%d e2=%d ew=%d el=%d b1=%d b2=%d bw=%d bl=%d wb=%lx lb=%lx ws=%u ls=%u adm=%d g0=%d g1=%d g2=%d s0=%d s1=%d s2=%d raw=%u drain=%d exclusive=%d registered_w=%d read_cs=%d write_cs=%d\n",
		names[scenario], phase, task_cpu(current), READ_ONCE(r1->prio),
		READ_ONCE(r2->prio), READ_ONCE(w->prio), READ_ONCE(l->prio),
		READ_ONCE(r1->normal_prio), READ_ONCE(r2->normal_prio),
		READ_ONCE(w->normal_prio), READ_ONCE(l->normal_prio),
		READ_ONCE(w->blocker), READ_ONCE(l->blocker), READ_ONCE(w->__state),
		READ_ONCE(l->__state), mutex_tid(&group.admission),
		mutex_tid(&group.slot[0].guard), mutex_tid(&group.slot[1].guard),
		mutex_tid(&group.slot[2].guard), observed_tid(READ_ONCE(group.slot[0].reader)),
		observed_tid(READ_ONCE(group.slot[1].reader)), observed_tid(READ_ONCE(group.slot[2].reader)),
		(unsigned int)atomic_read(&group.sem.rwbase.readers),
		observed_tid(rt_mutex_owner(&group.sem.rwbase.rtmutex)),
		observed_tid(rwsem_owner(&group.sem)), observed_tid(READ_ONCE(group.writer)),
		atomic_read(&reading), atomic_read(&writing));
}

static void audit(const char *name, int rc, int wanted)
{
	expect(rc, wanted);
	pr_info("P63G_AUDIT case=%s check=%s rc=%d tid=%d cpu=%d\n",
		names[scenario], name, rc, task_pid_nr(current), task_cpu(current));
}

static void run_case(enum scenario which)
{
	unsigned long admission = (unsigned long)&group.admission | BLOCKER_TYPE_MUTEX;
	int i;

	scenario = which;
	for (i = 0; i < NROLE; i++)
		start(i);
	pr_info("P63G_BEGIN case=%s pi=%d m=%d r=%d cpu=%d ctrl=%d t1=%d t2=%d tw=%d tl=%d ad=%lx sem=%lx a0=%lx a1=%lx a2=%lx\n",
		names[which], IS_ENABLED(CONFIG_PROJ63_READER_GROUP_PI), IS_ENABLED(CONFIG_PROJ63_MUTEX_PI),
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI), task_cpu(current), task_pid_nr(current),
		task_pid_nr(actors[R1].task), task_pid_nr(actors[R2].task),
		task_pid_nr(actors[W].task), task_pid_nr(actors[LATE].task),
		(unsigned long)&group.admission, (unsigned long)&group.sem,
		(unsigned long)&group.slot[0].guard, (unsigned long)&group.slot[1].guard,
		(unsigned long)&group.slot[2].guard);
	advance(R1);
	advance(R2);
	audit("foreign_read_release", proj63_group_end_read(&group), -EPERM);
	snapshot("both");
	advance(W);
	writer_parked(0);
	snapshot("first");
	advance(LATE);
	parked(LATE, admission, TASK_UNINTERRUPTIBLE);
	snapshot("late_wait");
	if (which != CANCEL_FIRST) {
		advance(R1);
		writer_parked(1);
		snapshot("second");
	}
	if (which == SEQUENCE) {
		advance(R2);
		gate(&actors[W].ack);
		parked(LATE, admission, TASK_UNINTERRUPTIBLE);
		audit("foreign_write_release", proj63_group_end_write(&group), -EPERM);
		snapshot("exclusive");
		advance(W);
		gate(&actors[LATE].ack);
		snapshot("late_only");
		advance(LATE);
	} else {
		expect(send_sig(SIGKILL, actors[W].task, 1), 0);
		gate(&actors[W].ack);
		gate(&actors[LATE].ack);
		snapshot("reopened");
		if (which == CANCEL_FIRST) {
			audit("full", proj63_group_read(&group), -ENOSPC);
			advance(R1);
		}
		advance(R2);
		advance(LATE);
		snapshot("drained");
		advance(W);
		audit("foreign_write_release", proj63_group_end_write(&group), -EPERM);
		snapshot("retry_exclusive");
		advance(W);
	}
	snapshot("idle");
	for (i = 0; i < NROLE; i++) {
		advance(i);
		expect(kthread_stop_put(actors[i].task), 0);
	}
	expect(debug_locks, 1);
	pr_info("P63G_END case=%s violations=0\n", names[which]);
}

static int __init reader_fixture(void)
{
	if (!enabled)
		return 0;
	expect(num_online_cpus(), 2);
	expect(set_cpus_allowed_ptr(current, cpumask_of(0)), 0);
	proj63_group_init(&group);
	run_case(SEQUENCE);
	run_case(CANCEL_FIRST);
	run_case(CANCEL_SECOND);
	return 0;
}
late_initcall(reader_fixture);
