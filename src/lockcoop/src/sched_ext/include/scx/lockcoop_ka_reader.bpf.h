/* SPDX-License-Identifier: GPL-2.0 */
/* Codex-assisted, scoped experiment for the frozen two-slot F reader bank.
 * The only service is a single budgeted LockBoost slice on an EXT tick.
 * This program neither touches the two guards nor changes a priority.
 */
#ifdef LOCKCOOP_KA_LAB
const volatile u64 ka_sem;
const volatile bool ka_peer_on;
u64 ka_wseq, ka_readable, ka_peer_claim, ka_peer_armed, ka_peer_invalid;
u64 ka_peer_candidates, ka_peer_granted, ka_peer_denied, ka_peer_lost, ka_peer_ns;
u64 ka_peer_passive, ka_peer_ineligible, ka_peer_noload;

struct ka_reader_stamp ka_stamp;
/* Enrolment identifies real background tasks, never an action or a hint
 * that a task is actually runnable. Check that separately on every tick. */
u32 ka_load_tid[3];
u64 ka_load_birth[3];
SEC("fentry/ka_register_load")
int BPF_PROG(ka_enrol, struct rw_semaphore *sem, struct task_struct *load)
{
	if (!ka_peer_on || (u64)sem != ka_sem)
		return 0;
	u32 cpu = BPF_CORE_READ(load, thread_info.cpu);
	if (cpu < 1 || cpu > 2 || BPF_CORE_READ(load,nr_cpus_allowed) != 1 ||
	    BPF_CORE_READ(load,normal_prio) != 120)
		return 0;
	ka_load_birth[cpu] = BPF_CORE_READ(load,start_boottime);
	ka_load_tid[cpu] = BPF_CORE_READ(load,pid);
	return 0;
}
static __always_inline bool ka_competing(struct task_struct *p, struct ka_peer_event *e)
{
	u32 cpu = bpf_get_smp_processor_id();
	if (cpu < 1 || cpu > 2 || !ka_load_tid[cpu] || p->pid == ka_load_tid[cpu])
		return false;
	struct task_struct *load = bpf_task_from_pid(ka_load_tid[cpu]);
	if (!load)
		return false;
	bool ok = BPF_CORE_READ(load, start_boottime) == ka_load_birth[cpu] &&
		  BPF_CORE_READ(load, thread_info.cpu) == cpu &&
		  BPF_CORE_READ(load, nr_cpus_allowed) == 1 &&
		  BPF_CORE_READ(load, on_rq) == 1 && !BPF_CORE_READ(load, on_cpu) &&
		  BPF_CORE_READ(load, __state) == 0 && BPF_CORE_READ(load, prio) == 120 &&
		  BPF_CORE_READ(load, sched_class) == BPF_CORE_READ(p, sched_class);
	bpf_task_release(load);
	e->load_tid = ka_load_tid[cpu];
	e->load_birth = ka_load_birth[cpu];
	return ok;
}

struct {
	__uint(type, BPF_MAP_TYPE_ARRAY);
	__uint(max_entries, 2);
	__type(key, u32);
	__type(value, struct contention_info);
} ka_buckets SEC(".maps");

static __always_inline u64 ka_guard_addr(struct proj63_rwsem_reader *s)
{
	return (u64)__builtin_preserve_access_index(&s->guard);
}
static __always_inline struct proj63_rwsem_reader *ka_slot_1(struct proj63_rwsem_reader *s)
{
	return (void *)((u64)s + bpf_core_type_size(struct proj63_rwsem_reader));
}
static __always_inline bool ka_registered(struct proj63_rwsem_reader *s, struct task_struct *t)
{
	return t && BPF_CORE_READ(s, depth) == 1 && BPF_CORE_READ(s, task) == t &&
	       lc_owner(ka_guard_addr(s)) == t;
}

/* The public non-killable writer entry is the only way to arm a lease.
 * Current lab scope: one serialized writer, two stable, pinned readers.
 * Refuse any anonymous excess at entry, even if it later drains. */
