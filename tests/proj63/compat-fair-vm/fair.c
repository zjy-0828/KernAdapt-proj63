// SPDX-License-Identifier: GPL-2.0-only
/* All times come from the guest's monotonic clock. Actor storage outlives each join. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/hung_task.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/sched/task.h>
#include <linux/sched/signal.h>
#include <linux/timekeeping.h>
#include <uapi/linux/sched/types.h>
#include "proj63_reader_group.h"

#define WRITERS 3
#define ROLES 6
#define CAP 4096
struct sample { u64 request, acquire, release; };
struct actor {
	int id, priority, limit, n, retries;
	bool ordered;
	u64 first_reader, last_reader;
	struct completion start, finish, permit, first;
	struct task_struct *task;
};
static struct actor actors[ROLES];
static u64 reader_times[3][CAP];
static struct sample samples[WRITERS][CAP];
static struct proj63_reader_group group;
static struct completion start_all, pressure, winner;
static atomic_t readers, writers, peak, stop;
static int owner;
static const char *scenario;
static void require(bool ok)
{
	if (!ok)
		panic("P63FAIR invariant scenario=%s task=%s site=%pS",scenario,current->comm,__builtin_return_address(0));
}
static void wait_event_done(struct completion *c)
{
	require(wait_for_completion_timeout(c, 8*HZ));
}
static int enter_reader(void)
{
	int rc = proj63_group_read(&group);
	int n;
	if (rc == -ENOSPC)
		return rc;
	require(!rc);
	n = atomic_inc_return(&readers);
	while (n > atomic_read(&peak)) {
		int old = atomic_read(&peak);
		if (old >= n || atomic_cmpxchg(&peak,old,n)==old)
			break;
	}
	require(n <= 3 && !atomic_read(&writers));
	return 0;
}
static void leave_reader(void)
{
	atomic_dec(&readers);
	require(!proj63_group_end_read(&group));
}
static int reader(void *arg)
{
	struct actor *a = arg;
	wait_event_done(&start_all);
	/* The controller does not open the pressure window until all slots are occupied. */
	require(!enter_reader());
	complete(&a->first);
	wait_event_done(&pressure);
	leave_reader();
	while (!atomic_read(&stop)) {
		if (enter_reader()) {
			a->retries++;
			cond_resched();
			continue;
		}
		require(a->n < CAP);
		reader_times[a->id-WRITERS][a->n] = ktime_get_ns();
		if (!a->n) a->first_reader = reader_times[a->id-WRITERS][0];
		a->n++;
		usleep_range(130,220);
		leave_reader();
		a->last_reader = ktime_get_ns();
		usleep_range(160,260);
	}
	complete(&a->finish);
	return 0;
}
static int writer(void *arg)
{
	struct actor *a = arg;
	wait_event_done(&a->start);
	do {
		struct sample *s;
		require(a->n < CAP);
		s = &samples[a->id][a->n];
		s->request = ktime_get_ns();
		require(!proj63_group_write(&group, false));
		s->acquire = ktime_get_ns();
		require(atomic_inc_return(&writers)==1 && !atomic_read(&readers));
		if (a->ordered) {
			WRITE_ONCE(owner,a->id);
			complete(&winner);
			wait_event_done(&a->permit);
		} else {
			usleep_range(100,180);
		}
		atomic_dec(&writers);
		require(!proj63_group_end_write(&group));
		s->release = ktime_get_ns();
		a->n++;
		if (a->ordered) {
			if (a->n == a->limit) break;
		} else {
			usleep_range(340,540);
		}
	} while (!atomic_read(&stop));
	complete(&a->finish);
	return 0;
}
static void spawn(int id,int priority,bool ordered,int limit)
{
	struct actor *a=&actors[id];
	struct sched_param param={.sched_priority=priority};
	memset(a,0,sizeof(*a));
	a->id=id; a->priority=priority; a->ordered=ordered; a->limit=limit;
	init_completion(&a->start); init_completion(&a->finish);
	init_completion(&a->first); init_completion(&a->permit);
	a->task=kthread_create(id<WRITERS?writer:reader,a,"p63fair%d",id);
	require(!IS_ERR(a->task));
	get_task_struct(a->task);
	kthread_bind(a->task,1+id%3);
	if (priority)
		require(!sched_setscheduler_nocheck(a->task,SCHED_FIFO,&param));
	wake_up_process(a->task);
	pr_info("P63FAIR_ACT case=%s id=%d tid=%d cpu=%d fifo=%d\n",scenario,id,task_pid_nr(a->task),1+id%3,priority);
}
static void join(int id)
{
	struct actor *a=&actors[id];
	wait_event_done(&a->finish);
	require(!kthread_stop_put(a->task));
}
static void clear_group(void)
{
	int i;
	require(!atomic_read(&writers) && !atomic_read(&readers));
	require(!mutex_is_locked(&group.admission) && !rwsem_is_locked(&group.sem) && !group.writer);
	for(i=0;i<PROJ63_READER_SLOTS;i++)
		require(!mutex_is_locked(&group.slot[i].guard) && !group.slot[i].reader);
	require(debug_locks);
}
/* For every writer still racing the owner, prove that this task is inactive
 * on this object's admission mutex while the current holder is gated. */
