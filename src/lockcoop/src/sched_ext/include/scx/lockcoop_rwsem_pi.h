/* SPDX-License-Identifier: GPL-2.0 */
#ifndef LOCKCOOP_RWSEM_PI_H
#define LOCKCOOP_RWSEM_PI_H
enum lc_rw_event_kind {
	LC_RW_WAIT = 1, LC_RW_DONATE, LC_RW_RESTORE, LC_RW_END, LC_RW_RETURN,
	LC_RW_SKIP_MATCH, LC_RW_SKIP_RT, LC_RW_SLICE, LC_RW_REPLACED,
	LC_RW_REJECT, LC_RW_RELEASE, LC_RW_UNOWNED
};
enum lc_rw_owner_role { LC_RW_ANONYMOUS, LC_RW_WRITER, LC_RW_SLOT0, LC_RW_SLOT1 };
struct lc_rw_event {
	unsigned long long ns, sem, backend, before, after;
	unsigned int kind, site, owner, waiter, donor, role, mode;
	int result;
};
#endif
