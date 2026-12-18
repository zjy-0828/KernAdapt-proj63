/* SPDX-License-Identifier: GPL-2.0 */
/* Codex-assisted proj63 experimental instrumentation for the original LockCoop.
 * Loaded only in an isolated test guest with public, allow-listed test objects. */
#ifndef LOCKCOOP_KA_H
#define LOCKCOOP_KA_H
enum ka_error_site {
	KA_OWNER_MAP, KA_ORIG_MAP, KA_SWITCH_BUF, KA_INJECTED, KA_PROVEN_MAP,
	KA_REBIND_BUF, KA_REBIND_MAP, KA_WRITE_EDGE, KA_WRITE_RT, KA_WRITE_DELTA,
	KA_PLACE_MISSING, KA_PLACE_PRIO, KA_PLACE_CPU, KA_RESTORE_ERR, KA_ERROR_SITES,
};
enum ka_id {
	KA_ORIGINAL = 1, KA_BRIDGE, KA_NO_SOURCE, KA_BAD_EDGE, KA_RESET, KA_RELEASE,
	KA_OFF, KA_DENY, KA_OFFER, KA_WRITE, KA_REJECT, KA_NEST_OFF, KA_NEST_STALE,
	KA_NEST_MASK, KA_NEST_PLAN, KA_NEST_DSQ, KA_NEST_DEFAULT, KA_NEST_REJECT,
	KA_URGENT, KA_VTIME, KA_KICK, KA_DISPATCH, KA_HELPER, KA_LONG, KA_NO_CAP,
	KA_PROOF_ERR, KA_CHARGE, KA_MISSED, KA_DUP, KA_SLOW, KA_REBIND,
	KA_CANCEL, KA_RESTORE, KA_RETRY_RT, KA_FINAL,
};
struct ka_ticket {
	unsigned long long lock, epoch, wbirth;
	unsigned int waiter;
};
struct ka_event {
	unsigned long long ns, lock, backend, obirth, wbirth, before, after, mask, epoch, tentative;
	unsigned int action, site, owner, waiter;
	int cpu, anchor, selected, prio, normal, detail;
};
struct ka_reader_stamp {
	unsigned long long owner_birth[2], writer_birth;
	unsigned int owner[2], writer;
};
struct ka_peer_event {
	unsigned long long ns, end, epoch, sem, primary_guard, peer_guard;
	unsigned long long primary_birth, peer_birth, writer_birth, before, after, tokens, load_birth;
	unsigned int load_tid;
	unsigned int primary, peer, writer, cpu, queued, action, peer_prio, primary_prio;
};
#endif
