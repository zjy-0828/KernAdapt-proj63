// SPDX-License-Identifier: GPL-2.0-only
/* Disposable test selected by an explicit boot argument. The lock under test
 * is private to this fixture. Readers use the ordinary public API only.
 */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include <generated/utsrelease.h>
#include <linux/wait.h>
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
#include "rtmutex_common.h"
#endif

enum role { R0, R1, W, ACTORS };
static const int fifo[] = { 10, 30, 80 };
struct actor {
	struct task_struct *task;
	struct completion go, attempted, entered, unwind, leave, released, finish;
	int inside_call, holds, attempts, acquired, cancellation;
};
static struct actor actors[ACTORS], extra;
static bool capacity,selected;
static struct rw_semaphore sem;
#ifdef CONFIG_PROJ63_RWSEM_PI
static struct proj63_rwsem_reader_bank reader_bank;
#endif
static atomic_t readers, writers;
static const char *scenario;
static bool cancel, enabled;

static int __init choose(char *s)
{
	enabled=s && !strcmp(s,"1");
	return 1;
}
__setup("proj63.auto_readers=",choose);

#define REQUIRE(ok) do { if (!(ok)) panic("P63AR failed case=%s role=%s line=%d",scenario,current->comm,__LINE__); } while (0)

static void wait_gate(struct completion *c)
{
	REQUIRE(wait_for_completion_timeout(c,8*HZ));
}

static void call(struct actor *a)
{
	a->attempts++;
	WRITE_ONCE(a->inside_call,1);
	complete(&a->attempted);
}

static void entered(struct actor *a)
{
	WRITE_ONCE(a->inside_call,0);
	a->acquired++;
	WRITE_ONCE(a->holds,1);
	complete(&a->entered);
}

static int reader(void *arg)
{
	struct actor *a=arg;
	wait_gate(&a->go);
	call(a);
	down_read(&sem);
	REQUIRE(atomic_inc_return(&readers)<=(capacity?3:2) && !atomic_read(&writers));
	entered(a);
	/* Ordinary rwsem read ownership permits sleeping in this critical section. */
	wait_gate(&a->leave);
	atomic_dec(&readers);
	up_read(&sem);
	WRITE_ONCE(a->holds,0);
	complete(&a->released);
	wait_gate(&a->finish);
	return 0;
}

static int writer(void *arg)
{
	struct actor *a=arg;
	if (cancel) allow_signal(SIGKILL);
	wait_gate(&a->go);
	call(a);
	if (cancel) {
		int rc=down_write_killable(&sem);
		WRITE_ONCE(a->inside_call,0);
		a->cancellation=rc;
		REQUIRE(rc==-EINTR);
		flush_signals(current);
		REQUIRE(!signal_pending(current));
		pr_info("P63AR_CANCEL case=%s tid=%d rc=%d pending=%d\n",scenario,task_pid_nr(current),rc,signal_pending(current));
		complete(&a->unwind);
		wait_gate(&a->go);
		call(a);
	}
	down_write(&sem);
	REQUIRE(atomic_inc_return(&writers)==1 && !atomic_read(&readers));
	entered(a);
	wait_gate(&a->leave);
	atomic_dec(&writers);
	up_write(&sem);
	WRITE_ONCE(a->holds,0);
	complete(&a->released);
	wait_gate(&a->finish);
	return 0;
}

static void spawn(int id)
{
	struct actor *a=id==ACTORS?&extra:&actors[id];
	struct sched_param p={.sched_priority=id==ACTORS?15:fifo[id]};
	*a=(struct actor){};
	init_completion(&a->go); init_completion(&a->attempted);
	init_completion(&a->entered); init_completion(&a->unwind);
	init_completion(&a->leave); init_completion(&a->released);
	init_completion(&a->finish);
	a->task=kthread_create(id==W?writer:reader,a,"p63ar-%d",id);
	REQUIRE(!IS_ERR(a->task));
	get_task_struct(a->task);
	kthread_bind(a->task,id==ACTORS?0:id+1);
	REQUIRE(!sched_setscheduler_nocheck(a->task,SCHED_FIFO,&p));
	wake_up_process(a->task);
}

