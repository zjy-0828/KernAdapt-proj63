// SPDX-License-Identifier: GPL-2.0-only
/* AI-assisted isolated UDF guest only. Included by ka_diag.c. */
#include <linux/delay.h>
#include <linux/kthread.h>
#include <linux/completion.h>
#include <linux/sched/task.h>
#include <linux/proj63_thread_rwlock_reader_ops.h>
#include <uapi/linux/sched/types.h>

#define KA_VERIFY(c) do { if (!(c)) panic("KA_OPS FAIL line=%d %s", __LINE__, #c); } while (0)
struct ka_ops {
	struct proj63_thread_rwlock_reader *lock;
	struct completion held, done, attempt;
	bool write, leave;
	int rc;
};

static int ka_ops_hold(void *arg)
{
	struct ka_ops *o = arg;
	unsigned long stop = jiffies + 5 * HZ;
	unsigned int pc = preempt_count();

	KA_VERIFY(current->prio == 89);
	if (o->write)
		proj63_thread_reader_write_lock(o->lock);
	else
		proj63_thread_reader_read_lock(o->lock);
	complete(&o->held);
	while (!smp_load_acquire(&o->leave)) {
		KA_VERIFY(time_before(jiffies, stop));
		cpu_relax();
	}
	if (o->write)
		proj63_thread_reader_write_unlock(o->lock);
	else
		proj63_thread_reader_read_unlock(o->lock);
	KA_VERIFY(current->prio == 89 && preempt_count() == pc);
	return 0;
}

static int ka_ops_request(void *arg)
{
	struct ka_ops *o = arg;
	unsigned int pc = preempt_count();

	allow_signal(SIGKILL);
	KA_VERIFY(current->prio == 19);
	if (o->write)
		KA_VERIFY(!proj63_thread_reader_read_trylock(o->lock));
	KA_VERIFY(!proj63_thread_reader_write_trylock(o->lock));
	complete(&o->attempt);
	o->rc = proj63_thread_reader_write_lock_killable(o->lock);
	KA_VERIFY(o->rc == -EINTR && fatal_signal_pending(current));
	flush_signals(current);
	KA_VERIFY(!current->pi_blocked_on && current->prio == 19 && preempt_count() == pc);
	complete(&o->done);
	return 0;
}

static struct task_struct *ka_ops_spawn(struct ka_ops *o, int cpu)
{
	struct sched_param param = { .sched_priority = cpu == 1 ? 10 : 80 };
	struct task_struct *p;

	p = kthread_create(cpu == 1 ? ka_ops_hold : ka_ops_request, o, "ka_ops/%d", cpu);
	KA_VERIFY(!IS_ERR(p));
	get_task_struct(p);
	kthread_bind(p, cpu);
	KA_VERIFY(!sched_setscheduler_nocheck(p, SCHED_FIFO, &param));
	wake_up_process(p);
	return p;
}

static int ka_ops_test(struct udf_sb_info *sbi)
{
	struct proj63_thread_rwlock_reader *lock = &sbi->s_cred_lock;
	int i;

	for (i = 0; i < 2; i++) {
		struct ka_ops o = { .lock = lock, .write = !!i };
		struct task_struct *lo, *hi;
		unsigned long stop;
		int boosted, lpid, hpid;
		u64 t0, ns;
#ifdef KA12_READER
		struct rt_mutex_base *gate = &lock->backend.rwbase.rtmutex;
		struct rt_mutex_base *edge = i ? gate : &lock->bank.slots[0].guard;
		struct ka12_wait wait = {};
#endif

		KA_VERIFY(clean(sbi));
		init_completion(&o.held);
		init_completion(&o.done);
		init_completion(&o.attempt);
		lo = ka_ops_spawn(&o, 1);
		KA_VERIFY(wait_for_completion_timeout(&o.held, 5 * HZ));
		hi = ka_ops_spawn(&o, 2);
		KA_VERIFY(wait_for_completion_timeout(&o.attempt, 5 * HZ));
		lpid = task_pid_nr(lo);
		hpid = task_pid_nr(hi);
		stop = jiffies + 5 * HZ;
		for (;;) {
#ifdef KA12_READER
			if (pi_edge(edge, lo, hi, &wait) &&
			    rt_mutex_owner(gate) == (i ? lo : hi))
				break;
#else
			if (READ_ONCE(hi->__state) == TASK_KILLABLE &&
			    !READ_ONCE(hi->on_cpu) && !READ_ONCE(hi->pi_blocked_on))
				break;
#endif
			KA_VERIFY(time_before(jiffies, stop));
			usleep_range(15, 35);
		}
		boosted = READ_ONCE(lo->prio);
		KA_VERIFY(boosted == (IS_ENABLED(CONFIG_PROJ63_RWLOCK_READER_PI) ? 19 : 89));
		t0 = ktime_get_ns();
		KA_VERIFY(!send_sig(SIGKILL, hi, 1));
		KA_VERIFY(wait_for_completion_timeout(&o.done, 5 * HZ));
		ns = ktime_get_ns() - t0;
		KA_VERIFY(o.rc == -EINTR && READ_ONCE(lo->prio) == 89);
		KA_VERIFY(!proj63_thread_reader_write_trylock(lock));
		smp_store_release(&o.leave, true);
		KA_VERIFY(!kthread_stop_put(hi));
		KA_VERIFY(!kthread_stop_put(lo));
		KA_VERIFY(clean(sbi));
		KA_VERIFY(proj63_thread_reader_read_trylock(lock));
#ifdef KA12_READER
		KA_VERIFY(!lock->bank.slots[0].task && !lock->bank.slots[1].task);
#endif
		proj63_thread_reader_read_unlock(lock);
		KA_VERIFY(proj63_thread_reader_write_trylock(lock));
		proj63_thread_reader_write_unlock(lock);
		KA_VERIFY(!proj63_thread_reader_write_lock_killable(lock));
		proj63_thread_reader_write_unlock(lock);
		KA_VERIFY(clean(sbi) && debug_locks);
		pr_info("KA_OPS lock=%px write=%d holder=%d waiter=%d prio=89,%d,89 rc=%d ns=%llu retry=1 clean=1\n",
			lock, i, lpid, hpid, boosted, o.rc, ns);
	}
	return 0;
}
