// SPDX-License-Identifier: GPL-2.0-only
/* Independent ARM64 correctness fixture. No performance instrumentation. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/signal.h>
#include <linux/sched/debug.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>
#include <linux/wait.h>
#include "rtmutex_common.h"

#define ROUNDS 24
#define WRITES 768
#define READS 3072
enum role { R0, R1, W0, W1, LATE, ROLES };
static const int cpu[ROLES] = {1,2,3,2,1};
static const int fifo[ROLES] = {20,20,45,70,40};
struct subject {
	struct completion start, done;
	struct task_struct *task;
	int entered, permit, completed;
	u32 seen;
};
static struct subject a[ROLES];
static struct proj63_thread_rwlock lock;
static unsigned int current_round;
static u32 version;

static struct task_struct *controller;
static int phase_code;
static void check_at(bool ok, int line)
{
	if (!ok) {
		if (controller) sched_show_task(controller);
		if (!IS_ERR_OR_NULL(a[W1].task)) sched_show_task(a[W1].task);
		if (!IS_ERR_OR_NULL(a[LATE].task)) sched_show_task(a[LATE].task);
		panic("P63ARMG round=%u task=%s line=%d phase=%d w1state=%x w1block=%lx rtowner=%px",
		      current_round, current->comm, line, READ_ONCE(phase_code),
		      !IS_ERR_OR_NULL(a[W1].task)?READ_ONCE(a[W1].task->__state):0,
		      !IS_ERR_OR_NULL(a[W1].task)?READ_ONCE(a[W1].task->blocker):0,
		      rt_mutex_owner(&lock.backend.rwbase.rtmutex));
	}
}
#define require(condition) check_at((condition),__LINE__)

static void epoch(int *p, int wanted)
{
	unsigned long limit = jiffies + 4*HZ;

	while (smp_load_acquire(p) != wanted) {
		if (time_after_eq(jiffies,limit)) {
			pr_emerg("P63ARMG_TIMEOUT want=%d observed=%d now=%lu limit=%lu permits=%d,%d,%d,%d,%d entered=%d,%d,%d,%d,%d ctrstate=%u ctrcpu=%d\n",wanted,
				smp_load_acquire(p),jiffies,limit,a[0].permit,a[1].permit,a[2].permit,a[3].permit,a[4].permit,a[0].entered,a[1].entered,a[2].entered,a[3].entered,a[4].entered,READ_ONCE(controller->__state),task_cpu(controller));
			require(false);
		}
		cpu_relax();
	}
}

static int ordered(void *param)
{
	struct subject *s = param;
	enum role id = s-a;
	bool write = id == W0 || id == W1;
	int i;

	for (i=1; i<=ROUNDS; i++) {
		wait_for_completion(&s->start);
		if (write) {
			proj63_thread_write_lock(&lock);
			WRITE_ONCE(version,READ_ONCE(version)+1);
		} else {
			proj63_thread_read_lock(&lock);
		}
		s->seen = READ_ONCE(version);
		smp_store_release(&s->entered,i);
		epoch(&s->permit,i);
		if (write)
			proj63_thread_write_unlock(&lock);
		else
			proj63_thread_read_unlock(&lock);
		s->completed++;
		complete(&s->done);
	}
	return 0;
}

static void create(int id)
{
	struct sched_param param = {.sched_priority=fifo[id]};
	struct subject *s = &a[id];

	init_completion(&s->start); init_completion(&s->done);
	s->task = kthread_create(ordered,s,"gate-order%d",id);
	require(!IS_ERR(s->task));
	get_task_struct(s->task);
	kthread_bind(s->task,cpu[id]);
	require(!sched_setscheduler_nocheck(s->task,SCHED_FIFO,&param));
	wake_up_process(s->task);
	pr_info("P63ARMG_ID id=%d tid=%d cpu=%d fifo=%d\n",id,task_pid_nr(s->task),cpu[id],fifo[id]);
}

static void grant(int id)
{
	smp_store_release(&a[id].permit,(int)current_round);
	require(wait_for_completion_timeout(&a[id].done,5*HZ));
}

static int who(struct task_struct *task);

/* A top rtmutex waiter can keep running on a different CPU while the
 * holder is on CPU. Test actual membership under wait_lock; waiting for
 * this waiter to schedule out before releasing the holder is circular.
 */
static unsigned int waitset(int *top)
{
	struct rt_mutex_base *rtm=&lock.backend.rwbase.rtmutex;
	struct rb_node *node;
	unsigned long flags;
	unsigned int mask=0;
	*top=-1;
	raw_spin_lock_irqsave(&rtm->wait_lock,flags);
	for(node=rb_first_cached(&rtm->waiters);node;node=rb_next(node)) {
		struct rt_mutex_waiter *w=rb_entry(node,struct rt_mutex_waiter,tree.entry);
		int id=who(w->task);
		if(id<0 || w->lock!=rtm) { mask=~0U; break; }
		if(!mask) *top=id;
		mask|=BIT(id);
	}
	raw_spin_unlock_irqrestore(&rtm->wait_lock,flags);
	return mask;
}

