/* SPDX-License-Identifier: GPL-2.0 */
/* Codex-assisted, proj63. Additional provenance for LockCoop on the F mutex.
 * Include after lockcoop_mutex_pi.bpf.h. No writes to locks or Linux priorities.
 * K5 uses the public acquisition + typed slow entry, never a PI wait as source.
 */
#ifdef LOCKCOOP_KA_LAB
struct ka_edge {
	struct lc_pi_wait w;
	u64 epoch;
	u32 via;
};
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 128);
	__type(key, u32);
	__type(value, struct ka_edge);
} ka_original SEC(".maps"), ka_proven SEC(".maps");
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 8);
	__type(key, u64);
	__type(value, u64);
} ka_owner_start SEC(".maps");

static __always_inline u64 ka_epoch(u64 lock)
{
	return lock == ka_a ? ka_epoch_a : ka_epoch_b;
}
static __always_inline void ka_emit(struct ka_event *e, const struct ka_edge *x, u32 what)
{
	ka_count(what);
	if (!mutex_pi_trace)
		return;
	e->ns = bpf_ktime_get_ns();
	e->action = what;
	e->cpu = bpf_get_smp_processor_id();
	if (x) {
		e->lock = x->w.lock;
		e->backend = x->w.backend;
		e->owner = x->w.owner;
		e->obirth = x->w.owner_start;
		e->waiter = x->w.waiter;
		e->wbirth = x->w.waiter_start;
		e->epoch = x->epoch;
		e->detail = x->via;
	}
	if (bpf_ringbuf_output(&mutex_pi_events, e, sizeof(*e), 0))
		__sync_fetch_and_add(&mutex_pi_lost, 1);
}

SEC("fentry/__mutex_rt_init")
int BPF_PROG(ka_reset, struct mutex *lock)
{
	u64 addr = (u64)lock;
	if (!ka_lab || !ka_object(addr))
		return 0;
	/* The fixture has joined all prior users before reinitialization. */
	struct lock_key key = lock_kernel_mutex_key(addr);
	if (addr == ka_a)
		__sync_fetch_and_add(&ka_epoch_a, 1);
	else
		__sync_fetch_and_add(&ka_epoch_b, 1);
	bpf_map_delete_elem(&lock_nests, &key);
	bpf_map_delete_elem(&lock_owners, &key);
	bpf_map_delete_elem(&boost_lock_states, &key);
	bpf_map_delete_elem(&ka_owner_start, &addr);
	struct ka_event e = { .lock = addr, .backend = lc_backend(addr), .epoch = ka_epoch(addr) };
	ka_emit(&e, NULL, KA_RESET);
	return 0;
}

static __always_inline void ka_acquired(u32 tid, u64 addr)
{
	if (!ka_lab)
		return;
	struct task_struct *p = (void *)bpf_get_current_task_btf();
	u64 start = BPF_CORE_READ(p, start_boottime);
	bpf_map_delete_elem(&ka_original, &tid);
	bpf_map_delete_elem(&ka_proven, &tid);
	if (bpf_map_update_elem(&ka_owner_start, &addr, &start, BPF_ANY))
		ka_error(KA_OWNER_MAP);
}

static __always_inline void ka_release(u32 tid, u64 addr)
{
	if (!ka_lab)
		return;
	struct task_struct *p = (void *)bpf_get_current_task_btf();
	struct ka_event e = { .lock = addr, .backend = lc_backend(addr), .epoch = ka_epoch(addr),
		.owner = tid, .obirth = BPF_CORE_READ(p, start_boottime),
		.prio = BPF_CORE_READ(p, prio), .normal = BPF_CORE_READ(p, normal_prio) };
	bpf_map_delete_elem(&ka_owner_start, &addr);
	ka_emit(&e, NULL, KA_RELEASE);
}

/* F provides a typed slow path. The same lookup as handle_mutex_contended
 * captures a candidate from the original observer, before any PI event.
 * A missing public lock return (e.g. successful trylock) is not a candidate. */
