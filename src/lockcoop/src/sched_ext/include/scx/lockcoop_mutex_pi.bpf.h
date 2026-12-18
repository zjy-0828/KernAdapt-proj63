/* SPDX-License-Identifier: GPL-2.0 */
/* Public ordinary-mutex calls. Included after the core waiter helpers. */
#include <scx/lockcoop_mutex_pi.h>

struct mutex___lc_pi { struct rt_mutex_base rtmutex; } __attribute__((preserve_access_index));
struct mutex___lc_native { atomic_long_t owner; } __attribute__((preserve_access_index));

struct lc_pi_wait {
	u64 lock, backend, owner_start, waiter_start;
	u32 owner, waiter;
	bool interruptible;
};

struct lc_interrupt_call {
	u64 lock, birth;
};
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 4096);
	__type(key, u32);
	__type(value, struct lc_interrupt_call);
} mutex_interrupt_calls SEC(".maps");
u64 mutex_interrupt_ok, mutex_interrupt_cancelled, mutex_interrupt_cleaned, mutex_interrupt_ambiguous;

const volatile bool mutex_pi_enabled;
const volatile bool mutex_pi_trace;
struct {
	__uint(type, BPF_MAP_TYPE_LRU_HASH);
	__uint(max_entries, 4096);
	__type(key, u32);
	__type(value, struct lc_pi_wait);
} mutex_pi_waits SEC(".maps"), mutex_pi_history SEC(".maps");

struct {
	__uint(type, BPF_MAP_TYPE_RINGBUF);
	__uint(max_entries, 1 << 20);
} mutex_pi_events SEC(".maps");
u64 mutex_pi_donations, mutex_pi_restores, mutex_pi_replacements;
u64 mutex_pi_skipped_matching, mutex_pi_skipped_rt;
u64 mutex_pi_lost;
u64 mutex_pi_map_failures;

static __always_inline bool lc_rt_backend(void)
{
	return bpf_core_field_exists(((struct mutex___lc_pi *)0)->rtmutex);
}

static __always_inline u64 lc_backend(u64 lock)
{
	if (lc_rt_backend())
		return lock + __builtin_preserve_field_info(((struct mutex___lc_pi *)0)->rtmutex,
							   BPF_FIELD_BYTE_OFFSET);
	return lock;
}

static __always_inline struct task_struct *lc_owner(u64 addr)
{
	if (lc_rt_backend())
		return (void *)((u64)BPF_CORE_READ((struct rt_mutex_base *)addr, owner) & ~1ULL);
	return (void *)((u64)BPF_CORE_READ((struct mutex___lc_native *)addr, owner.counter) & ~7ULL);
}

static __always_inline void lc_record(u32 kind, u32 site, const struct lc_pi_wait *w,
				      u32 donor, u64 before, u64 after, int result)
{
	if (!mutex_pi_trace)
		return;
	struct lc_pi_event e = {
		.ns = bpf_ktime_get_ns(), .lock = w->lock, .backend = w->backend,
		.owner = w->owner, .waiter = w->waiter, .kind = kind, .site = site,
		.donor = donor, .before = before, .after = after, .result = result,
	};
	if (bpf_ringbuf_output(&mutex_pi_events, &e, sizeof(e), 0))
		__sync_fetch_and_add(&mutex_pi_lost, 1);
}

static __always_inline bool lc_edge_matches(const struct lc_pi_wait *w,
					    struct task_struct *owner,
					    struct task_struct *waiter)
{
	struct rt_mutex_waiter *blocked = BPF_CORE_READ(waiter, pi_blocked_on);
	return w && blocked && BPF_CORE_READ(blocked, task) == waiter &&
		(u64)BPF_CORE_READ(blocked, lock) == w->backend &&
		w->owner == BPF_CORE_READ(owner, pid) &&
		w->owner_start == BPF_CORE_READ(owner, start_boottime) &&
		w->waiter == BPF_CORE_READ(waiter, pid) &&
		w->waiter_start == BPF_CORE_READ(waiter, start_boottime) &&
		(u64)lc_owner(w->backend) == (u64)owner;
}