static void parked(int id, unsigned long type)
{
	struct task_struct *t=a[id].task;
	unsigned long expected=(unsigned long)&lock.backend | type;
	unsigned long limit=jiffies+4*HZ;
	int top;

	for (;;) {
		if (READ_ONCE(t->blocker)==expected) {
			if (id==W0) {
				/* Already owns the rtmutex, asleep waiting for active readers. */
				if (wait_task_inactive(t,TASK_UNINTERRUPTIBLE)) break;
			} else if (waitset(&top)&BIT(id)) {
				break;
			}
		}
		require(time_before(jiffies,limit));
		usleep_range(100,200);
	}
	require(task_cpu(t)==cpu[id]);
}

struct sched_observation {unsigned int state; int on_cpu,on_rq; unsigned long blocker;};

static int observe_sched(struct task_struct *task,void *data)
{
	struct sched_observation *s=data;
	s->state=READ_ONCE(task->__state);
	s->on_cpu=READ_ONCE(task->on_cpu);
	s->on_rq=READ_ONCE(task->on_rq);
	s->blocker=READ_ONCE(task->blocker);
	return 0;
}

/* All referenced tasks stay alive through the final observation. */
static int who(struct task_struct *t)
{
	int i;
	if (!t) return -1;
	for(i=0;i<ROLES;i++) if(a[i].task==t) return i;
	return -2;
}

struct observed {
	const char *phase;
	int round, owner, writer, blocked, top, on_cpu, on_rq;
	unsigned int waitmask;
	u32 count,state,value;
	unsigned long obj,blocker;
};
static struct observed observations[ROUNDS*9];
static unsigned int used;

static void snapshot(const char *phase,u32 expected,int owner,int exclusive,int blocked)
{
	u32 count=atomic_read(&lock.backend.rwbase.readers);
	int actual=who(rt_mutex_owner(&lock.backend.rwbase.rtmutex));
	int writer=who(rwsem_owner(&lock.backend));
	struct task_struct *waiter=blocked<0?NULL:a[blocked].task;
	unsigned long obj=(unsigned long)&lock.backend;
	struct sched_observation sched={};
	int top;
	unsigned int mask=waitset(&top);

	if (waiter) {
		require(!task_call_func(waiter,observe_sched,&sched));
		if (blocked==W0) require(!sched.on_cpu && !sched.on_rq && sched.state==TASK_UNINTERRUPTIBLE);
	}

	require(actual==owner && writer==exclusive && count==expected);
	require(used<ARRAY_SIZE(observations));
	observations[used++]=(struct observed){
		.phase=phase,.round=current_round,.count=count,.owner=actual,.writer=writer,
		.blocked=blocked,.obj=obj,.blocker=sched.blocker,.state=sched.state,
		.on_rq=sched.on_rq,.on_cpu=sched.on_cpu,.waitmask=mask,.top=top,.value=READ_ONCE(version),
	};
	WRITE_ONCE(phase_code,used);
}

static void run_ordered(void)
{
	int i;
	for(i=0;i<ROLES;i++) create(i);
	for(current_round=1;current_round<=ROUNDS;current_round++) {
		int r=current_round;
		complete(&a[R0].start); epoch(&a[R0].entered,r);
		complete(&a[R1].start); epoch(&a[R1].entered,r);
		require(a[R0].seen==2*(r-1) && a[R1].seen==2*(r-1));
		snapshot("shared",READER_BIAS+2,-1,-1,-1);
		complete(&a[W0].start); parked(W0,BLOCKER_TYPE_RWSEM_WRITER);
		snapshot("drain_two",2,W0,-1,W0);
		grant(R0);
		parked(W0,BLOCKER_TYPE_RWSEM_WRITER);
		snapshot("last_reader",1,W0,-1,W0);
		complete(&a[LATE].start); parked(LATE,BLOCKER_TYPE_RWSEM_READER);
		snapshot("late_queued",1,W0,-1,LATE);
		grant(R1); epoch(&a[W0].entered,r);
		parked(LATE,BLOCKER_TYPE_RWSEM_READER);
		snapshot("writer0",WRITER_BIAS,W0,W0,LATE);
		complete(&a[W1].start); parked(W1,BLOCKER_TYPE_RWSEM_WRITER);
		snapshot("next_writer",WRITER_BIAS,W0,W0,W1);
		grant(W0); epoch(&a[W1].entered,r);
		parked(LATE,BLOCKER_TYPE_RWSEM_READER);
		snapshot("writer1",WRITER_BIAS,W1,W1,LATE);
		grant(W1); epoch(&a[LATE].entered,r);
		require(a[LATE].seen==2*r);
		snapshot("late_admitted",READER_BIAS+1,-1,-1,-1);
		grant(LATE);
		snapshot("idle",READER_BIAS,-1,-1,-1);
	}
	for(i=0;i<ROLES;i++) {
		struct task_struct *task=a[i].task;
		a[i].task=NULL;
		require(!kthread_stop_put(task));
		pr_info("P63ARMG_DONE id=%d count=%d\n",i,a[i].completed);
	}
	for(i=0;i<used;i++) {
		struct observed *o=&observations[i];
		pr_info("P63ARMG round=%d phase=%s count=%u owner=%d writer=%d waiter=%d addr=%lx blocker=%lx state=%u value=%u mask=%u top=%d on_cpu=%d on_rq=%d\n",
			o->round,o->phase,o->count,o->owner,o->writer,o->blocked,o->obj,o->blocker,o->state,o->value,o->waitmask,o->top,o->on_cpu,o->on_rq);
	}

}

