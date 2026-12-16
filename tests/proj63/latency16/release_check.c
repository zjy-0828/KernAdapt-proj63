// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt, AI-assisted. Disposable x86-64 SMP guest only, p63.release=1.
 * Call p63_release_probe(sem) immediately after the final registered
 * reader's successful guard cmpxchg_release, before returning to up_read.
 * Deliberately widen the gap for a remote writer. Not a latency sample.
 */
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/init.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/preempt.h>
#include <linux/rwsem.h>
#include <linux/sched.h>
#include <linux/sched/task.h>
#include <uapi/linux/sched/types.h>

#if !defined(CONFIG_PROJ63_RWSEM_READER_PI) || !defined(CONFIG_SMP) || \
    !defined(CONFIG_PREEMPTION) || defined(CONFIG_DEBUG_RT_MUTEXES)
#error "release_check needs preemptible SMP, reader PI and the guard fast path"
#endif

#define REL_ROUNDS 32
#define REL_ASSERT(x) do { if (!(x)) panic("P63REL FAIL round=%u line=%d %s", \
					   READ_ONCE(rel_round), __LINE__, #x); } while (0)

enum rel_role { REL_L, REL_M, REL_H, REL_NR };
static const int rel_cpu[] = { 1, 1, 3 };
static const int rel_fifo[] = { 10, 40, 80 };
static struct rw_semaphore rel_sem;
static struct proj63_rwsem_reader_bank rel_bank;
static struct rel_actor {
	struct task_struct *task;
	struct completion ready, run, done;
} rel_actor[REL_NR];

static struct rel_sample {
	unsigned int probes, depth;
	unsigned long voluntary;
	u64 attempt, parked, m_start, m_end, got, returned;
	int m_count, l_prio;
} rel_samples[REL_ROUNDS];

static unsigned int rel_round;
static bool rel_enabled;

static int __init rel_select(char *arg)
{
	rel_enabled = !strcmp(arg, "1");
	return 1;
}
__setup("p63.release=", rel_select);

static void rel_wait(struct completion *c)
{
	REL_ASSERT(wait_for_completion_timeout(c, 5 * HZ));
}

static bool rel_unpublished(void)
{
	int j;

	for (j = 0; j < PROJ63_RWSEM_READER_SLOTS; ++j)
		if (READ_ONCE(rel_bank.slots[j].task) ||
		    rt_mutex_owner(&rel_bank.slots[j].guard))
			return false;
	return true;
}

void p63_release_probe(struct rw_semaphore *sem);
void p63_release_probe(struct rw_semaphore *sem)
{
	struct rel_sample *s;
	struct task_struct *h;
	u64 limit;

	if (sem != &rel_sem)
		return;
	s = &rel_samples[READ_ONCE(rel_round)];
	h = rel_actor[REL_H].task;
	REL_ASSERT(current == rel_actor[REL_L].task && !irqs_disabled());
	REL_ASSERT(++s->probes == 1 && rel_unpublished());
	REL_ASSERT(atomic_read(&sem->rwbase.readers) == READER_BIAS + 1);
	s->depth = preempt_count();

	/* CPU3 is independent. No wait_lock, IRQ masking or local handshake.
	 * H must have entered down_write, closed admission and switched out.
	 * Wait for its off-CPU publication, not just an attempted acquisition.
	 */
	limit = ktime_get_ns() + NSEC_PER_SEC;
	complete(&rel_actor[REL_H].run);
	while (!smp_load_acquire(&s->attempt) ||
	       atomic_read(&sem->rwbase.readers) != 1 ||
	       rt_mutex_owner(&sem->rwbase.rtmutex) != h ||
	       smp_load_acquire(&h->on_cpu) ||
	       READ_ONCE(h->nvcsw) == s->voluntary ||
	       !(READ_ONCE(h->__state) & TASK_UNINTERRUPTIBLE)) {
		REL_ASSERT(ktime_get_ns() < limit);
		cpu_relax();
	}
	s->parked = ktime_get_ns();
	REL_ASSERT(rel_unpublished() && READ_ONCE(current->prio) == 89);
	/* On the old path this wake can immediately preempt L. Never wait
	 * for M here: in the protected version it must not run yet.
	 */
	complete(&rel_actor[REL_M].run);
}

static void rel_medium(struct rel_sample *s)
{
	struct task_struct *l = rel_actor[REL_L].task;
	u64 start = ktime_get_ns();

	s->m_start = start;
	s->m_count = atomic_read(&rel_sem.rwbase.readers);
	s->l_prio = READ_ONCE(l->prio);
	REL_ASSERT(rel_unpublished() && s->l_prio == 89);
	if (!s->depth) {
		REL_ASSERT(s->m_count == 1);
		REL_ASSERT(rt_mutex_owner(&rel_sem.rwbase.rtmutex) == rel_actor[REL_H].task);
	} else {
		/* H might already own the gate exclusively, or have finished. */
		REL_ASSERT(!s->m_count || s->m_count == WRITER_BIAS ||
			   s->m_count == READER_BIAS);
	}
	while (ktime_get_ns() - start < 250000)
		cpu_relax();
	s->m_end = ktime_get_ns();
	if (!s->depth)
		REL_ASSERT(atomic_read(&rel_sem.rwbase.readers) == 1);
}

