// SPDX-License-Identifier: GPL-2.0-only
/* Codex-assisted. Dedicated sysfs entry and a one-shot fixture in the KVM guest.
 * The clock probe is compiled verbatim from latency16/bench.c by kernel.sh.
 */
#include "lab.h"

struct ka_config cfg;
DEFINE_MUTEX(ka_lock_a);
DEFINE_MUTEX(ka_lock_b);
static atomic_t started = ATOMIC_INIT(0);
#include "latency_clocks.inc"

void ka_clocks(int phase)
{
	clocks(phase);
}

static ssize_t objects_show(struct kobject *k, struct kobj_attribute *a, char *buf)
{
	return sysfs_emit(buf, "%px %px %px %px\n", &ka_lock_a, &ka_lock_b, &ka_sem, &ka_typed.backend);
}
static struct kobj_attribute objects_attr = __ATTR_RO(objects);

static ssize_t run_store(struct kobject *k, struct kobj_attribute *a,
			 const char *buf, size_t len)
{
	if (atomic_cmpxchg(&started, 0, 1) || num_online_cpus() != 6)
		return -EBUSY;
	if (sscanf(buf, "%u %u %u %u %u %u %u %u %u %u %u %u",
		   &cfg.kind, &cfg.n, &cfg.warm, &cfg.work, &cfg.bg, &cfg.mask,
		   &cfg.pause, &cfg.trylock, &cfg.reuse, &cfg.hot, &cfg.window, &cfg.flag) != 12 ||
	    !cfg.n || cfg.n > 1280 || cfg.warm > 256 || cfg.n + cfg.warm > KA_MAX ||
	    !cfg.work || cfg.work > 100000000 || cfg.bg > 100000000 ||
	    !cfg.mask || cfg.mask > 63 || cfg.pause > 1000 || cfg.hot > 16384 ||
	    cfg.window > 120 || cfg.trylock > 1 || cfg.reuse > 1)
		return -EINVAL;
	pr_info("KA_CONFIG kind=%u n=%u warm=%u work=%u bg=%u mask=%u pause=%u trylock=%u reuse=%u hot=%u window=%u flag=%u class=%u diag=%u\n",
		cfg.kind, cfg.n, cfg.warm, cfg.work, cfg.bg, cfg.mask, cfg.pause,
		cfg.trylock, cfg.reuse, cfg.hot, cfg.window, cfg.flag,
		ka_class(current), IS_ENABLED(KA_DIAG));
	if (cfg.kind >= 1 && cfg.kind <= 6)
		ka_mutex_run();
	else if (cfg.kind == 7)
		ka_stream_run();
	else if (cfg.kind == 8 || cfg.kind == 9)
		ka_reader_run();
	else
		return -EINVAL;
	pr_info("KA_FINISHED clean=1\n");
	return len;
}
static struct kobj_attribute run_attr = __ATTR_WO(run);

static int __init ka_lab_init(void)
{
	struct kobject *dir = kobject_create_and_add("ka_lab", kernel_kobj);
	int r;

	if (!dir)
		return -ENOMEM;
	r = sysfs_create_file(dir, &objects_attr.attr);
	return r ?: sysfs_create_file(dir, &run_attr.attr);
}
late_initcall(ka_lab_init);