/* An equal-priority replacement need not emit sched_pi_setprio. Read the
 * kernel's live top waiter here; historical notifications never authorize a skip.
 */
static __always_inline bool lc_skip_slice(struct task_struct *p,
					   const struct lock_key *key, u32 site)
{
	if (typed_pi_enabled && key && key->kind==LOCK_KEY_THREAD_RWLOCK) return lc_t_candidate(p,key,site);
	if (rwsem_pi_enabled && key && key->kind == LOCK_KEY_KERNEL_RWSEM)
		return lc_rw_candidate(p, key, site);
	if (!mutex_pi_enabled)
		return false;
	if (key && key->kind == LOCK_KEY_KERNEL_MUTEX &&
	    (u64)lc_owner(lc_backend(key->addr)) != (u64)p) {
		struct lc_pi_wait stale = { .owner = BPF_CORE_READ(p, pid),
			.lock = key->addr, .backend = lc_backend(key->addr) };
		lc_record(LC_PI_REJECT, site, &stale, 0, 0, 0, -2);
		return true;
	}
	struct task_struct *top = BPF_CORE_READ(p, pi_top_task);
	if (top) {
		u32 tid = BPF_CORE_READ(top, pid);
		struct lc_pi_wait *w = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
		u32 owner_tid = BPF_CORE_READ(p, pid);
		struct lc_pi_wait *seen = bpf_map_lookup_elem(&mutex_pi_history, &owner_tid);
		int donated = BPF_CORE_READ(top, prio);
		if (key && key->kind == LOCK_KEY_KERNEL_MUTEX && w && seen &&
		    seen->lock == w->lock && seen->waiter == tid &&
		    seen->owner_start == w->owner_start && seen->waiter_start == w->waiter_start &&
		    key->addr == w->lock &&
		    donated >= 0 && donated < 100 && donated < BPF_CORE_READ(p, normal_prio) &&
		    lc_edge_matches(w, p, top)) {
			__sync_fetch_and_add(&mutex_pi_skipped_matching, 1);
			lc_record(LC_PI_SKIP_MATCH, site, w, tid, 0, 0, donated);
			return true;
		}
	}
	/* A class transition, including PI on another object, is not an
	 * ordinary-mutex attribution. Leave all RT/DL effective owners alone.
	 */
	int prio = BPF_CORE_READ(p, prio);
	if (prio < 100) {
		struct lc_pi_wait w = { .owner = BPF_CORE_READ(p, pid),
					 .lock = key ? key->addr : 0 };
		__sync_fetch_and_add(&mutex_pi_skipped_rt, 1);
		lc_record(LC_PI_SKIP_RT_CLASS, site, &w, 0, 0, 0, prio);
		return true;
	}
	return false;
}

static __always_inline void lc_slice(struct task_struct *owner, const struct lock_key *key,
				      u32 site, u64 before, u64 after)
{
	if (typed_pi_enabled && key && key->kind==LOCK_KEY_THREAD_RWLOCK) {lc_t_slice(owner,key,site,before,after);return;}
	if (rwsem_pi_trace && key && key->kind == LOCK_KEY_KERNEL_RWSEM)
		lc_rw_slice(owner, key, site, before, after);
	if (!mutex_pi_trace || !key || key->kind != LOCK_KEY_KERNEL_MUTEX || before >= after)
		return;
	struct lc_pi_wait w = { .owner = BPF_CORE_READ(owner, pid),
				 .lock = key->addr, .backend = lc_backend(key->addr) };
	lc_record(LC_PI_SLICE, site, &w, 0, before, after, BPF_CORE_READ(owner, prio));
}