static void begin(int id)
{
	struct actor *a=id==ACTORS?&extra:&actors[id];
	complete(&a->go);
	wait_gate(&a->attempted);
	if (id!=W) wait_gate(&a->entered);
}

static void release(int id)
{
	struct actor *a=id==ACTORS?&extra:&actors[id];
	complete(&a->leave);
	wait_gate(&a->released);
}

static void blocked(bool killable)
{
	struct actor *a=&actors[W];
	unsigned int state=killable?TASK_KILLABLE:TASK_UNINTERRUPTIBLE;
	unsigned long limit=jiffies+5*HZ;
	while (!READ_ONCE(a->inside_call) || !wait_task_inactive(a->task,state)) {
		REQUIRE(time_before(jiffies,limit));
		usleep_range(50,120);
	}
	REQUIRE(!READ_ONCE(a->holds));
}

struct sched_obs {int base,eff,cpu,policy,state,on_cpu,on_rq; unsigned long blocker;};
static int observe(struct task_struct *p,void *arg)
{
	struct sched_obs *o=arg;
	o->base=p->normal_prio; o->eff=p->prio; o->cpu=task_cpu(p); o->policy=p->policy;
	o->state=READ_ONCE(p->__state); o->on_cpu=p->on_cpu; o->on_rq=p->on_rq; o->blocker=READ_ONCE(p->blocker);
	return 0;
}

/* Observer only. Registration and ownership are never changed by the fixture. */
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
static int subject(struct task_struct *t)
{
	int i;
	if(!t) return -1;
	for(i=0;i<ACTORS;i++) if(actors[i].task==t) return i;
	if(capacity && extra.task==t) return ACTORS;
	return -2;
}
static int wait_slot(void)
{
	struct task_struct *w=actors[W].task;
	struct rt_mutex_waiter *waiter;
	unsigned long flags;
	int slot=-1, i;
	raw_spin_lock_irqsave(&w->pi_lock,flags);
	waiter=w->pi_blocked_on;
	if(waiter) {
		slot=-2;
		for(i=0;i<2;i++) if(waiter->lock==&sem.reader_pi[i].guard) slot=i;
	}
	raw_spin_unlock_irqrestore(&w->pi_lock,flags);
	return slot;
}
#endif

static void sample(const char *phase)
{
	struct sched_obs o[ACTORS],x={};
	int i,owner=-1,slot[2]={-9,-9},guard[2]={-9,-9},wait=-9;
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	REQUIRE(!!READ_ONCE(sem.reader_pi)==selected);
	if(selected) {
		for(i=0;i<2;i++) {
			slot[i]=subject(READ_ONCE(sem.reader_pi[i].task));
			guard[i]=subject(rt_mutex_owner(&sem.reader_pi[i].guard));
		}
		wait=wait_slot();
	}
#endif
	struct task_struct *s=rwsem_owner(&sem);
	if (s) owner=-2;
	if (capacity && s==extra.task) owner=ACTORS;
	for(i=0;i<ACTORS;i++) {
		REQUIRE(!task_call_func(actors[i].task,observe,&o[i]));
		if (s==actors[i].task) owner=i;
	}
	if (capacity) REQUIRE(!task_call_func(extra.task,observe,&x));
	pr_info("P63AR case=%s phase=%s addr=%lx read=%d write=%d locked=%d contended=%d owner=%d r0=%d r1=%d w=%d e0=%d e1=%d ew=%d b0=%d b1=%d bw=%d s0=%d s1=%d ws=%d wcpu=%d wrq=%d blocker=%lx in_call=%d x=%d xtid=%d xb=%d xe=%d slot0=%d slot1=%d guard0=%d guard1=%d wait_slot=%d\n",
		scenario,phase,(unsigned long)&sem,atomic_read(&readers),atomic_read(&writers),
		rwsem_is_locked(&sem),rwsem_is_contended(&sem),owner,
		READ_ONCE(actors[R0].holds),READ_ONCE(actors[R1].holds),READ_ONCE(actors[W].holds),
		o[R0].eff,o[R1].eff,o[W].eff,o[R0].base,o[R1].base,o[W].base,
		o[R0].state,o[R1].state,o[W].state,o[W].on_cpu,o[W].on_rq,o[W].blocker,READ_ONCE(actors[W].inside_call),capacity?READ_ONCE(extra.holds):0,
		capacity?task_pid_nr(extra.task):0,x.base,x.eff,slot[0],slot[1],guard[0],guard[1],wait);
}

