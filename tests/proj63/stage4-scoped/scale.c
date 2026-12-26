// SPDX-License-Identifier: GPL-2.0
/* KernAdapt isolated, same source under all test kernels. One observer rotates
 * group order and acknowledges only complete effective priority coverage.
 */
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/completion.h>
#include <linux/sched/signal.h>
#include <linux/delay.h>
#include <linux/ktime.h>
#include <uapi/linux/sched/types.h>
#include <linux/proj63_group_rwsem.h>
typedef struct ka_group lock2;
typedef struct ka_reader reader2;
#define INIT2(l) ka_group_init(l)
#define W2(l) ka_write(l,true)
#define READ2(l,r) ka_read(l,r,false)
#define UNREAD2(l,r) ka_read_end(l,r)
#define ARM2 "SCOPED"
#define GROUPS2 16
#define READERS2 64
#define WRITERS2 4
struct part {
	struct task_struct *task;
	struct completion ready, go, done;
	lock2 *lock;
	int level;
	u64 start;
};
static struct part rd[GROUPS2][READERS2], wr[GROUPS2][WRITERS2];
static lock2 locks[GROUPS2];
static int repeats;
static int __init set_repeats(char *s)
{
	return !kstrtoint(s, 0, &repeats);
}
__setup("repeat2=",set_repeats);

static int actor2(void *arg)
{
	struct part *p = arg;
	reader2 r = {};

	if (p->level) {
		struct sched_attr a = {
			.size = sizeof(a), .sched_policy = SCHED_FIFO,
			.sched_priority = p->level,
		};
		int ret;

		allow_signal(SIGKILL);
		BUG_ON(sched_setattr_nocheck(current, &a));
		complete(&p->ready);
		wait_for_completion(&p->go);
		smp_store_release(&p->start, ktime_get_ns());
		ret = W2(p->lock);
		BUG_ON(ret != -EINTR && ret != -ERESTARTSYS);
	} else {
		BUG_ON(READ2(p->lock, &r));
		complete(&p->ready);
		wait_for_completion(&p->go);
		UNREAD2(p->lock, &r);
		BUG_ON(current->prio != 120);
	}
	complete(&p->done);
	return 0;
}

static void begin2(struct part *p, int g, int level)
{
	init_completion(&p->go);
	init_completion(&p->done);
	init_completion(&p->ready);
	p->level = level;
	p->lock = &locks[g];
	p->start = 0;
	p->task = kthread_run(actor2,p,"scale%d",g);
	BUG_ON(IS_ERR(p->task));
	BUG_ON(!wait_for_completion_timeout(&p->ready, 2 * HZ));
}

static void change2(int g, int r, int nrw, int w, int rep, bool cancel)
{
	u64 start[GROUPS2] = {}, end[GROUPS2] = {}, begin, finish;
	int i, j, left = g, target = cancel && !w ? 120 : 99 - 10*(w+1-cancel);
	unsigned long stop = jiffies + 3 * HZ;

	begin = ktime_get_ns();
	for (i = 0; i < g; i++) {
		struct part *p = &wr[i][w];

		if (cancel) {
			start[i] = ktime_get_ns();
			BUG_ON(send_sig(SIGKILL,p->task,1));
		} else {
			complete(&p->go);
		}
	}
	while (left) {
		for (j = 0; j < g; j++) {
			int k;

			i = (j+rep+w)%g;
			if (end[i])
				continue;
			if (!cancel) {
				start[i] = smp_load_acquire(&wr[i][w].start);
				if (!start[i])
					continue;
			}
			for (k=0; k<r; k++)
				if (READ_ONCE(rd[i][k].task->prio) != target)
					break;
			if (k==r) {
				end[i] = ktime_get_ns();
				left--;
			}
		}
		BUG_ON(time_after(jiffies, stop));
		cpu_relax();
	}
	finish=ktime_get_ns();
	if (cancel)
		for (i=0;i<g;i++)
			BUG_ON(!wait_for_completion_timeout(&wr[i][w].done, 2*HZ));
	for (i=0;i<g;i++) {
		BUG_ON(end[i] < start[i]);
		pr_info("SCALE %s %d %d %d %d %d %d %d %d %llu %llu\n",
			ARM2,g,r,nrw,w,rep,cancel,i,target,end[i]-start[i],finish-begin);
	}
}

static void cell2(int g, int r, int nrw, int times)
{
	int i,j,k;

	for (i=0;i<g;i++) {
		INIT2(&locks[i]);
		for (j=0;j<r;j++)
			begin2(&rd[i][j],i,0);
	}
	for (k=0;k<times;k++) {
		for (j=0;j<nrw;j++)
			for (i=0;i<g;i++)
				begin2(&wr[i][j],i,(j+1)*10);
		for (j=0;j<nrw;j++)
			change2(g,r,nrw,j,k,false);
		for (j=nrw-1;j>=0;j--)
			change2(g,r,nrw,j,k,true);
	}
	for (i=0;i<g;i++)
		for (j=0;j<r;j++) {
			complete(&rd[i][j].go);
			BUG_ON(!wait_for_completion_timeout(&rd[i][j].done,2*HZ));
		}
}

static int __init run_scale(void)
{
	int g,r,w;
#ifdef KA_MULTI_TEST
	if (test4 != 15)
		return 0;
#endif

	BUG_ON(set_cpus_allowed_ptr(current,cpumask_of(0)));
	pr_info("SIZES %s lock=%zu token=%zu task=%zu\n",ARM2,
		sizeof(lock2),sizeof(reader2),sizeof(struct task_struct));
	if (repeats > 0)
		cell2(8,8,2,repeats);
	else
		for (g=1;g<=16;g*=2)
			for (r=1;r<=64;r*=2)
				for (w=1;w<=4;w*=2)
					cell2(g,r,w,1);
	pr_info("SCALE PASS\n");
	return 0;
}
late_initcall(run_scale);
