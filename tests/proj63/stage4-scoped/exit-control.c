// SPDX-License-Identifier: GPL-2.0
#include <linux/kthread.h>
#include <linux/completion.h>
#include <linux/init.h>
static DECLARE_COMPLETION(depart);
static DECLARE_COMPLETION(done);
static int leave(void *unused)
{
	wait_for_completion(&depart);
	kthread_complete_and_exit(&done, 0);
}
static int __init run_control(void)
{
	int i, j;
	for (i = 0; i < 400; i++) {
		for (j = 0; j < 32; j++)
			BUG_ON(IS_ERR(kthread_run(leave, NULL, "exit-control")));
		complete_all(&depart);
		for (j = 0; j < 32; j++)
			wait_for_completion(&done);
		reinit_completion(&depart);
	}
	pr_info("EXIT_CONTROL 12800\n");
	return 0;
}
late_initcall(run_control);
