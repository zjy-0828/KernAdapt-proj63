// SPDX-License-Identifier: GPL-2.0
/* Fixed CPUs. Keep all allocation and printing out of the atomic sections.
 * A low writer arrives first, two equal higher writers follow in order.
 */
#include <linux/init.h>
#include <linux/ktime.h>
#include <linux/kthread.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/proj63_spin_pi.h>
#include <uapi/linux/sched/types.h>
#define H_RUNS 272
struct h_actor {
	struct task_struct *task;
	struct completion launch, done, exit;
};
static struct h_actor actors[3];
static struct ka_spin hp;
static rwlock_t hs;
static bool pi, stop;
static int order, trial;
struct hand {
	u64 req[3], got[3], end[3], drop, returned, base, raised[2];
	int seq[3];
};
static struct hand result[2][H_RUNS];

static int worker_h(void *arg)
{
	int i=(long)arg;
	struct h_actor *a=&actors[i];
	struct ka_token t={};
	struct sched_attr sa={.size=sizeof(sa),.sched_policy=SCHED_FIFO,
			       .sched_priority=i ? 50 : 10};

	BUG_ON(sched_setattr_nocheck(current,&sa));
	for (;;) {
		struct hand *r;

		wait_for_completion(&a->launch);
		if (stop)
			break;
		r=&result[pi][trial];
		smp_store_release(&r->req[i],ktime_get_ns());
		if (pi)
			BUG_ON(ka_spin_take(&hp,&t,true,false));
		else
			write_lock(&hs);
		r->got[i]=ktime_get_ns();
		BUG_ON(preemptible() || irqs_disabled());
		r->seq[i]=order++;
		udelay(6);
		if (pi)
			ka_spin_drop(&hp,&t);
		else
			write_unlock(&hs);
		r->end[i]=ktime_get_ns();
		BUG_ON(!preemptible() || irqs_disabled() || current->prio!=99-sa.sched_priority);
		complete(&a->done);
	}
	complete(&a->exit);
	return 0;
}

static void one_h(void)
{
	struct ka_token t={};
	struct hand *r=&result[pi][trial];
	int i;
	u64 limit=ktime_get_ns()+500000000ULL;

	order=0;
	r->base=ktime_get_ns();
	if (pi)
		BUG_ON(ka_spin_take(&hp,&t,false,false));
	else
		read_lock(&hs);
	for (i=0;i<3;i++) {
		complete(&actors[i].launch);
		while (!smp_load_acquire(&r->req[i])) {
			BUG_ON(ktime_get_ns()>limit);
			cpu_relax();
		}
		if (pi && i<2) {
			while (READ_ONCE(current->prio)!=(i ? 49 : 89)) {
				BUG_ON(ktime_get_ns()>limit);
				cpu_relax();
			}
			r->raised[i]=ktime_get_ns();
		}
		/* A fixed minimum lead. If the PI queue is not complete we
		 * fail the trial instead of silently accepting out-of-order input.
		 */
		while (ktime_get_ns()<r->req[i]+30000)
			cpu_relax();
		if (pi) {
			int n;
			do {
				raw_spin_lock(&hp.state);
				n=list_count_nodes(&hp.queue);
				raw_spin_unlock(&hp.state);
				BUG_ON(ktime_get_ns()>limit);
			} while (n<i+1);
		}
	}
	r->drop=ktime_get_ns();
	if (pi)
		ka_spin_drop(&hp,&t);
	else
		read_unlock(&hs);
	r->returned=ktime_get_ns();
	BUG_ON(!preemptible() || irqs_disabled() || current->prio!=120);
	for (i=0;i<3;i++)
		BUG_ON(!wait_for_completion_timeout(&actors[i].done,2*HZ));
	BUG_ON(order!=3);
	if (pi)
		BUG_ON(r->seq[1] || r->seq[2]!=1 || r->seq[0]!=2);
}

static int __init run_h(void)
{
	int i,j,k;
	struct ka_token token={};
	unsigned long flags;
	u64 lo,hi;
	int pc;

	BUG_ON(set_cpus_allowed_ptr(current,cpumask_of(0)));
	rwlock_init(&hs);
	ka_spin_init(&hp);
	pc=preempt_count();
	local_irq_save(flags);
	BUG_ON(ka_spin_take(&hp,&token,true,true)!=-EINVAL || !irqs_disabled());
	local_irq_restore(flags);
	preempt_disable();
	BUG_ON(ka_spin_take(&hp,&token,false,false)!=-EINVAL);
	preempt_enable();
	BUG_ON(pc!=preempt_count() || token.task);
	for (i=0;i<3;i++) {
		struct h_actor *a=&actors[i];

		init_completion(&a->launch);
		init_completion(&a->done);
		init_completion(&a->exit);
		a->task=kthread_create(worker_h,(void *)(long)i,"handoff%d",i);
		BUG_ON(IS_ERR(a->task));
		kthread_bind(a->task,i+1);
		wake_up_process(a->task);
	}
	for (trial=0;trial<H_RUNS;trial++)
		for (j=0;j<2;j++) {
			pi=(trial+j)&1;
			one_h();
		}
	stop=true;
	for (i=0;i<3;i++) {
		complete(&actors[i].launch);
		wait_for_completion(&actors[i].exit);
	}
	for (j=0;j<2;j++) {
		for (k=0;k<32;k++) {
			lo=ktime_get_ns();
			for (i=0;i<4096;i++) {
				if (j) {
					BUG_ON(ka_spin_take(&hp,&token,true,false));
					ka_spin_drop(&hp,&token);
				} else {
					write_lock(&hs);
					write_unlock(&hs);
				}
			}
			hi=ktime_get_ns();
			pr_info("COST %d %d %llu\n",j,k,hi-lo);
		}
		for (k=0;k<H_RUNS;k++) {
			struct hand *r=&result[j][k];

			pr_info("HAND %d %d %d %d %d %llu %llu %llu %llu %llu %llu %llu %llu %llu\n",
				j,k,r->seq[0],r->seq[1],r->seq[2],r->got[1]-r->drop,
				r->got[0]-r->req[0],r->got[1]-r->req[1],r->got[2]-r->req[2],
				r->returned-r->drop,r->returned-r->base,
				j?r->raised[0]-r->req[0]:0,j?r->raised[1]-r->req[1]:0,
				max(r->end[0],max(r->end[1],r->end[2]))-r->drop);
		}
	}
	pr_info("HAND PASS\n");
	return 0;
}
late_initcall(run_h);
