/* SPDX-License-Identifier: GPL-2.0 */
/* Test-only built-in. Each sysfs write acquires one private ordinary mutex.
 * The outer sysfs parameter lock serializes concurrent invocations.
 */
#include <linux/ktime.h>
#include <linux/moduleparam.h>
#include <linux/mutex.h>
#include <linux/printk.h>

static DEFINE_MUTEX(bench_mutex);

static int measure(const char *value, const struct kernel_param *kp)
{
	unsigned int count, n;
	u64 begin, end;

	if (kstrtouint(value, 10, &count) || !count || count > 1000000)
		return -EINVAL;
	begin = ktime_get_ns();
	for (n = 0; n < count; ++n) {
		mutex_lock(&bench_mutex);
		mutex_unlock(&bench_mutex);
	}
	end = ktime_get_ns();
	pr_info("P63FAST lock=%px pairs=%u elapsed_ns=%llu\n",
		&bench_mutex, count, end - begin);
	return 0;
}

static const struct kernel_param_ops measure_ops = { .set = measure };
module_param_cb(run, &measure_ops, NULL, 0200);