static int rel_worker(void *arg)
{
	int id = (long)arg;
	struct rel_actor *a = &rel_actor[id];
	unsigned int i;

	for (i = 0; i < REL_ROUNDS; ++i) {
		struct rel_sample *s = &rel_samples[i];

		complete(&a->ready);
		rel_wait(&a->run);
		REL_ASSERT(i == READ_ONCE(rel_round));
		REL_ASSERT(raw_smp_processor_id() == rel_cpu[id]);
		REL_ASSERT(current->normal_prio == 99 - rel_fifo[id]);
		switch (id) {
		case REL_L:
			down_read(&rel_sem);
			REL_ASSERT(READ_ONCE(rel_bank.slots[0].task) == current &&
				   rt_mutex_owner(&rel_bank.slots[0].guard) == current);
			REL_ASSERT(preemptible());
			up_read(&rel_sem);
			s->returned = ktime_get_ns();
			REL_ASSERT(preemptible());
			break;
		case REL_M:
			rel_medium(s);
			break;
		case REL_H:
			s->voluntary = current->nvcsw;
			smp_store_release(&s->attempt, ktime_get_ns());
			down_write(&rel_sem);
			s->got = ktime_get_ns();
			REL_ASSERT(atomic_read(&rel_sem.rwbase.readers) == WRITER_BIAS &&
				   rt_mutex_owner(&rel_sem.rwbase.rtmutex) == current);
			up_write(&rel_sem);
			break;
		}
		REL_ASSERT(READ_ONCE(current->prio) == current->normal_prio);
		complete(&a->done);
	}
	return 0;
}

static int __init rel_init(void)
{
	unsigned int i, j, exposed = 0;
	u64 max_wait = 0;

	if (!rel_enabled)
		return 0;
	REL_ASSERT(cpu_online(0) && cpu_online(1) && cpu_online(3));
	REL_ASSERT(!set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_rwsem_reader_pi(&rel_sem, &rel_bank);
	for (j = 0; j < REL_NR; ++j) {
		struct rel_actor *a = &rel_actor[j];
		struct sched_attr attr = { .size = sizeof(attr), .sched_policy = SCHED_FIFO,
					   .sched_priority = rel_fifo[j] };

		init_completion(&a->ready);
		init_completion(&a->run);
		init_completion(&a->done);
		a->task = kthread_create(rel_worker, (void *)(long)j, "p63rel/%u", j);
		REL_ASSERT(!IS_ERR(a->task));
		get_task_struct(a->task);
		kthread_bind(a->task, rel_cpu[j]);
		REL_ASSERT(!sched_setattr_nocheck(a->task, &attr));
		wake_up_process(a->task);
	}
	for (i = 0; i < REL_ROUNDS; ++i) {
		struct rel_sample *s = &rel_samples[i];

		WRITE_ONCE(rel_round, i);
		for (j = 0; j < REL_NR; ++j)
			rel_wait(&rel_actor[j].ready);
		complete(&rel_actor[REL_L].run);
		for (j = 0; j < REL_NR; ++j)
			rel_wait(&rel_actor[j].done);
		REL_ASSERT(s->probes == 1 && s->depth == rel_samples[0].depth);
		REL_ASSERT(s->attempt < s->parked && s->parked < s->m_start);
		REL_ASSERT(s->parked < s->got && s->m_start < s->m_end);
		REL_ASSERT(s->m_end < s->returned);
		REL_ASSERT(rel_unpublished() && !rwsem_is_locked(&rel_sem) &&
			   !rt_mutex_base_is_locked(&rel_sem.rwbase.rtmutex));
		if (!s->depth) {
			REL_ASSERT(s->m_end < s->got);
			exposed++;
		}
		max_wait = max(max_wait, s->got - s->attempt);
	}
	for (j = 0; j < REL_NR; ++j)
		REL_ASSERT(!kthread_stop_put(rel_actor[j].task));
	for (i = 0; i < REL_ROUNDS; ++i) {
		struct rel_sample *s = &rel_samples[i];

		pr_info("P63REL i=%u depth=%u M_count=%d L_prio=%d attempt=%llu parked=%llu M_start=%llu M_end=%llu got=%llu returned=%llu\n",
			i, s->depth, s->m_count, s->l_prio, s->attempt, s->parked,
			s->m_start, s->m_end, s->got, s->returned);
	}
	pr_info("P63REL PASS mode=%s rounds=%u parked=%u exposed=%u protected=%u max_wait_ns=%llu\n",
		rel_samples[0].depth ? "protected" : "exposed",
		REL_ROUNDS, REL_ROUNDS, exposed, REL_ROUNDS - exposed, max_wait);
	return 0;
}
late_initcall(rel_init);