SEC("fentry/proj63_mutex_lock_slowpath")
int BPF_PROG(ka_slow, struct mutex *lock)
{
	u64 addr = (u64)lock;
	u32 tid = current_tid();
	if (!ka_lab || !ka_object(addr))
		return 0;
	struct lock_key *active = bpf_map_lookup_elem(&active_mutex_lock, &tid);
	if (!active || active->addr != addr)
		return 0;
	ka_count(KA_SLOW);
	struct owner_info *owner = bpf_map_lookup_elem(&lock_owners, active);
	u64 *birth = bpf_map_lookup_elem(&ka_owner_start, &addr);
	if (!owner || !birth || owner->tid == tid)
		return 0;
	struct task_struct *self = (void *)bpf_get_current_task_btf();
	struct ka_edge x = {
		.w = { .lock = addr, .backend = lc_backend(addr),
			.owner = owner->tid, .owner_start = *birth, .waiter = tid,
			.waiter_start = BPF_CORE_READ(self, start_boottime) },
		.epoch = ka_epoch(addr), .via = KA_ORIGINAL,
	};
	if (bpf_map_update_elem(&ka_original, &tid, &x, BPF_ANY))
		ka_error(KA_ORIG_MAP);
	return 0;
}

/* sched_switch is non-reentrant per vCPU. Keep proof scratch off the small
 * BPF stack used by the existing add_waiter state constructors. */
struct ka_scratch { struct ka_edge edge; struct ka_event evt; };
struct {
	__uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
	__uint(max_entries, 2);
	__type(key, u32);
	__type(value, struct ka_scratch);
} ka_tmp SEC(".maps");
/* Require a real non-preemptive switch into uninterruptible sleep, the correct
 * backend, both task generations and a currently linked rt_mutex_waiter.
 * The fault option mutates a local candidate only and can only reject. */
SEC("raw_tp/sched_switch")
int ka_block(struct bpf_raw_tracepoint_args *ctx)
{
	if (!ka_lab || ctx->args[0] || !(ctx->args[3] & 2))
		return 0;
	struct task_struct *self = (void *)ctx->args[1];
	u32 tid = BPF_CORE_READ(self, pid);
	struct lock_key *active = bpf_map_lookup_elem(&active_mutex_lock, &tid);
	if (!active || !ka_object(active->addr))
		return 0;
	struct lock_key key = *active;
	u64 addr = key.addr;
	struct task_struct *owner = lc_owner(lc_backend(addr));
	if (!owner)
		return 0;
	struct ka_edge *orig = bpf_map_lookup_elem(&ka_original, &tid);
	u32 zero = 0;
	struct ka_scratch *buf = bpf_map_lookup_elem(&ka_tmp, &zero);
	if (!buf) {
		ka_error(KA_SWITCH_BUF);
		return 0;
	}
	struct ka_edge *x = &buf->edge;
	struct ka_event *e = &buf->evt;
	__builtin_memset(x, 0, sizeof(*x));
	*e = (struct ka_event){ .lock = addr, .backend = lc_backend(addr),
		.epoch = ka_epoch(addr), .waiter = tid, .wbirth = BPF_CORE_READ(self,start_boottime),
		.owner = BPF_CORE_READ(owner,pid), .obirth = BPF_CORE_READ(owner,start_boottime),
		.prio = BPF_CORE_READ(owner, prio), .normal = BPF_CORE_READ(owner, normal_prio) };
	if (orig && orig->epoch == e->epoch && orig->w.lock == addr &&
	    orig->w.owner == e->owner && orig->w.owner_start == e->obirth) {
		*x = *orig;
	} else if (ka_bridge) {
		const struct lc_pi_wait *pi = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
		if (pi && !pi->interruptible && pi->lock == addr) {
			x->w = *pi;
			x->epoch = e->epoch;
			x->via = KA_BRIDGE;
		}
	}
	if (!x->via) {
		ka_emit(e, NULL, KA_NO_SOURCE);
		return 0;
	}
	if (ka_fault == 1)
		x->w.lock = addr == ka_a ? ka_b : ka_a;
	if (ka_fault == 2)
		x->w.owner ^= 1;
	if (ka_fault == 3)
		x->w.waiter_start ^= 1;
	if (ka_fault == 4)
		x->epoch++;
	if (x->w.lock != addr || x->w.backend != e->backend || x->epoch != e->epoch ||
	    !lc_edge_matches(&x->w, owner, self)) {
		e->detail = ka_fault;
		ka_emit(e, NULL, KA_BAD_EDGE);
		return 0;
	}
	/* Fail the boot audit if a corrupted candidate ever passed the real check. */
	if (ka_fault && ka_fault <= 4) {
		ka_error(KA_INJECTED);
		return 0;
	}
	if (bpf_map_lookup_elem(&ka_proven, &tid)) {
		ka_count(KA_DUP);
		return 0;
	}
	s32 cpu = BPF_CORE_READ(owner, thread_info.cpu);
	if (cpu < 0 || cpu >= 6)
		return 0;
	u32 state = BPF_CORE_READ(owner, on_cpu) ? OWNER_STATE_RUNNING :
		(BPF_CORE_READ(owner, on_rq) ? OWNER_STATE_RUNNABLE : OWNER_STATE_SLEEPING);
	if (bpf_map_update_elem(&ka_proven, &tid, x, BPF_NOEXIST)) {
		ka_error(KA_PROVEN_MAP);
		return 0;
	}
	e->anchor = cpu;
	ka_emit(e, x, x->via);
	add_waiter(tid, &key, x->w.owner, true, cpu, LOCK_SRC_MUTEX_OWNER, state);
	refresh_anchor(&key, x->w.owner, cpu, LOCK_SRC_MUTEX_OWNER, true, true);
	stat_inc(STAT_MUTEX_OWNER_HIT);
	stat_inc(STAT_OWNER_HIT);
	return 0;
}