static void observe(int id,struct task_struct *holder,int handoff)
{
	struct task_struct *task=actors[id].task;
	unsigned long expected=(unsigned long)&group.admission|BLOCKER_TYPE_MUTEX;
	unsigned long deadline=jiffies+4*HZ;
	while (READ_ONCE(task->blocker)!=expected || !wait_task_inactive(task,TASK_UNINTERRUPTIBLE)) {
		require(time_before(jiffies,deadline));
		usleep_range(100,200);
	}
	require((struct task_struct *)mutex_get_owner(&group.admission)==holder);
	pr_info("P63FAIR_QUEUE case=%s step=%d waiter=%d tid=%d holder=%d address=%lx blocker=%lx state=%u cpu=%d base=%d eff=%d policy=%d holder_eff=%d\n",
		scenario,handoff,id,task_pid_nr(task),task_pid_nr(holder),
		(unsigned long)&group.admission,READ_ONCE(task->blocker),READ_ONCE(task->__state), task_cpu(task), READ_ONCE(task->normal_prio),
		READ_ONCE(task->prio), READ_ONCE(task->policy), READ_ONCE(holder->prio));
}
static void report(int n)
{
	int i,j;
	for(i=0;i<n;i++) {
		struct actor *a=&actors[i];
		pr_info("P63FAIR_COUNT case=%s id=%d completed=%d retries=%d first_read=%llu last_read=%llu\n",
			scenario,i,a->n,a->retries,a->first_reader,a->last_reader);
		if (i>=WRITERS) continue;
		for(j=0;j<a->n;j++) {
			struct sample *s=&samples[i][j];
			pr_info("P63FAIR_SAMPLE case=%s id=%d seq=%d request=%llu acquire=%llu release=%llu\n",
				scenario,i,j,s->request,s->acquire,s->release);
		}
	}
	pr_info("P63FAIR_CLEAN case=%s admission=0 slots=0 rwsem=0 readers=0 writers=0 lockdep=1 peak=%d\n",scenario,atomic_read(&peak));
}
static void ordered(bool mixed)
{
	int i,j,total=0,done[WRITERS]={};
	scenario=mixed?"queue_mixed":"queue_equal";
	init_completion(&winner);
	atomic_set(&peak,0); atomic_set(&stop,0);
	proj63_group_init(&group);
	require(!proj63_group_write(&group,false));
	for(i=0;i<WRITERS;i++) {
		int limit = (mixed && i) ? 4 : 1;
		spawn(i,(mixed && i)?70:35,true,limit);
		total+=limit;
		complete(&actors[i].start);
		observe(i,current,-1);
	}
	require(!proj63_group_end_write(&group));
	for(j=0;j<total;j++) {
		int won;
		wait_event_done(&winner);
		won=READ_ONCE(owner);
		require(won>=0 && won<WRITERS && done[won]<actors[won].limit);
		for(i=0;i<WRITERS;i++)
			if(i!=won && done[i]<actors[i].limit)
				observe(i,actors[won].task,j);
		pr_info("P63FAIR_WIN case=%s step=%d id=%d tid=%d\n",scenario,j,won,task_pid_nr(actors[won].task));
		done[won]++;
		complete(&actors[won].permit);
	}
	for(i=0;i<WRITERS;i++) join(i);
	clear_group();
	report(WRITERS);
}
static void sustained(bool mixed)
{
	u64 begin,mid,cut;
	int i;
	scenario=mixed?"load_mixed":"load_equal";
	proj63_group_init(&group);
	init_completion(&start_all); init_completion(&pressure);
	atomic_set(&peak,0); atomic_set(&stop,0);
	for(i=0;i<ROLES;i++)
		spawn(i,i<WRITERS?(mixed?20+25*i:45):45,false,0);
	complete_all(&start_all);
	for(i=WRITERS;i<ROLES;i++)
		wait_event_done(&actors[i].first);
	begin=ktime_get_ns();
	for (i=0;i<WRITERS;i++) complete(&actors[i].start);
	complete_all(&pressure);
	msleep(450);
	mid=ktime_get_ns();
	for(i=WRITERS;i<ROLES;i++)
		pr_info("P63FAIR_MID case=%s id=%d entered=%d\n",scenario,i,READ_ONCE(actors[i].n));
	msleep(450);
	atomic_set(&stop,1);
	cut=ktime_get_ns();
	for(i=0;i<ROLES;i++) join(i);
	pr_info("P63FAIR_WINDOW case=%s begin=%llu mid=%llu cut=%llu drain=%llu\n",scenario,begin,mid,cut,ktime_get_ns());
	for (i=WRITERS;i<ROLES;i++) {
		int j, a=0,b=0,d=0;
		for(j=0;j<actors[i].n;j++) {
			u64 t = reader_times[i-WRITERS][j];
			require(t >= begin);
			if (t < mid) a++; else if (t < cut) b++; else d++;
		}
		pr_info("P63FAIR_READS case=%s id=%d first=%d second=%d drain=%d\n",scenario,i,a,b,d);
	}
	clear_group(); report(ROLES);
}
static bool ran;
static int launch(const char *s,const struct kernel_param *unused)
{
	if (!sysfs_streq(s,"1") || ran) return -EINVAL;
	ran=true; scenario="setup";
	require(num_online_cpus()==4);
	require(!set_cpus_allowed_ptr(current,cpumask_of(0)));
	pr_info("P63FAIR_BEGIN gpi=%d controller=%d cpu=%d\n",IS_ENABLED(CONFIG_PROJ63_READER_GROUP_PI),task_pid_nr(current),task_cpu(current));
	ordered(false); ordered(true); sustained(false); sustained(true);
	pr_info("P63FAIR_END\n");
	return 0;
}
static const struct kernel_param_ops ops={.set=launch};
module_param_cb(run,&ops,NULL,0200);
