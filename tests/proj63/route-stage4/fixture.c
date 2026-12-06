// SPDX-License-Identifier: GPL-2.0-only
/* All critical sections are bounded and never sleep in either macro arm. */
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/kthread.h>
#include <linux/moduleparam.h>
#include <linux/proj63_thread_rwlock.h>
#include <linux/sched/task.h>
#include <linux/timer.h>
#include <linux/ktime.h>
#include <uapi/linux/sched/types.h>
#include "../sched/sched.h"
#include "rtmutex_common.h"
#define LIMIT (5ULL*NSEC_PER_SEC)
#define PI IS_ENABLED(CONFIG_PROJ63_RWLOCK_PI)
static struct proj63_thread_rwlock subject, multi;
static DEFINE_RWLOCK(raw);
static struct task_struct *l,*h,*rs[2];
static int held,go,hm,lo_id,hi_id,entered,rready[2],rpermit[2],rdone[2],started,lp0,lp1;
static u64 held_ns,req_ns,unlock_ns,rel_ns,acq_ns;
static struct completion done_l,done_h;
static struct timer_list timer;
static DECLARE_COMPLETION(tdone);
static int hard,soft,disabled,hard_try,soft_try,raw_value;
static int cls(struct task_struct *p)
{
 const struct sched_class *c=READ_ONCE(p->sched_class);
 return c==&ext_sched_class?2:(c==&rt_sched_class?3:(c==&fair_sched_class?1:0));
}
static void idle_until(int *v) {
 u64 t=ktime_get_ns();
 while(!smp_load_acquire(v)){ BUG_ON(ktime_get_ns()-t>LIMIT); usleep_range(50,120); }
}
static void busy_until(int *v){
 u64 t=ktime_get_ns();
 while(!smp_load_acquire(v)){ cpu_relax(); BUG_ON(ktime_get_ns()-t>LIMIT); }
}
static void done(struct completion *c){BUG_ON(!wait_for_completion_timeout(c,5*HZ));}
static struct task_struct *spawn(int (*fn)(void *),void *arg,int cpu,int fifo,const char *name){
 struct sched_param sp={.sched_priority=fifo};struct task_struct *p=kthread_create(fn,arg,"%s",name);
 BUG_ON(IS_ERR(p));get_task_struct(p);kthread_bind(p,cpu);
 BUG_ON(sched_setscheduler_nocheck(p,fifo?SCHED_FIFO:SCHED_NORMAL,&sp));
 return p;
}
static int low(void *arg) {
 proj63_thread_write_lock(&subject);held_ns=ktime_get_ns();lo_id=current->pid;lp0=READ_ONCE(current->prio);
 smp_store_release(&held,1);busy_until(&go);unlock_ns=ktime_get_ns();proj63_thread_write_unlock(&subject);
 rel_ns=ktime_get_ns();lp1=READ_ONCE(current->prio);complete(&done_l);return 0;
}
static int high(void *arg) {
 hi_id=current->pid;smp_store_release(&req_ns,ktime_get_ns());
 if(hm)proj63_thread_read_lock(&subject);else proj63_thread_write_lock(&subject);
 acq_ns=ktime_get_ns();
 if(hm)proj63_thread_read_unlock(&subject);else proj63_thread_write_unlock(&subject);
 complete(&done_h);return 0;
}
static void *backend(struct proj63_thread_rwlock *k){
#ifdef CONFIG_PROJ63_RWLOCK_PI
 return &k->backend.rwbase.rtmutex;
#else
 return &k->backend.raw_lock;
#endif
}
static bool queued(struct proj63_thread_rwlock *k,struct task_struct *p) {
#ifdef CONFIG_PROJ63_RWLOCK_PI
 struct rt_mutex_waiter *w;unsigned long f;bool yes;
 raw_spin_lock_irqsave(&p->pi_lock,f);w=p->pi_blocked_on;
 yes=w&&w->task==p&&w->lock==&k->backend.rwbase.rtmutex;
 raw_spin_unlock_irqrestore(&p->pi_lock,f);return yes;
#else
 return arch_spin_is_locked(&k->backend.raw_lock.wait_lock) && 
  (atomic_read(&k->backend.raw_lock.cnts)&_QW_LOCKED);
#endif
}
static void fifo(int n){
 u64 t,stamp;int pe,cl,hs,on,rq,basic;
 init_completion(&done_h);init_completion(&done_l);hm=n%2;held=go=0;req_ns=0;
 l=spawn(low,NULL,1,0,"p63typed/L");h=spawn(high,NULL,2,80,"p63typed/H");
 wake_up_process(l);idle_until(&held);wake_up_process(h);
 t=ktime_get_ns();
 do {if(smp_load_acquire(&req_ns)&&queued(&subject,h)&&READ_ONCE(l->prio)==(PI?19:120))break;
  BUG_ON(ktime_get_ns()-t>LIMIT);usleep_range(40,90);
 }while(1);
 pe=READ_ONCE(l->prio);basic=READ_ONCE(l->normal_prio);cl=cls(l);
 hs=READ_ONCE(h->__state);on=READ_ONCE(h->on_cpu);rq=READ_ONCE(h->on_rq);
 stamp=ktime_get_ns();smp_store_release(&go,1);done(&done_h);done(&done_l);
 BUG_ON(kthread_stop_put(h));BUG_ON(kthread_stop_put(l));
 pr_info("P63T_FIFO trial=%d pi=%d read=%d lock=%px backend=%px L=%d H=%d base=%d before=%d eff=%d class=%d after=%d held=%llu req=%llu witness=%llu unlock=%llu rel=%llu acq=%llu hs=%d oncpu=%d onrq=%d\n",n,PI,hm,&subject,backend(&subject),lo_id,hi_id,basic,lp0,pe,cl,lp1,held_ns,req_ns,stamp,unlock_ns,rel_ns,acq_ns,hs,on,rq);
}
static int rd(void *arg){
 int i=(long)arg;proj63_thread_read_lock(&multi);smp_store_release(&rready[i],1);busy_until(&rpermit[i]);proj63_thread_read_unlock(&multi);smp_store_release(&rdone[i],1);return 0;
}
static int drain(void *arg){
 smp_store_release(&req_ns,ktime_get_ns());proj63_thread_write_lock(&multi);
 smp_store_release(&entered,1);proj63_thread_write_unlock(&multi);complete(&done_h);return 0;
}
static void shared_readers(void){
 int i,ids[2],e0,e1,wid;u64 t,both,one;bool ready;
 init_completion(&done_h);entered=0;req_ns=0;
 for(i=0;i<2;i++){rready[i]=rpermit[i]=rdone[i]=0;rs[i]=spawn(rd,(void *)(long)i,1+i,0,i?"p63typed/R1":"p63typed/R0");ids[i]=rs[i]->pid;wake_up_process(rs[i]);idle_until(&rready[i]);}
 h=spawn(drain,NULL,3,80,"p63typed/drain");wid=h->pid;wake_up_process(h);t=ktime_get_ns();
 do {
#ifdef CONFIG_PROJ63_RWLOCK_PI
  ready=smp_load_acquire(&req_ns)&&rt_mutex_owner(&multi.backend.rwbase.rtmutex)==h&&atomic_read(&multi.backend.rwbase.readers)==2&&!READ_ONCE(h->on_rq)&&!READ_ONCE(h->on_cpu);
#else
  ready=smp_load_acquire(&req_ns)&&arch_spin_is_locked(&multi.backend.raw_lock.wait_lock)&&(atomic_read(&multi.backend.raw_lock.cnts)&_QW_WAITING);
#endif
  if(ready)break;BUG_ON(ktime_get_ns()-t>LIMIT);usleep_range(50,110);
 }while(1);
 both=ktime_get_ns();e0=READ_ONCE(rs[0]->prio);e1=READ_ONCE(rs[1]->prio);BUG_ON(entered||e0!=120||e1!=120);
 smp_store_release(&rpermit[0],1);idle_until(&rdone[0]);BUG_ON(entered);
 one=ktime_get_ns();smp_store_release(&rpermit[1],1);done(&done_h);idle_until(&rdone[1]);
 for(i=0;i<2;i++)BUG_ON(kthread_stop_put(rs[i]));BUG_ON(kthread_stop_put(h));
 pr_info("P63T_SHARED pi=%d lock=%px backend=%px R0=%d R1=%d H=%d e0=%d e1=%d req=%llu both=%llu one=%llu entered=%d\n",PI,&multi,backend(&multi),ids[0],ids[1],wid,e0,e1,req_ns,both,one,entered);
}
static void hard_cb(void *unused){
 hard=!!in_hardirq();disabled=irqs_disabled();
 read_lock(&raw);hard_try=write_trylock(&raw);BUG_ON(hard_try);read_unlock(&raw);
 write_lock(&raw);raw_value=67;write_unlock(&raw);
}
static void soft_cb(struct timer_list *timer){
 soft=!!in_serving_softirq();write_lock_bh(&raw);soft_try=read_trylock(&raw);BUG_ON(soft_try||raw_value!=67);raw_value++;write_unlock_bh(&raw);complete(&tdone);
}
static int run(const char *v,const struct kernel_param *kp){
 int i;if(!sysfs_streq(v,"1")||xchg(&started,1))return -EINVAL;
 if(raw_smp_processor_id()!=0||!cpu_online(5))return -ENODEV;
 proj63_thread_rwlock_init(&subject);proj63_thread_rwlock_init(&multi);
 for(i=0;i<6;i++)fifo(i);shared_readers();
 BUG_ON(smp_call_function_single(4,hard_cb,NULL,1));timer_setup(&timer,soft_cb,0);mod_timer(&timer,jiffies+1);done(&tdone);timer_delete_sync(&timer);
 BUG_ON(!hard||!disabled||!soft||raw_value!=68);
 pr_info("P63T_IRQ lock=%px hard=%d disabled=%d hard_try=%d soft=%d soft_try=%d value=%d\n",&raw,hard,disabled,hard_try,soft,soft_try,raw_value);pr_info("P63T_DONE trials=6\n");return 0;
}
static const struct kernel_param_ops ops={.set=run};
module_param_cb(run,&ops,NULL,0200);