SEC("fentry/down_write")
int BPF_PROG(ka_open_writer, struct rw_semaphore *sem)
{
	if (!ka_peer_on || (u64)sem != ka_sem)
		return 0;
	ka_readable = 0;
	__sync_fetch_and_add(&ka_wseq, 1);
	struct task_struct *w = (void *)bpf_get_current_task_btf();
	struct proj63_rwsem_reader *a = BPF_CORE_READ(sem, reader_pi);
	struct proj63_rwsem_reader *b = ka_slot_1(a);
	struct task_struct *x = BPF_CORE_READ(a, task);
	struct task_struct *y = BPF_CORE_READ(b, task);
	if (!a || x == y || !ka_registered(a, x) || !ka_registered(b, y) ||
	    (u32)BPF_CORE_READ(sem, rwbase.readers.counter) != 0x80000002U ||
	    !BPF_CORE_READ(sem,read_progress) || BPF_CORE_READ(sem,read_progress,assist) ||
	    BPF_CORE_READ(w, policy) != 1 || BPF_CORE_READ(w, normal_prio) != 19 ||
	    BPF_CORE_READ(w, prio) != 19) {
		__sync_fetch_and_add(&ka_peer_ineligible, 1);
		return 0;
	}
	ka_stamp.writer = BPF_CORE_READ(w,pid);
	ka_stamp.writer_birth = BPF_CORE_READ(w,start_boottime);
	ka_stamp.owner[0] = BPF_CORE_READ(x,pid);
	ka_stamp.owner[1] = BPF_CORE_READ(y,pid);
	ka_stamp.owner_birth[0] = BPF_CORE_READ(x,start_boottime);
	ka_stamp.owner_birth[1] = BPF_CORE_READ(y,start_boottime);
	__sync_fetch_and_add(&ka_peer_armed, 1);
	__sync_lock_test_and_set(&ka_readable, ka_wseq);
	return 0;
}
SEC("fexit/down_write")
int BPF_PROG(ka_close_writer, struct rw_semaphore *sem)
{
	if (ka_peer_on && (u64)sem == ka_sem)
		ka_readable = 0;
	return 0;
}
SEC("fentry/up_read")
int BPF_PROG(ka_close_reader, struct rw_semaphore *sem)
{
	if (ka_peer_on && (u64)sem == ka_sem)
		ka_readable = 0;
	return 0;
}

/* Validate ownership and W's actual edge from scratch at decision time.
 * The donor remains W. No artificial edge is ever published for its peer. */
static __always_inline bool ka_guard_live(struct task_struct *p, u32 id,
					  struct ka_peer_event *e)
{
	/* Bound both CO-RE snapshot indexes explicitly after register spills. */
	u32 partner = id ^ 1U;
	barrier_var(id);
	barrier_var(partner);
	if (id > 1 || partner > 1)
		return false;
	struct rw_semaphore *sem = (void *)ka_sem;
	struct proj63_rwsem_reader *a = BPF_CORE_READ(sem, reader_pi);
	struct proj63_rwsem_reader *b = ka_slot_1(a);
	struct proj63_rwsem_reader *peer = id ? b : a;
	struct proj63_rwsem_reader *first = id ? a : b;
	struct task_struct *q = BPF_CORE_READ(first, task);
	u64 g = ka_guard_addr(first);
	struct task_struct *w = lc_owner((u64)__builtin_preserve_access_index(&sem->rwbase.rtmutex));
	if (!w || !q || p == q || !a || BPF_CORE_READ(sem, rwbase.readers.counter) != 2 ||
	    !ka_registered(peer, p) || !ka_registered(first, q) ||
	    BPF_CORE_READ(sem,read_progress,assist) || BPF_CORE_READ(q,prio) != 19 ||
	    BPF_CORE_READ(q,pi_top_task) != w || BPF_CORE_READ(q,normal_prio) != 120 ||
	    BPF_CORE_READ(w,prio) != 19 || BPF_CORE_READ(w,policy) != 1 ||
	    BPF_CORE_READ(w,pid) != ka_stamp.writer ||
	    BPF_CORE_READ(w,start_boottime) != ka_stamp.writer_birth)
		return false;
	struct rt_mutex_waiter *blocked = BPF_CORE_READ(w, pi_blocked_on);
	if (!blocked || BPF_CORE_READ(blocked,task) != w ||
	    (u64)BPF_CORE_READ(blocked,lock) != g || BPF_CORE_READ(q,pid) != ka_stamp.owner[partner] ||
	    BPF_CORE_READ(q,start_boottime) != ka_stamp.owner_birth[partner] ||
	    BPF_CORE_READ(p,start_boottime) != ka_stamp.owner_birth[id] ||
	    p->prio != 120 || p->normal_prio != 120)
		return false;
	e->sem = ka_sem;
	e->primary_guard = g;
	e->peer_guard = ka_guard_addr(peer);
	e->writer = ka_stamp.writer;
	e->writer_birth = ka_stamp.writer_birth;
	e->primary = ka_stamp.owner[partner];
	e->primary_birth = ka_stamp.owner_birth[partner];
	e->peer = p->pid;
	e->peer_birth = ka_stamp.owner_birth[id];
	e->cpu = bpf_get_smp_processor_id();
	e->peer_prio = p->prio;
	e->primary_prio = BPF_CORE_READ(q,prio);
	return true;
}