/* try_to_take_rt_mutex() may enqueue a remaining ordinary waiter on the
 * new owner's pi_waiters tree without refreshing the pi_top_task cache.
 * CO-RE read the backend's cached leftmost node, then validate the
 * reciprocal waiter link again in lc_edge_matches(). No tree mutation. */
static __always_inline struct task_struct *ka_head(u64 addr)
{
	struct rt_mutex_base *lock = (void *)lc_backend(addr);
	struct rb_node *n = BPF_CORE_READ(lock, waiters.rb_leftmost);
	if (!n)
		return NULL;
	struct rt_mutex_waiter *entry = (void *)((u64)n -
		__builtin_preserve_field_info(((struct rt_mutex_waiter *)0)->tree.entry,
					      BPF_FIELD_BYTE_OFFSET));
	if (BPF_CORE_READ(entry, lock) != lock)
		return NULL;
	struct task_struct *task = BPF_CORE_READ(entry, task);
	if (!task || BPF_CORE_READ(task, pi_blocked_on) != entry ||
	    BPF_CORE_READ(lock, waiters.rb_leftmost) != n)
		return NULL;
	return task;
}

/* Ordinary waiters can remain queued through several releases. Rebind only
 * the current top of this very lock, never the whole old pressure count.
 * The original data is left untouched for independent PI diagnostics.
 * This fexit is separate so the original pressure constructor fits the
 * verifier stack in both the public return path and the sleep path. */
SEC("fexit/mutex_lock")
int BPF_PROG(ka_recheck, struct mutex *lock)
{
	u64 addr = (u64)lock;
	if (!ka_lab || !ka_bridge || ka_fault || !ka_object(addr))
		return 0;
	struct task_struct *owner = (void *)bpf_get_current_task_btf();
	struct task_struct *top = ka_head(addr);
	if (!top || BPF_CORE_READ(top, on_cpu) || BPF_CORE_READ(top, on_rq) ||
	    !(BPF_CORE_READ(top, __state) & 2) || BPF_CORE_READ(top, prio) < 100)
		return 0;
	u32 tid = BPF_CORE_READ(top, pid);
	struct lock_key *active = bpf_map_lookup_elem(&active_mutex_lock, &tid);
	if (!active || active->addr != addr)
		return 0;
	struct lock_key key = *active;
	const struct lc_pi_wait *old = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
	if (!old || old->interruptible || old->lock != addr ||
	    old->backend != lc_backend(addr) || old->waiter != tid)
		return 0;
	u32 one = 1;
	struct ka_scratch *buf = bpf_map_lookup_elem(&ka_tmp, &one);
	if (!buf) {
		ka_error(KA_REBIND_BUF);
		return 0;
	}
	struct ka_edge *x = &buf->edge;
	struct ka_event *e = &buf->evt;
	x->w = *old;
	x->w.owner = BPF_CORE_READ(owner, pid);
	x->w.owner_start = BPF_CORE_READ(owner, start_boottime);
	x->epoch = ka_epoch(addr);
	x->via = KA_REBIND;
	if (!lc_edge_matches(&x->w, owner, top))
		return 0;
	struct ka_edge *prev = bpf_map_lookup_elem(&ka_proven, &tid);
	if (prev && prev->w.lock==addr && prev->w.owner == x->w.owner &&
	    prev->w.owner_start == x->w.owner_start && prev->epoch == x->epoch &&
	    prev->w.waiter_start == x->w.waiter_start)
		return 0;
	s32 cpu = bpf_get_smp_processor_id();
	*e = (struct ka_event){ .anchor = cpu, .prio = BPF_CORE_READ(owner,prio),
		.normal = BPF_CORE_READ(owner,normal_prio), .before = old->owner,
		.after = old->owner_start };
	if (bpf_map_update_elem(&ka_proven, &tid, x, BPF_ANY)) {
		ka_error(KA_REBIND_MAP);
		return 0;
	}
	/* An old released owner may have another lock by now. Remove its
	 * waiter record without subtracting pressure from that unrelated lock. */
	bpf_map_delete_elem(&waiters, &tid);
	ka_emit(e, x, KA_REBIND);
	add_waiter(tid, &key, x->w.owner, true, cpu, LOCK_SRC_MUTEX_OWNER, OWNER_STATE_RUNNING);
	refresh_anchor(&key, x->w.owner, cpu, LOCK_SRC_MUTEX_OWNER, true, true);
	stat_inc(STAT_MUTEX_OWNER_HIT);
	stat_inc(STAT_OWNER_HIT);
	return 0;
}

