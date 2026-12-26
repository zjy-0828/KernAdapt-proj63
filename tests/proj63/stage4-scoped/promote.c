// SPDX-License-Identifier: GPL-2.0
/* Same sole token is alternately released uncontended, concurrently
 * promoted to a shared list and donated to by an actual FIFO waiter.
 */
static struct ka_spin promo;
static struct completion pr_go, pr_done, pr_exit;
static int pr_seq, pr_count;
static atomic_t pr_inside = ATOMIC_INIT(0);
static atomic_t pr_try = ATOMIC_INIT(0);
static atomic_t pr_reads = ATOMIC_INIT(0);
#define PR_N 12000
static int promote_worker(void *ignored)
{
	struct ka_token tok = {};
	int i;

	sched_set_fifo(current);
	for (i = 0; i < PR_N; i++) {
		bool write = i % 4 != 2;
		int pc = preempt_count();

		wait_for_completion(&pr_go);
		BUG_ON(pr_seq != i);
		if (i % 4 == 0) {
			BUG_ON(ka_spin_take(&promo, &tok, true, true) != -EBUSY);
			BUG_ON(tok.task || tok.lock || tok.src.key);
			BUG_ON(pc != preempt_count() || irqs_disabled());
			atomic_set_release(&pr_try, 1);
		}
		BUG_ON(ka_spin_take(&promo, &tok, write, false));
		BUG_ON(preemptible() || irqs_disabled());
		if (write) {
			BUG_ON(atomic_cmpxchg(&pr_inside, 0, 100) != 0);
			pr_count++;
			atomic_set(&pr_inside, 0);
		} else {
			BUG_ON(atomic_inc_return(&pr_inside) != 2);
			atomic_dec(&pr_inside);
			atomic_set_release(&pr_reads, 1);
		}
		ka_spin_drop(&promo, &tok);
		BUG_ON(tok.task || tok.lock || pc != preempt_count() || irqs_disabled());
		complete(&pr_done);
	}
	complete(&pr_exit);
	return 0;
}

static int __init promote_test(void)
{
	struct ka_token tok = {};
	struct task_struct *p;
	int i;

	if (test4 != 13)
		return 0;
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	init_completion(&pr_go);
	init_completion(&pr_done);
	init_completion(&pr_exit);
	ka_spin_init(&promo);
	p = kthread_create(promote_worker, NULL, "promote3");
	BUG_ON(IS_ERR(p));
	kthread_bind(p, 1);
	wake_up_process(p);
	for (i = 0; i < PR_N; i++) {
		unsigned long end = jiffies + 2 * HZ;
		int pc = preempt_count();

		pr_seq = i;
		atomic_set(&pr_try, 0);
		atomic_set(&pr_reads, 0);
		BUG_ON(ka_spin_take(&promo, &tok, i % 4 == 1, true));
		BUG_ON(READ_ONCE(promo.solo) != &tok || preemptible() || irqs_disabled());
		BUG_ON(atomic_inc_return(&pr_inside) != 1);
		complete(&pr_go);
		if (i % 4 == 0 || i % 4 == 1) {
			while ((i % 4 == 0 && !atomic_read_acquire(&pr_try)) ||
			       READ_ONCE(current->prio) != 49) {
				BUG_ON(time_after(jiffies, end));
				cpu_relax();
			}
		} else if (i % 4 == 2) {
			while (!atomic_read_acquire(&pr_reads)) {
				BUG_ON(time_after(jiffies, end));
				cpu_relax();
			}
		} else {
			int j;
			for (j = 0; j < (i & 63); j++)
				cpu_relax();
		}
		BUG_ON(atomic_dec_return(&pr_inside));
		ka_spin_drop(&promo, &tok);
		BUG_ON(preempt_count() != pc || irqs_disabled() || current->prio != 120);
		expect_event(&pr_done);
		BUG_ON(promo.solo || promo.updating || !list_empty(&promo.owners) ||
		       !list_empty(&promo.queue) || tok.src.key);
	}
	expect_event(&pr_exit);
	BUG_ON(pr_count != 3 * PR_N / 4);
	pr_info("PROMOTE PASS rounds=%d writes=%d\n", PR_N, pr_count);
	return 0;
}
late_initcall(promote_test);