static void run_case(const char *name,int entry_first,int release_first,bool cancel_both,bool after_one)
{
	int id;
	scenario=name; capacity=!strcmp(name,"capacity"); selected=strcmp(name,"plain")!=0;
	cancel=cancel_both||after_one;
#ifdef CONFIG_PROJ63_RWSEM_PI
	if(selected) init_rwsem_reader_pi(&sem,&reader_bank);
	else init_rwsem(&sem);
#else
	init_rwsem(&sem);
#endif
	for(id=0;id<ACTORS;id++) spawn(id);
	if(capacity) spawn(ACTORS);
	for(id=0;id<ACTORS;id++) {
		struct sched_obs o;
		REQUIRE(!task_call_func(actors[id].task,observe,&o));
		pr_info("P63AR_ID case=%s role=%d tid=%d cpu=%d policy=%d base=%d fifo=%d\n",
			scenario,id,task_pid_nr(actors[id].task),o.cpu,o.policy,o.base,fifo[id]);
	}
	begin(entry_first); begin(1-entry_first);
	if (capacity) { begin(ACTORS); pr_info("P63AR_EXTRA tid=%d cpu=%d fifo=15\n",task_pid_nr(extra.task),task_cpu(extra.task)); }
	sample("shared");
	begin(W); blocked(cancel); sample("waiting");
	if (after_one) {
		release(release_first); blocked(true); sample("one_before_cancel");
	}
	if (cancel) {
		REQUIRE(!send_sig(SIGKILL,actors[W].task,1));
		wait_gate(&actors[W].unwind); sample("cancelled");
		begin(W); blocked(false); sample("retry_waiting");
	}
	if (!after_one) {
		release(release_first); blocked(false); sample("one");
	}
	release(1-release_first);
	if (capacity) { blocked(false); sample("overflow_only"); release(ACTORS); }
	wait_gate(&actors[W].entered);
	sample("exclusive"); release(W); sample("idle");
	for(id=0;id<ACTORS;id++) {
		struct actor *a=&actors[id];
		pr_info("P63AR_DONE case=%s role=%d attempts=%d acquired=%d rc=%d eff=%d base=%d\n",
			scenario,id,a->attempts,a->acquired,a->cancellation,
			READ_ONCE(a->task->prio),READ_ONCE(a->task->normal_prio));
		complete(&a->finish); REQUIRE(!kthread_stop_put(a->task));
	}
	if(capacity) {
		pr_info("P63AR_EXTRA_DONE tid=%d attempts=%d acquired=%d eff=%d base=%d\n",task_pid_nr(extra.task),extra.attempts,extra.acquired,READ_ONCE(extra.task->prio),READ_ONCE(extra.task->normal_prio));
		complete(&extra.finish); REQUIRE(!kthread_stop_put(extra.task));
	}
	REQUIRE(debug_locks && !atomic_read(&readers) && !atomic_read(&writers) && !rwsem_is_locked(&sem));
	pr_info("P63AR_END case=%s clean=1\n",scenario);
}

/* Match the legal BPF deferred unlock pattern. The acquirer drops its
 * lockdep annotation before another task performs the physical release.
 */
static DECLARE_RWSEM(transfer_sem);
static DECLARE_COMPLETION(transfer_ready);
struct xfer_hold { struct completion ready,leave; };
static struct xfer_hold companion;
static int transfer_companion(void *arg)
{
	down_read(&transfer_sem);
	complete(&companion.ready);
	wait_gate(&companion.leave);
	up_read(&transfer_sem);
	return 0;
}

