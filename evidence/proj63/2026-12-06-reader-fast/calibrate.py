"""Build-only ablation. The private semaphore is touched by one task only."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
rw=root/'kernel/locking/rwsem.c'
s=rw.read_text()
def once(text,old,new):
    if text.count(old)!=1: raise ValueError(old)
    return text.replace(old,new)
a='static void proj63_reader_acquired(struct rw_semaphore *sem)\n{'
s=once(s,a,'''/* Private one-task calibration fixture toggles these while quiescent. */
extern struct rw_semaphore *p63_no_guard, *p63_old_lock;
'''+a)
s=once(s,'if (READ_ONCE(s->task) || !__rt_mutex_trylock(&s->guard))','if (READ_ONCE(s->task) || (READ_ONCE(p63_no_guard) != sem && !__rt_mutex_trylock(&s->guard)))')
s=once(s,'		s->depth = 1;\n		WRITE_ONCE(s->task, current);','''		if (READ_ONCE(p63_old_lock) == sem) {
			unsigned long flags;
			raw_spin_lock_irqsave(&sem->rwbase.rtmutex.wait_lock, flags);
			BUG_ON(atomic_read(&sem->rwbase.readers) >= 0);
			s->depth = 1;
			WRITE_ONCE(s->task, current);
			raw_spin_unlock_irqrestore(&sem->rwbase.rtmutex.wait_lock, flags);
		} else {
			s->depth = 1;
			WRITE_ONCE(s->task, current);
		}''')
s=once(s,'		if (likely(rt_mutex_cmpxchg_release(&s->guard, current, NULL)))','		if (READ_ONCE(p63_no_guard) == sem || likely(rt_mutex_cmpxchg_release(&s->guard, current, NULL)))')
rw.write_text(s)
p=root/'kernel/locking/proj63_reader_perf.c'
s=p.read_text()
a=s.index('static int controller(void *arg)');b=s.index('/* PID 1',a)
s=s[:a]+'''/* CPU3 alone owns this isolated semaphore for the lifetime of this test.
 * No writer, concurrent reader, or transferred read ever uses it.
 */
struct rw_semaphore *p63_no_guard, *p63_old_lock;
static struct rw_semaphore isolated;
static struct proj63_rwsem_reader_bank bank;
static struct chunk cost[48][4];
static const int order[][4] = { {0,1,3,2}, {1,2,0,3}, {2,3,1,0}, {3,0,2,1} };

static int cost_reader(void *arg)
{
	struct role *r = arg;
	int block, pos, mode, repeat, n;

	check_role(r);
	for (block = 0; block < 48; block++) {
		for (pos = 0; pos < 4; pos++) {
			struct chunk *s;

			mode = order[block % 4][pos];
			s = &cost[block][mode];
			if (mode)
				init_rwsem_reader_pi(&isolated, &bank);
			else
				init_rwsem(&isolated);
			WRITE_ONCE(p63_no_guard, mode == 1 ? &isolated : NULL);
			WRITE_ONCE(p63_old_lock, mode == 3 ? &isolated : NULL);
			for (repeat = 0; repeat < 2; repeat++) {
				u32 sum = 0;
				s->start = ktime_get_ns();
				for (n = 0; n < OPS; n++) {
					down_read(&isolated);
					sum += work(n, 16);
					up_read(&isolated);
				}
				s->end = ktime_get_ns();
				s->sum = sum;
			}
			BUG_ON(rwsem_is_locked(&isolated));
		}
	}
	WRITE_ONCE(p63_no_guard, NULL);
	WRITE_ONCE(p63_old_lock, NULL);
	complete(&r->done);
	return 0;
}

static int controller(void *arg)
{
	int block, pos;

	check_role(arg);
	launch(&high, 0, 3, 80, cost_reader);
	wait_for_completion(&high.done);
	for (block = 0; block < 48; block++)
		for (pos = 0; pos < 4; pos++) {
			int mode = order[block % 4][pos];
			struct chunk *s = &cost[block][mode];
			pr_info("P63CAL %d %d %d %llu %llu %d %u\\n", block, pos, mode,
				s->start, s->end, OPS, s->sum);
		}
	pr_info("P63AP_DONE\\n");
	complete(&all_done);
	return 0;
}

'''+s[b:];p.write_text(s)
