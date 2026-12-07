// SPDX-License-Identifier: GPL-2.0-only
/* The include contains the original actors, all seven cases and their snapshots. */
#include <linux/moduleparam.h>
#include "proj63_original_mutex_fixture.inc"

static atomic_t measured = ATOMIC_INIT(0);

static int run_original_fixture(void)
{
	if (atomic_xchg(&measured, 1))
		return -EALREADY;

	/* Bind the untouched fixture's public lock IDs to the trace addresses.
	 * This is a private test guest and %px is required for the join.
	 */
	pr_info("P63IC_ADDR single=%px chain_a=%px chain_b=%px ns=%llu\n",
		&native_lock, &chain_a, &chain_b, ktime_get_ns());
	return proj63_measure();
}

static int run_after_attach(const char *value, const struct kernel_param *kp)
{
	if (!sysfs_streq(value, "1"))
		return -EINVAL;
	if (atomic_read(&measured))
		return -EALREADY;
	if (enabled)
		return -EBUSY;
	/* Same choices as the boot inputs proj63.lock=native proj63.chain=1. */
	enabled = true;
	use_rt = false;
	chain = true;
	retry_chain = true;
	return run_original_fixture();
}

static const struct kernel_param_ops trigger_ops = { .set = run_after_attach };
module_param_cb(run, &trigger_ops, NULL, 0200);

static int __init run_at_boot(void)
{
	return enabled ? run_original_fixture() : 0;
}
late_initcall(run_at_boot);