SEC("raw_tp/contention_begin")
int lc_mutex_begin(struct bpf_raw_tracepoint_args *ctx)
{
	u32 tid = current_tid();
	struct lock_key *key = bpf_map_lookup_elem(&active_mutex_lock, &tid);
	if (!evidence_allowed(SCOPE_EVENT_MUTEX_SLOWPATH))
		return 0;
	struct lc_interrupt_call *call = bpf_map_lookup_elem(&mutex_interrupt_calls, &tid);
	struct task_struct *self = (void *)bpf_get_current_task_btf();
	bool live_call = call && call->birth == BPF_CORE_READ(self, start_boottime);
	bool interruptible = false;
	u64 addr;
	if (live_call && (!key || lc_backend(call->lock) == ctx->args[0])) {
		/* A missed normal return may leave its TID slot behind. If both
		 * public scopes identify this backend we cannot safely charge it. */
		if (key && lc_backend(key->addr) == ctx->args[0]) {
			struct lc_pi_wait ambiguous = {
				.lock = call->lock, .backend = ctx->args[0], .waiter = tid,
			};
			__sync_fetch_and_add(&mutex_interrupt_ambiguous, 1);
			lc_record(LC_PI_REJECT, LC_PI_EVENT, &ambiguous, 0, 0, 0, -3);
			return 0;
		}
		addr = call->lock;
		interruptible = true;
	} else if (key) {
		addr = key->addr;
	} else {
		return 0;
	}
	u64 backend = lc_backend(addr);
	u32 flags = ctx->args[1];
	/* Exclude native optimistic spin events and nested internal locks. */
	if (ctx->args[0] != backend || flags != (lc_rt_backend() ? 8 : 32)) {
		if (mutex_pi_trace) {
			struct lc_pi_wait rejected = { .lock = addr, .backend = ctx->args[0], .waiter = tid };
			lc_record(LC_PI_REJECT, LC_PI_EVENT, &rejected, 0, backend, 0, flags);
		}
		return 0;
	}
	struct task_struct *owner = lc_owner(backend);
	if (!owner)
		return 0;
	struct lc_pi_wait w = { .lock = addr, .backend = backend,
		.owner = BPF_CORE_READ(owner, pid), .waiter = tid, .interruptible = interruptible,
		.owner_start = BPF_CORE_READ(owner, start_boottime),
		.waiter_start = BPF_CORE_READ(self, start_boottime) };
	if (!w.owner || w.owner == tid)
		return 0;
	struct lc_pi_wait *old = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
	if (old && old->waiter_start == w.waiter_start && old->lock == w.lock &&
	    old->owner_start == w.owner_start && old->owner == w.owner &&
	    old->interruptible == w.interruptible)
		return 0;
	struct lock_key public_key = lock_kernel_mutex_key(w.lock);
	struct waiter_info *existing = bpf_map_lookup_elem(&waiters, &tid);
	if (existing && !lock_key_equal(&existing->key, &public_key)) {
		lc_record(LC_PI_REJECT, LC_PI_EVENT, &w, 0, existing->key.addr, 0, -1);
		return 0;
	}
	if (bpf_map_update_elem(&mutex_pi_waits, &tid, &w, BPF_ANY)) {
		__sync_fetch_and_add(&mutex_pi_map_failures, 1);
		return 0;
	}
	/* PI consumes this edge. The ordinary cumulative boost pressure has no
	 * per-call withdrawal, so never charge it for a cancellable request. */
	/* The actual wait edge is now registered. Publish this witness before
	 * add_waiter makes the derived pressure visible to a concurrent tick. */
	lc_record(LC_PI_WAIT, LC_PI_EVENT, &w, 0, 0, 0, flags);
	/* Lab pressure is committed by ka_block only after a real sleep. */
	if (interruptible || ka_lab)
		return 0;
	struct owner_info *observed = bpf_map_lookup_elem(&lock_owners, &public_key);
	s32 cpu = observed && observed->tid == w.owner ? observed->cpu : -1;
	u32 state = BPF_CORE_READ(owner, on_cpu) ? OWNER_STATE_RUNNING :
		(BPF_CORE_READ(owner, on_rq) ? OWNER_STATE_RUNNABLE : OWNER_STATE_SLEEPING);
	add_waiter(tid, &public_key, w.owner, true, cpu, LOCK_SRC_MUTEX_OWNER, state);
	if (cpu >= 0)
		refresh_anchor(&public_key, w.owner, cpu, LOCK_SRC_MUTEX_OWNER, true, true);
	stat_inc(STAT_MUTEX_OWNER_HIT);
	stat_inc(STAT_OWNER_HIT);
	return 0;
}

