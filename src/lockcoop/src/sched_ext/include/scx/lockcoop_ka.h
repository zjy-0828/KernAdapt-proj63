/* SPDX-License-Identifier: GPL-2.0 */
/* Codex-assisted proj63 experimental instrumentation for the original LockCoop.
 * Loaded only in an isolated test guest with public, allow-listed test objects. */
#ifndef LOCKCOOP_KA_H
#define LOCKCOOP_KA_H
enum ka_id {
	KA_ORIGINAL = 1, KA_BRIDGE, KA_NO_SOURCE, KA_BAD_EDGE, KA_RESET, KA_RELEASE,
	KA_OFF, KA_DENY, KA_OFFER, KA_WRITE, KA_REJECT, KA_NEST_OFF, KA_NEST_STALE,
	KA_NEST_MASK, KA_NEST_PLAN, KA_NEST_DSQ, KA_NEST_DEFAULT, KA_NEST_REJECT,
	KA_URGENT, KA_VTIME, KA_KICK, KA_DISPATCH, KA_HELPER, KA_LONG, KA_NO_CAP,
	KA_PROOF_ERR, KA_CHARGE, KA_MISSED, KA_DUP, KA_SLOW, KA_REBIND, KA_FINAL,
};
struct ka_event {
	unsigned long long ns, lock, backend, obirth, wbirth, before, after, mask, epoch;
	unsigned int action, site, owner, waiter;
	int cpu, anchor, selected, prio, normal, detail;
};
#endif