static __always_inline void ka_peer_tick(struct task_struct *p)
{
	if (!ka_peer_on || !ka_readable || p->prio != 120 || p->nr_cpus_allowed != 1 ||
	    p->scx.slice > 5000000 || !p->scx.slice)
		return;
	u32 id = p->pid == ka_stamp.owner[0] ? 0 : 1;
	barrier_var(id);
	if (id > 1 || ka_stamp.owner[id] != p->pid)
		return;
	u64 epoch = ka_readable;
	s32 local = scx_bpf_dsq_nr_queued(SCX_DSQ_LOCAL_ON | (u64)bpf_get_smp_processor_id());
	struct ka_peer_event e = { .epoch = epoch, .queued = local };
	if (local <= 0 || !ka_competing(p, &e)) {
		__sync_fetch_and_add(&ka_peer_noload, 1);
		return;
	}
	if (!epoch || !ka_guard_live(p,id,&e))
		return;
	struct contention_info *info = bpf_map_lookup_elem(&ka_buckets,&id);
	if (!info)
		return;
	/* Linearize the one allowed decision against either public up_read
	 * and down_write return. The owner of the current slice is this task.
	 * Unused credit doesn't survive the next dispatch. */
	if (__sync_val_compare_and_swap(&ka_readable, epoch, 0) != epoch)
		return;
	if (ka_peer_claim == epoch) {
		__sync_fetch_and_add(&ka_peer_invalid, 1);
		return;
	}
	ka_peer_claim = epoch;
	__sync_fetch_and_add(&ka_peer_candidates, 1);
	e.ns = bpf_ktime_get_ns();
	e.before = p->scx.slice;
	if (!ka_do_slice) {
		__sync_fetch_and_add(&ka_peer_passive, 1);
	} else {
		/* Reuse all three original buckets and their counters. Keep the
		 * task balance across requests on this fixed reader slot. */
		info->active_key = lock_kernel_rwsem_key(ka_sem);
		u64 grant = short_boost_grant_ns();
		if (!boost_budget_allowed(info,e.ns,grant)) {
			e.action = 1;
			__sync_fetch_and_add(&ka_peer_denied, 1);
		} else {
			apply_owner_boost_budget(p,grant,short_boost_cap_ns());
			e.action = 2;
			__sync_fetch_and_add(&ka_peer_granted, 1);
			__sync_fetch_and_add(&ka_peer_ns, p->scx.slice - e.before);
			if (p->scx.slice <= e.before || p->scx.slice - e.before > grant ||
			    e.primary_prio != 19 || p->prio != 120)
				__sync_fetch_and_add(&ka_peer_invalid, 1);
			account_successful_boost(info,BOOST_KIND_SHORT,e.ns);
		}
	}
	e.after = p->scx.slice;
	e.end = bpf_ktime_get_ns();
	e.tokens = info->task_budget_tokens_ns;
	if (mutex_pi_trace && bpf_ringbuf_output(&mutex_pi_events,&e,sizeof(e),0))
		__sync_fetch_and_add(&ka_peer_lost, 1);
}
#else
#define ka_peer_tick(p) ((void)0)
#endif