SEC("raw_tp/contention_end")
int lc_mutex_end(struct bpf_raw_tracepoint_args *ctx)
{
	u32 tid = current_tid();
	struct lc_pi_wait *w = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
	if (!w || w->backend != ctx->args[0])
		return 0;
	lc_record(LC_PI_END, LC_PI_EVENT, w, 0, 0, 0, ctx->args[1]);
	return 0;
}

SEC("raw_tp/sched_pi_setprio")
int lc_mutex_priority(struct bpf_raw_tracepoint_args *ctx)
{
	/* This registry is maintained in both enforcing modes. Event export
	 * is independently optional and is never used as an acknowledgement. */
	struct task_struct *p = (void *)ctx->args[0], *donor = (void *)ctx->args[1];
	u32 owner = BPF_CORE_READ(p, pid), tid = donor ? BPF_CORE_READ(donor, pid) : 0;
	struct lc_pi_wait *prior = bpf_map_lookup_elem(&mutex_pi_history, &owner);
	u32 base = BPF_CORE_READ(p, normal_prio), old = BPF_CORE_READ(p, prio);
	if (prior) {
		if (prior->owner_start == BPF_CORE_READ(p, start_boottime)) {
			if (donor)
				__sync_fetch_and_add(&mutex_pi_replacements, 1);
			else
				__sync_fetch_and_add(&mutex_pi_restores, 1);
			lc_record(donor ? LC_PI_REPLACED : LC_PI_RESTORE, LC_PI_EVENT,
				  prior, tid, old, donor ? BPF_CORE_READ(donor, prio) : base, 0);
		}
		bpf_map_delete_elem(&mutex_pi_history, &owner);
	}
	if (!donor)
		return 0;
	struct lc_pi_wait *w = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
	if (!lc_edge_matches(w, p, donor))
		return 0;
	int prio = BPF_CORE_READ(donor, prio);
	if (prio >= 0 && prio < 100 && prio < (int)base) {
		__sync_fetch_and_add(&mutex_pi_donations, 1);
		lc_record(LC_PI_DONATE, LC_PI_EVENT, w, tid, old, prio, 0);
		if (bpf_map_update_elem(&mutex_pi_history, &owner, w, BPF_ANY))
			__sync_fetch_and_add(&mutex_pi_map_failures, 1);
	}
	return 0;
}

static __always_inline void lc_mutex_got(u32 tid, const struct lock_key *key)
{
	if (!mutex_pi_enabled)
		return;
	struct lc_pi_wait *w = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
	if (!w || w->interruptible || key->addr != w->lock)
		return;
	if (mutex_pi_trace) {
		struct task_struct *owner = lc_owner(w->backend);
		lc_record(LC_PI_GOT, LC_PI_EVENT, w, 0, 0, 0,
			  owner ? BPF_CORE_READ(owner, pid) : 0);
	}
	bpf_map_delete_elem(&mutex_pi_waits, &tid);
}

