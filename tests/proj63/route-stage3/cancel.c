// SPDX-License-Identifier: GPL-2.0-only
/* All objects are private. This fixture never runs in the timed boot. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/rwsem.h>
#include <linux/sched/signal.h>
#include <linux/sched/task.h>
#include <linux/timekeeping.h>
#include "../sched/sched.h"

#define N 6
#define BUDGET (5ULL * NSEC_PER_SEC)
static DECLARE_RWSEM(sem);
struct actor {
 struct task_struct *p;
 struct completion done;
 int tid, rc;
 u64 req, blocked, signalled, returned;
};
static struct actor a[N];
static DECLARE_COMPLETION(held_done);
static DECLARE_COMPLETION(run_after_queued);
static DECLARE_COMPLETION(busy);
static DECLARE_COMPLETION(owner_done);
static u64 held, busy_start, all_returned, work_end, released;
static int owner_tid, owner_class, started;

static int owner_fn(void *arg)
{
 unsigned int h=1;
 u64 now, t;
 down_write(&sem);
 owner_tid=current->pid;
 owner_class=READ_ONCE(current->sched_class)==&ext_sched_class;
 held=ktime_get_ns(); complete(&held_done);
 BUG_ON(!wait_for_completion_timeout(&run_after_queued,5*HZ));
 busy_start=ktime_get_ns(); complete(&busy);
 do {
  for (int i=0;i<8192;i++) { h=h*1664525+1013904223; barrier_data(h); }
  now=ktime_get_ns();
  t=smp_load_acquire(&all_returned);
  BUG_ON(now-held>BUDGET);
 } while (!t || now-t<32*NSEC_PER_MSEC);
 work_end=ktime_get_ns();
 up_write(&sem);
 released=ktime_get_ns();
 complete(&owner_done);
 return 0;
}
static int waiter_fn(void *arg)
{
 struct actor *r=arg;
 allow_signal(SIGKILL);
 smp_store_release(&r->req,ktime_get_ns());
 r->rc=down_write_killable(&sem);
 r->returned=ktime_get_ns();
 if (!r->rc) up_write(&sem);
 flush_signals(current);
 complete(&r->done);
 return 0;
}
static int run(const char *value,const struct kernel_param *kp)
{
 struct task_struct *owner;
 int n,i;
 u64 now, last, retry_req, retry_acq;
 if (!sysfs_streq(value,"1") || xchg(&started,1)) return -EINVAL;
 if (raw_smp_processor_id()!=0 || !cpu_online(5)) return -ENODEV;
 owner=kthread_create(owner_fn,NULL,"p63cancel/L"); BUG_ON(IS_ERR(owner));
 get_task_struct(owner); kthread_bind(owner,1);
 for (i=0;i<N;i++) {
  init_completion(&a[i].done);
  a[i].p=kthread_create(waiter_fn,&a[i],"p63cancel/W%d",i); BUG_ON(IS_ERR(a[i].p));
  get_task_struct(a[i].p); kthread_bind(a[i].p,2+i%4);
  a[i].tid=a[i].p->pid;
 }
 wake_up_process(owner); BUG_ON(!wait_for_completion_timeout(&held_done,5*HZ));
 for (i=0;i<N;i++) wake_up_process(a[i].p);
 do {
  n=0;
  for (i=0;i<N;i++) {
   if (!smp_load_acquire(&a[i].req)) continue;
   if (!READ_ONCE(a[i].p->on_rq) &&
       (READ_ONCE(a[i].p->__state)&TASK_WAKEKILL) &&
       (READ_ONCE(a[i].p->__state)&TASK_UNINTERRUPTIBLE)) {
    if (!a[i].blocked) a[i].blocked=ktime_get_ns();
    n++;
   }
  }
  BUG_ON(ktime_get_ns()-held>BUDGET);
  if (n<N) usleep_range(100,200);
 } while (n<N);
 complete(&run_after_queued); BUG_ON(!wait_for_completion_timeout(&busy,5*HZ));
 /* Let several ticks see the fully established six-waiter case. */
 msleep(16);
 for (i=0;i<N;i++) {
  a[i].signalled=ktime_get_ns();
  BUG_ON(send_sig(SIGKILL,a[i].p,1));
 }
 last=0;
 for (i=0;i<N;i++) {
  BUG_ON(!wait_for_completion_timeout(&a[i].done,5*HZ));
  BUG_ON(a[i].rc!=-EINTR);
  last=max(last,a[i].returned);
 }
 now=ktime_get_ns(); smp_store_release(&all_returned,now);
 BUG_ON(!wait_for_completion_timeout(&owner_done,5*HZ));
 BUG_ON(kthread_stop_put(owner));
 for (i=0;i<N;i++) BUG_ON(kthread_stop_put(a[i].p));
 retry_req=ktime_get_ns(); BUG_ON(down_write_killable(&sem));
 retry_acq=ktime_get_ns(); up_write(&sem);
 pr_info("P63RW_CANCEL sem=%px owner=%d ext=%d held=%llu busy=%llu last=%llu ack=%llu end=%llu released=%llu retry_req=%llu retry_acq=%llu n=%d\n",
 &sem,owner_tid,owner_class,held,busy_start,last,now,work_end,released,retry_req,retry_acq,N);
 for (i=0;i<N;i++)
  pr_info("P63RW_CW i=%d tid=%d req=%llu blocked=%llu sig=%llu returned=%llu rc=%d\n",
   i,a[i].tid,a[i].req,a[i].blocked,a[i].signalled,a[i].returned,a[i].rc);
 pr_info("P63RW_CANCEL_DONE\n");
 return 0;
}
static const struct kernel_param_ops ops={.set=run};
module_param_cb(run,&ops,NULL,0200);