struct publication { u32 generation,inverse,shuffled; };
static struct publication payload;
static struct proj63_thread_rwlock published_lock;
static struct completion start_stress;
struct runner {struct task_struct *task; struct completion done; int id,ops,interior,distinct;u32 last;};
static struct runner clients[4];

static u32 checksum(u32 generation)
{
	return generation*2654435761U+0x755d85a3;
}

/* No per-payload atomics, gates, completions or ad-hoc memory barriers.
 * Both writer and reader access three words exclusively through this lock.
 */
static int stress(void *arg)
{
	struct runner *s=arg;
	bool write=s->id<2;
	int i, n=write?WRITES:READS;

	wait_for_completion(&start_stress);
	for(i=0;i<n;i++) {
		u32 v;
		if (write) {
			proj63_thread_write_lock(&published_lock);
			v=READ_ONCE(payload.generation)+1;
			WRITE_ONCE(payload.generation,v);
			udelay(1);
			WRITE_ONCE(payload.inverse,~v);
			WRITE_ONCE(payload.shuffled,checksum(v));
			proj63_thread_write_unlock(&published_lock);
		} else {
			proj63_thread_read_lock(&published_lock);
			v=READ_ONCE(payload.generation);
			require(READ_ONCE(payload.inverse)==~v && READ_ONCE(payload.shuffled)==checksum(v));
			require(v>=s->last && v<=2*WRITES);
			s->interior+=(v>0 && v<2*WRITES);
			s->distinct+=(v!=s->last);
			s->last=v;
			proj63_thread_read_unlock(&published_lock);
		}
		s->ops++;
		if (!(i%8)) usleep_range(100,170);
	}
	complete(&s->done);
	return 0;
}

static void run_stress(void)
{
	int i;
	proj63_thread_rwlock_init(&published_lock);
	payload.inverse=~0U;
	payload.shuffled=checksum(0);
	init_completion(&start_stress);
	for(i=0;i<4;i++) {
		struct runner *s=&clients[i];
		s->id=i;
		init_completion(&s->done);
		s->task=kthread_create(stress,s,"gate-str%d",i);
		require(!IS_ERR(s->task));
		get_task_struct(s->task);
		kthread_bind(s->task,i);
		wake_up_process(s->task);
	}
	complete_all(&start_stress);
	for(i=0;i<4;i++) {
		struct runner *s=&clients[i];
		require(wait_for_completion_timeout(&s->done,12*HZ));
		require(!kthread_stop_put(s->task));
		require(s->ops==(i<2?WRITES:READS));
		if(i>=2) require(s->interior>0 && s->distinct>1);
		pr_info("P63ARMG_STRESS id=%d cpu=%d ops=%d interior=%d distinct=%d last=%u\n",
			i,i,s->ops,s->interior,s->distinct,s->last);
	}
	proj63_thread_read_lock(&published_lock);
	require(payload.generation==2*WRITES && payload.inverse==~payload.generation &&
		payload.shuffled==checksum(payload.generation));
	proj63_thread_read_unlock(&published_lock);
	require(!rwsem_is_locked(&published_lock.backend) && debug_locks);
	pr_info("P63ARMG_PASS rounds=%d published=%u lockdep=%d\n",ROUNDS,payload.generation,debug_locks);
}

static int __init gate_test(void)
{
	controller = current;
	require(num_online_cpus()==4 && IS_ENABLED(CONFIG_PROVE_LOCKING));
	require(!set_cpus_allowed_ptr(current,cpumask_of(0)));
	proj63_thread_rwlock_init(&lock);
	run_ordered();
	run_stress();
	return 0;
}
late_initcall(gate_test);