static __always_inline void lc_mutex_releasing(u32 owner, const struct lock_key *key)
{
	if (!mutex_pi_trace)
		return;
	struct lc_pi_wait *w = bpf_map_lookup_elem(&mutex_pi_history, &owner);
	if (w && w->lock == key->addr)
		lc_record(LC_PI_RELEASE, LC_PI_EVENT, w, 0, 0, 0, 0);
}

SEC("fentry/mutex_lock_interruptible")
int BPF_PROG(handle_mutex_interrupt_enter, struct mutex *lock)
{
	if (!ka_object((u64)lock) || !evidence_allowed(SCOPE_EVENT_MUTEX_ENTER))
		return 0;
	u32 tid = current_tid();
	struct task_struct *p = (void *)bpf_get_current_task_btf();
	struct lc_interrupt_call call = {
		.lock = (u64)lock, .birth = BPF_CORE_READ(p, start_boottime),
	};
	if (bpf_map_update_elem(&mutex_interrupt_calls, &tid, &call, BPF_ANY))
		__sync_fetch_and_add(&mutex_pi_map_failures, 1);
	return 0;
}

SEC("fexit/mutex_lock_interruptible")
int BPF_PROG(handle_mutex_interrupt_exit, struct mutex *lock, int rc)
{
	u32 tid = current_tid();
	struct lc_interrupt_call *call = bpf_map_lookup_elem(&mutex_interrupt_calls, &tid);
	if (!call)
		return 0;
	struct task_struct *self = (void *)bpf_get_current_task_btf();
	if (call->lock != (u64)lock || call->birth != BPF_CORE_READ(self, start_boottime))
		return 0;
	u64 addr = call->lock;
	struct lc_pi_wait event = {
		.lock = addr, .backend = lc_backend(addr), .waiter = tid,
		.waiter_start = call->birth, .interruptible = true,
	};
	struct lc_pi_wait *w = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
	bool matched = w && w->interruptible && w->lock == addr &&
		       w->waiter_start == call->birth;
	if (matched) {
		event = *w;
		if (bpf_map_delete_elem(&mutex_pi_waits, &tid))
			__sync_fetch_and_add(&mutex_pi_map_failures, 1);
		else
			__sync_fetch_and_add(&mutex_interrupt_cleaned, 1);
	}
	if (bpf_map_delete_elem(&mutex_interrupt_calls, &tid))
		__sync_fetch_and_add(&mutex_pi_map_failures, 1);
	struct task_struct *actual = lc_owner(event.backend);
	if (rc == 0) {
		__sync_fetch_and_add(&mutex_interrupt_ok, 1);
		if (actual == self) {
			struct lock_key key = lock_kernel_mutex_key(addr);
			struct owner_info owner = {
				.tid = tid, .cpu = bpf_get_smp_processor_id(),
				.source = LOCK_SRC_MUTEX_OWNER, .observed_ns = bpf_ktime_get_ns(),
			};
			if (bpf_map_update_elem(&lock_owners, &key, &owner, BPF_ANY))
				__sync_fetch_and_add(&mutex_pi_map_failures, 1);
		}
	} else {
		__sync_fetch_and_add(&mutex_interrupt_cancelled, 1);
	}
	/* before bit 0 identifies a matched wait. Bits 1/2 report a remaining
	 * matched wait or caller scope, sampled after removal. after is the live
	 * owner TID at the public return, including when the caller gets EINTR.
	 * sched_pi_setprio exclusively maintains the independent owner's history. */
	if (mutex_pi_trace) {
		u64 state = matched;
		w = bpf_map_lookup_elem(&mutex_pi_waits, &tid);
		if (w && w->interruptible && w->lock == addr && w->waiter_start == event.waiter_start)
			state |= 2;
		if (bpf_map_lookup_elem(&mutex_interrupt_calls, &tid))
			state |= 4;
		lc_record(LC_PI_INTERRUPT_RETURN, LC_PI_EVENT, &event, 0, state,
			  actual ? BPF_CORE_READ(actual, pid) : 0, rc);
	}
	return 0;
}
