/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/sched/cputime.h>
/* Attached only to the benchmark kernel's existing test parameter fixture. */
static DEFINE_MUTEX(solo_lock);

static int route_solo(const char *value, const struct kernel_param *kp)
{
	const unsigned int operations = 32768;
	unsigned int i, batch;
	u64 start, wall, cpu_start, cpu;

	if (!sysfs_streq(value, "1"))
		return -EINVAL;
	for (batch = 0; batch < 6; batch++) {
		cpu_start = task_sched_runtime(current);
		start = ktime_get_ns();
		for (i = 0; i < operations; i++) {
			mutex_lock(&solo_lock);
			barrier();
			mutex_unlock(&solo_lock);
		}
		wall = ktime_get_ns() - start;
		cpu = task_sched_runtime(current) - cpu_start;
		pr_info("P63SOLO batch=%u lock=%px ops=%u wall_ns=%llu cpu_ns=%llu class=%d locked=%d\n",
			batch, &solo_lock, operations, wall, cpu, read_class(current),
			mutex_is_locked(&solo_lock));
	}
	return 0;
}

static const struct kernel_param_ops route_solo_ops = { .set = route_solo };
module_param_cb(solo, &route_solo_ops, NULL, 0200);
