/* SPDX-License-Identifier: GPL-2.0 */
/* Codex-assisted lab switches. The normal build has no extra programs/maps.
 * Keep the base accounting and original pressure tables in every K arm. */
#include <scx/lockcoop_ka.h>
#ifdef LOCKCOOP_KA_LAB
const volatile bool ka_lab, ka_do_slice, ka_do_nest, ka_bridge;
const volatile bool ka_urgent, ka_vtime, ka_kick, ka_dispatch, ka_helper;
const volatile u32 ka_fault;
const volatile u64 ka_a, ka_b;
u64 ka_counts[KA_FINAL], ka_total_ns, ka_debited_ns, ka_restored_ns, ka_epoch_a, ka_epoch_b;
static __always_inline bool ka_object(u64 lock)
{
	return !ka_lab || (lock && (lock == ka_a || lock == ka_b));
}
static __always_inline void ka_count(u32 what)
{
	if (ka_lab && what < KA_FINAL)
		__sync_fetch_and_add(&ka_counts[what], 1);
}
u64 ka_integrity[KA_ERROR_SITES];
static __always_inline void ka_error(u32 why)
{
	if (why < KA_ERROR_SITES)
		__sync_fetch_and_add(&ka_integrity[why], 1);
	ka_count(KA_PROOF_ERR);
}
#else
#define ka_lab false
#define ka_do_slice true
#define ka_do_nest true
#define ka_urgent true
#define ka_vtime true
#define ka_kick true
#define ka_dispatch true
#define ka_helper true
#define ka_object(x) true
#define ka_count(x) ((void)0)
#endif