/* Only live top waiters from the same ordinary call may pay for a grant. */
static __always_inline struct ka_edge *ka_live(struct task_struct *p, u64 lock)
{
	struct task_struct *top = ka_head(lock);
	if (!top || !ka_object(lock))
		return NULL;
	u32 tid = BPF_CORE_READ(top, pid);
	struct ka_edge *x = bpf_map_lookup_elem(&ka_proven, &tid);
	if (!x || x->w.lock != lock || x->epoch != ka_epoch(lock) ||
	    !lc_edge_matches(&x->w, p, top) || BPF_CORE_READ(top, prio) < 100)
		return NULL;
	return x;
}

static __always_inline bool ka_allow(struct task_struct *p, struct lock_key *key, u32 site,
				     struct ka_ticket *t)
{
	if (!ka_lab)
		return true;
	struct ka_edge *x = ka_live(p, key->addr);
	struct ka_event e = { .lock = key->addr, .backend = lc_backend(key->addr), .site = site,
		.owner = p->pid, .obirth = BPF_CORE_READ(p, start_boottime),
		.prio = p->prio, .normal = p->normal_prio, .before = p->scx.slice };
	if (!x || p->prio < 100 || key->kind != LOCK_KEY_KERNEL_MUTEX) {
		ka_emit(&e, x, KA_REJECT);
		return false;
	}
	t->lock = x->w.lock;
	t->epoch = x->epoch;
	t->waiter = x->w.waiter;
	t->wbirth = x->w.waiter_start;
	ka_emit(&e, x, ka_do_slice ? KA_OFFER : KA_OFF);
	return ka_do_slice;
}
/* The caller holds the local runqueue lock in running/tick. A different
 * CPU may still change the lock's waiter tree while we check the budgets.
 * Do not count or expose a boost to the task until the same identity passes
 * both checks. An abandoned reservation never refunds or reuses credits. */
static __always_inline bool ka_stage(struct task_struct *p, struct lock_key *key,
				     const struct ka_ticket *t, u32 site, u64 before,
				     u64 debit, bool applied)
{
	if (!ka_lab)
		return true;
	u64 current = p->scx.slice;
	struct ka_event e = { .lock = t->lock, .backend = lc_backend(t->lock),
		.epoch = t->epoch, .waiter = t->waiter, .wbirth = t->wbirth, .site = site,
		.owner = p->pid, .obirth = BPF_CORE_READ(p, start_boottime),
		.prio = p->prio, .normal = p->normal_prio, .before = before, .after = current };
	if (!debit) {
		ka_emit(&e, NULL, KA_DENY);
		return false;
	}
	if (!applied)
		__sync_fetch_and_add(&ka_debited_ns, debit);
	bool bad_delta = applied && (current <= before || current - before > debit);
	if (bad_delta)
		ka_error(KA_WRITE_DELTA);
	struct ka_edge *x = ka_live(p, t->lock);
	if (bad_delta || !x || key->addr != t->lock || key->kind != LOCK_KEY_KERNEL_MUTEX ||
	    x->w.waiter != t->waiter || x->w.waiter_start != t->wbirth ||
	    x->epoch != t->epoch || p->prio < 100 || ka_fault == (applied ? 6 : 5)) {
		if (applied) {
			e.tentative = current;
			p->scx.slice = before;
			e.after = *(volatile u64 *)&p->scx.slice;
			if (e.after != before)
				ka_error(KA_RESTORE_ERR);
			if (!bad_delta)
				__sync_fetch_and_add(&ka_restored_ns, current - before);
		}
		/* Diagnostic snapshot only. Never authorize from this later read. */
		struct task_struct *latest = ka_head(t->lock);
		if (latest && BPF_CORE_READ(latest, prio) < 100) {
			ka_count(KA_RETRY_RT);
			e.detail = 1;
		}
		ka_emit(&e, NULL, applied ? KA_RESTORE : KA_CANCEL);
		return false;
	}
	if (applied) {
		__sync_fetch_and_add(&ka_total_ns, current - before);
		ka_emit(&e, x, KA_WRITE);
	}
	return true;
}

