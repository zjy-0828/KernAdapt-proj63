/* SPDX-License-Identifier: GPL-2.0 */
/* Codex-assisted proj63 cooperation experiments, included by scx_lockcoop.c. */
#ifdef LOCKCOOP_KA_LAB
#include <scx/lockcoop_ka.h>
static const char *const ka_names[KA_FINAL] = {
	"none", "original", "bridge", "no_source", "bad_edge", "reset", "release",
	"off", "deny", "offer", "write", "reject", "nest_off", "nest_stale",
	"nest_mask", "nest_plan", "nest_dsq", "nest_default", "nest_reject",
	"urgent", "vtime", "kick", "dispatch", "helper", "longcs", "no_cap",
	"proof_err", "charge", "missed", "duplicate", "slow", "rebind", "cancel", "restore", "retry_rt",
};
static int ka_print_peer(const struct ka_peer_event *e)
{
	printf("KA_PEER ns=%llu end=%llu epoch=%llu sem=%llx primary_guard=%llx peer_guard=%llx "
	       "primary=%u primary_birth=%llu peer=%u peer_birth=%llu writer=%u writer_birth=%llu "
	       "before=%llu after=%llu tokens=%llu cpu=%u queued=%u action=%u peer_prio=%u primary_prio=%u load_tid=%u load_birth=%llu\n",
	       e->ns, e->end, e->epoch, e->sem, e->primary_guard, e->peer_guard, e->primary,
	       e->primary_birth, e->peer, e->peer_birth, e->writer, e->writer_birth, e->before,
	       e->after, e->tokens, e->cpu, e->queued, e->action, e->peer_prio, e->primary_prio, e->load_tid, e->load_birth);
	return 0;
}
static int ka_event_print(const struct ka_event *e)
{
	if (!e->action || e->action >= KA_FINAL)
		return -EINVAL;
	printf("KA_EVENT ns=%llu action=%s site=%u lock=%llx backend=%llx epoch=%llu "
	       "owner=%u obirth=%llu waiter=%u wbirth=%llu before=%llu after=%llu "
	       "cpu=%d anchor=%d mask=%llu selected=%d prio=%d normal=%d detail=%d tentative=%llu\n",
	       e->ns, ka_names[e->action], e->site, e->lock, e->backend, e->epoch,
	       e->owner, e->obirth, e->waiter, e->wbirth, e->before, e->after, e->cpu,
	       e->anchor, e->mask, e->selected, e->prio, e->normal, e->detail, e->tentative);
	return 0;
}
static unsigned long long ka_arg(const char *name, int base)
{
	const char *s = getenv(name);
	char *end = NULL;
	unsigned long long val;

	if (!s || !*s || *s == '-')
		SCX_BUG("Missing lab argument %s", name);
	errno = 0;
	val = strtoull(s, &end, base);
	if (*end || errno)
		SCX_BUG("Invalid lab argument %s", name);
	return val;
}
static void ka_configure(struct LOCKCOOP_SKEL *skel, bool hooks)
{
	const char *mode = getenv("LOCKCOOP_KA");
	typeof(skel->rodata) r = skel->rodata;
	bool active = mode != NULL;
	bool reader = active && getenv("LOCKCOOP_KA_READER");
	bpf_program__set_autoload(skel->progs.ka_enrol, reader);
	bpf_program__set_autoload(skel->progs.ka_open_writer, reader);
	bpf_program__set_autoload(skel->progs.ka_close_reader, reader);
	bpf_program__set_autoload(skel->progs.ka_close_writer, reader);

	bpf_program__set_autoload(skel->progs.ka_recheck, active);
	bpf_program__set_autoload(skel->progs.ka_slow, active);
	bpf_program__set_autoload(skel->progs.ka_block, active);
	bpf_program__set_autoload(skel->progs.ka_reset, active);
	if (!active)
		return;
	if (!hooks || mode[0] != 'K' || mode[1] < '1' || mode[1] > '5' || mode[2] ||
	    !r->boost_enabled || !r->nest_enabled || r->sensor_only_mode || r->fifo_sched ||
	    !r->mutex_pi_enabled || r->pi_helper_enabled || r->pi_helper_v2 ||
	    r->boost_profile != BOOST_PROFILE_BOUNDED || r->boost_allow_inf ||
	    !r->boost_grant_ns || r->boost_grant_ns > 4000000 ||
	    !r->boost_cap_ns || r->boost_cap_ns > 4000000 ||
	    !(r->boost_task_budget_pct && r->boost_task_budget_pct <= 20) ||
	    !(r->boost_lock_budget_pct && r->boost_lock_budget_pct <= 40) ||
	    !(r->boost_cgroup_budget_pct && r->boost_cgroup_budget_pct <= 40) ||
	    r->boost_budget_window_ns != 100000000)
		SCX_BUG("Rejected unscoped or unbounded KA configuration");
	r->ka_a = ka_arg("LOCKCOOP_KA_A", 16);
	r->ka_b = ka_arg("LOCKCOOP_KA_B", 16);
	unsigned long long fault = ka_arg("LOCKCOOP_KA_FAULT", 10);
	if (!r->ka_a || !r->ka_b || r->ka_a == r->ka_b || fault > 6 ||
	    (fault && !r->mutex_pi_trace))
		SCX_BUG("Invalid KA objects / diagnostic fault request");
	if (reader) {
		r->ka_sem = ka_arg("LOCKCOOP_KA_READER",16);
		if (fault || !r->ka_sem || (mode[1]!='1' && mode[1]!='2'))
			SCX_BUG("Reader cooperation needs the two-arm K1/K2 profile");
		r->ka_peer_on = true;
	}
	r->ka_fault = fault;
	r->ka_lab = true;
	r->ka_do_slice = strchr("245", mode[1]) != NULL;
	r->ka_do_nest = strchr("345", mode[1]) != NULL;
	r->ka_bridge = mode[1] != '5';
	/* The nominated matrix only changes the three factors above. */
	r->ka_urgent = r->ka_vtime = r->ka_kick = r->ka_dispatch = r->ka_helper = false;
	printf("KA_POLICY mode=%s slice=%u nest=%u bridge=%u urgent=%u vtime=%u kick=%u "
	       "dispatch=%u helper=%u account=runtime trace=%u fault=%u a=%llx b=%llx "
	       "grant=%llu cap=%llu window=%llu task_pct=%u lock_pct=%u cg_pct=%u expiry=%llu\n",
	       mode, r->ka_do_slice, r->ka_do_nest, r->ka_bridge, r->ka_urgent, r->ka_vtime,
	       r->ka_kick, r->ka_dispatch, r->ka_helper, r->mutex_pi_trace, r->ka_fault,
	       (unsigned long long)r->ka_a, (unsigned long long)r->ka_b, (unsigned long long)r->boost_grant_ns,
	       (unsigned long long)r->boost_cap_ns, (unsigned long long)r->boost_budget_window_ns,
	       r->boost_task_budget_pct, r->boost_lock_budget_pct, r->boost_cgroup_budget_pct,
	       (unsigned long long)r->nest_expiry_ns);
}
static void ka_report(struct LOCKCOOP_SKEL *skel)
{
	if (!skel->rodata->ka_lab)
		return;
	if (skel->rodata->ka_peer_on) {
		printf("KA_PEER_TOTAL sem=%llx calls=%llu armed=%llu ineligible=%llu candidates=%llu "
		       "passive=%llu grants=%llu denies=%llu no_load=%llu ns=%llu invalid=%llu lost=%llu\n",
		       (unsigned long long)skel->rodata->ka_sem,
		       (unsigned long long)skel->bss->ka_wseq,
		       (unsigned long long)skel->bss->ka_peer_armed,
		       (unsigned long long)skel->bss->ka_peer_ineligible,
		       (unsigned long long)skel->bss->ka_peer_candidates,
		       (unsigned long long)skel->bss->ka_peer_passive,
		       (unsigned long long)skel->bss->ka_peer_granted,
		       (unsigned long long)skel->bss->ka_peer_denied,
		       (unsigned long long)skel->bss->ka_peer_noload,
		       (unsigned long long)skel->bss->ka_peer_ns,
		       (unsigned long long)skel->bss->ka_peer_invalid,
		       (unsigned long long)skel->bss->ka_peer_lost);
	}
	static const char *const why[KA_ERROR_SITES] = {
		"owner_map", "orig_map", "switch_buf", "injected", "proven_map", "rebind_buf",
		"rebind_map", "write_edge", "write_rt", "write_delta", "place_missing", "place_prio", "place_cpu",
		"restore_err"
	};
	printf("KA_INTEGRITY");
	for (int n = 0; n < KA_ERROR_SITES; n++)
		printf(" %s=%llu", why[n], (unsigned long long)skel->bss->ka_integrity[n]);
	printf("\nKA_ACTION");
	for (int n = 1; n < KA_FINAL; n++)
		printf(" %s=%llu", ka_names[n], (unsigned long long)skel->bss->ka_counts[n]);
	printf(" total_ns=%llu debited_ns=%llu restored_ns=%llu lost=%llu\n",
	       (unsigned long long)skel->bss->ka_total_ns,
	       (unsigned long long)skel->bss->ka_debited_ns,
	       (unsigned long long)skel->bss->ka_restored_ns,
	       (unsigned long long)skel->bss->mutex_pi_lost);
}
#endif