static int transfer_acquire(void *arg)
{
	if(arg) down_read(&transfer_sem);
	else REQUIRE(down_read_trylock(&transfer_sem)==1);
	rwsem_release(&transfer_sem.dep_map,_RET_IP_);
	complete(&transfer_ready);
	return 0;
}

static void check_transfer(bool ordinary)
{
	struct task_struct *t,*other=NULL;
	int tid, slots=-1;
	scenario=ordinary?"ordinary_transfer":"try_transfer";
	if(ordinary) {
		init_completion(&companion.ready);init_completion(&companion.leave);
		other=kthread_create(transfer_companion,NULL,"p63ar-companion");
		REQUIRE(!IS_ERR(other));get_task_struct(other);
		kthread_bind(other,3);wake_up_process(other);wait_gate(&companion.ready);
	}
	t=kthread_create(transfer_acquire,ordinary?&companion:NULL,"p63ar-transfer");
	REQUIRE(!IS_ERR(t));
	get_task_struct(t);
	tid=task_pid_nr(t);
	kthread_bind(t,2);
	wake_up_process(t);
	wait_gate(&transfer_ready);
	REQUIRE(!kthread_stop_put(t));
#ifdef CONFIG_PROJ63_RWSEM_READER_PI
	REQUIRE(!READ_ONCE(transfer_sem.reader_pi));
	slots=0;
#endif
	REQUIRE(rwsem_is_locked(&transfer_sem));
	REQUIRE(!down_write_trylock(&transfer_sem));
	if (ordinary) {
		rwsem_acquire_read(&transfer_sem.dep_map,0,0,_RET_IP_);
		up_read(&transfer_sem);
		REQUIRE(rwsem_is_locked(&transfer_sem) && !down_write_trylock(&transfer_sem));
		complete(&companion.leave);
		REQUIRE(!kthread_stop_put(other));
	} else {
		up_read_non_owner(&transfer_sem);
	}
	REQUIRE(!rwsem_is_locked(&transfer_sem));
	down_write(&transfer_sem);
	REQUIRE(rwsem_owner(&transfer_sem)==current);
	up_write(&transfer_sem);
	REQUIRE(!rwsem_is_locked(&transfer_sem) && debug_locks);
	pr_info("P63AR_TRANSFER case=%s acquire_tid=%d release_tid=%d acquire_cpu=2 release_cpu=%d try_read=%d companion=%d pre_write_try=0 tracked=%d after_write=1 clean=1\n",scenario,tid,task_pid_nr(current),task_cpu(current),!ordinary,ordinary,slots);
}

static int __init exercise(void)
{
	cpumask_var_t original;
	int i;
	if(!enabled) return 0;
	scenario="setup";
	for(i=0;i<4;i++) if(!cpu_online(i)) {
		pr_err("P63AR_SKIP needs online CPUs 0-3\n");
		return -EINVAL;
	}
	if (!alloc_cpumask_var(&original,GFP_KERNEL)) return -ENOMEM;
	cpumask_copy(original,current->cpus_ptr);
	REQUIRE(!set_cpus_allowed_ptr(current,cpumask_of(0)));
	pr_info("P63AR_BEGIN backend=%d auto=%d cpu=%d kernel=%s\n",
		IS_ENABLED(CONFIG_PROJ63_RWSEM_PI),IS_ENABLED(CONFIG_PROJ63_RWSEM_READER_PI),task_cpu(current),UTS_RELEASE);
	run_case("forward",R0,R0,false,false);
	run_case("reverse",R0,R1,false,false);
	run_case("swapped",R1,R1,false,false);
	run_case("cancel_both",R0,R0,true,false);
	run_case("cancel_remaining",R0,R0,false,true);
	run_case("capacity",R0,R0,false,false);
	run_case("plain",R0,R0,false,false);
	check_transfer(false); check_transfer(true);
	REQUIRE(!set_cpus_allowed_ptr(current,original));
	REQUIRE(cpumask_equal(current->cpus_ptr,original));
	free_cpumask_var(original);
	pr_info("P63AR_PASS cases=7 lockdep=%d affinity_restored=1\n",debug_locks);
	return 0;
}
late_initcall(exercise);