static __always_inline bool ka_placement_valid(struct task_struct *p,
					       const struct waiter_info *copy)
{
	if (!ka_lab)
		return true;
	u32 tid = p->pid;
	struct ka_edge *x = bpf_map_lookup_elem(&ka_proven, &tid);
	return x && x->w.lock == copy->key.addr && x->w.waiter == tid &&
		x->w.owner == copy->owner_tid && x->epoch == ka_epoch(x->w.lock) &&
		x->w.waiter_start == BPF_CORE_READ(p, start_boottime) && p->prio >= 100;
}

static __always_inline void ka_place(struct task_struct *p, s32 anchor, s32 cpu,
				     u32 what, s32 prev)
{
	if (!ka_lab)
		return;
	u32 tid = p->pid;
	struct ka_edge *x = bpf_map_lookup_elem(&ka_proven, &tid);
	struct ka_event e = { .anchor = anchor, .selected = cpu, .site = prev,
		.waiter = tid, .wbirth = BPF_CORE_READ(p, start_boottime), .prio = p->prio,
		.normal = p->normal_prio, .mask = BPF_CORE_READ(p, cpus_ptr, bits[0]) };
	if (what == KA_NEST_DSQ && (!x || p->prio < 100 || cpu < 0 ||
	     cpu >= 6 || cpu != anchor || !(e.mask & (1ULL << (cpu & 63)))))
		ka_error(!x ? KA_PLACE_MISSING : p->prio < 100 ? KA_PLACE_PRIO : KA_PLACE_CPU);
	ka_emit(&e, x, what);
}

/* Same CPU-time basis in K1..K5, independent of extra unused slice.
 * Mirror the existing completion_worker runtime accounting on each target CPU. */
struct ka_runtime { u64 start, birth; u32 tid; };
struct {
	__uint(type, BPF_MAP_TYPE_ARRAY);
	__uint(max_entries, 6);
	__type(key, u32);
	__type(value, struct ka_runtime);
} ka_runtime_map SEC(".maps");

static __always_inline void ka_running(struct task_struct *p)
{
	if (!ka_lab)
		return;
	u32 cpu = BPF_CORE_READ(p, thread_info.cpu);
	struct ka_runtime *r = bpf_map_lookup_elem(&ka_runtime_map, &cpu);
	if (r) {
		r->tid = p->pid;
		r->start = BPF_CORE_READ(p, se.sum_exec_runtime);
		r->birth = BPF_CORE_READ(p, start_boottime);
	}
}
static __always_inline u64 ka_used(struct task_struct *p, u64 fallback)
{
	if (!ka_lab)
		return fallback;
	u32 cpu = BPF_CORE_READ(p, thread_info.cpu);
	struct ka_runtime *r = bpf_map_lookup_elem(&ka_runtime_map, &cpu);
	u64 end = BPF_CORE_READ(p, se.sum_exec_runtime);
	if (r && r->tid == p->pid && r->birth == BPF_CORE_READ(p, start_boottime) && end >= r->start) {
		r->tid = 0;
		ka_count(KA_CHARGE);
		return end - r->start;
	}
	ka_count(KA_MISSED);
	return fallback;
}
#else
#define ka_running(p) ((void)0)
#define ka_used(p, fallback) (fallback)
#define ka_acquired(tid, addr) ((void)0)
#define ka_release(tid, addr) ((void)0)
#define ka_allow(p, key, site, t) true
#define ka_stage(p, key, t, site, before, grant, applied) true
#define ka_placement_valid(p, copy) true
#define ka_place(p, anchor, cpu, what, prev) ((void)0)
#endif
