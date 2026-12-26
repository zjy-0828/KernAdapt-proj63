// SPDX-License-Identifier: GPL-2.0
/* Deterministic cancellation vs last reader. Controller owns the object
 * until both unlock and signal delivery have been acknowledged.
 */
static DECLARE_COMPLETION(request2);
static DECLARE_COMPLETION(response2);
static DECLARE_COMPLETION(signalled2);
static DECLARE_COMPLETION(reset2);
static DECLARE_COMPLETION(quit2);
static int rc2, cycles2 = 100000;
static bool stop2;
static int __init set_cycles(char *s)
{
	return !kstrtoint(s, 0, &cycles2);
}
__setup("cycles2=", set_cycles);

static int collide(void *arg)
{
	allow_signal(SIGKILL);
	sched_set_fifo(current);
	for (;;) {
		wait_for_completion(&request2);
		if (stop2)
			break;
		rc2 = ka_write(&group4, true);
		if (!rc2)
			ka_write_end(&group4);
		else
			BUG_ON(rc2 != -EINTR);
		complete(&response2);
		wait_for_completion(&signalled2);
		flush_signals(current);
		complete(&reset2);
	}
	complete(&quit2);
	return 0;
}

static int __init race2(void)
{
	struct task_struct *w;
	struct ka_reader token = {}, spare = {};
	int cancel = 0, win = 0, lose = 0, down = 0;
	u32 rng = 0x63ba2026;
	int i;

	if (test4 != 9)
		return 0;
	BUG_ON(cycles2 < 1 || cycles2 > 1000000);
	BUG_ON(set_cpus_allowed_ptr(current, cpumask_of(0)));
	w = kthread_create(collide, NULL, "r2-cancel");
	BUG_ON(IS_ERR(w));
	kthread_bind(w, 1);
	wake_up_process(w);
	for (i = 0; i < cycles2; i++) {
		unsigned long expiry = jiffies + 2 * HZ;
		int j;

		rng ^= rng << 13;
		rng ^= rng >> 17;
		rng ^= rng << 5;
		ka_group_init(&group4);
		if (rng & 4) {
			BUG_ON(!ka_try_write(&group4));
			ka_downgrade(&group4, &token);
			down++;
		} else {
			BUG_ON(ka_read(&group4, &token, rng & 8));
		}
		complete(&request2);
		while (READ_ONCE(current->prio) != 49) {
			BUG_ON(time_after(jiffies, expiry));
			cpu_relax();
		}
		j = ka_read(&group4, &spare, true);
		BUG_ON((j != -EDEADLK && j != -EBUSY) || spare.task);
		for (j = rng % 32; j; j--)
			cpu_relax();
		if (rng & 1)
			BUG_ON(send_sig(SIGKILL, w, 1));
		if ((rng & 3) == 1) {
			expect_event(&response2);
			BUG_ON(rc2 != -EINTR || READ_ONCE(current->prio) != 120);
			cancel++;
		}
		ka_read_end(&group4, &token);
		if ((rng & 3) == 2)
			BUG_ON(send_sig(SIGKILL, w, 1));
		if ((rng & 3) != 1)
			expect_event(&response2);
		BUG_ON(!(rng & 3) && rc2);
		win += !rc2;
		lose += !!rc2;
		complete(&signalled2);
		expect_event(&reset2);
		BUG_ON(current->prio != 120 || token.task || token.group ||
		       token.src.key || !ka_try_write(&group4));
		ka_write_end(&group4);
		if ((i + 1) % 10000 == 0)
			pr_info("RACE progress=%d ok=%d intr=%d\n", i+1, win, lose);
	}
	stop2 = true;
	complete(&request2);
	expect_event(&quit2);
	pr_info("RACE PASS n=%d ok=%d intr=%d strict=%d downgrade=%d\n",
		cycles2, win, lose, cancel, down);
	return 0;
}
late_initcall(race2);
