/* SPDX-License-Identifier: GPL-2.0 */
#ifndef LOCKCOOP_MUTEX_PI_EVENT_H
#define LOCKCOOP_MUTEX_PI_EVENT_H

enum lc_pi_event_kind {
	LC_PI_WAIT = 1, LC_PI_DONATE, LC_PI_RESTORE, LC_PI_END, LC_PI_GOT,
	LC_PI_SKIP_MATCH, LC_PI_SKIP_RT_CLASS, LC_PI_SLICE, LC_PI_REPLACED,
	LC_PI_REJECT, LC_PI_RELEASE, LC_PI_HANDOFF, LC_PI_INTERRUPT_RETURN,
	LC_PI_PRESSURE_SOURCE, LC_PI_PRESSURE_SAMPLE
};
enum lc_pi_site {
	LC_PI_EVENT, LC_PI_RUNNING, LC_PI_ENQUEUE, LC_PI_DISPATCH, LC_PI_TICK
};
struct lc_pi_event {
	unsigned long long ns, lock, backend, before, after;
	unsigned int kind, site, owner, waiter, donor;
	int result;
};

#endif
