/* SPDX-License-Identifier: GPL-2.0 */
#include <scx/lockcoop_rwsem_pi.h>
struct rwbase_rt___lc { atomic_t readers; struct rt_mutex_base rtmutex; } __attribute__((preserve_access_index));
struct proj63_rwsem_reader___lc {
	struct rt_mutex_base guard;
	struct task_struct *task;
	unsigned long depth;
} __attribute__((preserve_access_index));
struct rw_semaphore___lc_pi {
	struct rwbase_rt___lc rwbase;
	struct proj63_rwsem_reader___lc *reader_pi;
} __attribute__((preserve_access_index));
struct rw_semaphore___lc_native { atomic_long_t count, owner; } __attribute__((preserve_access_index));

struct lc_rw_call { u64 sem, start; u32 mode; };
struct lc_rw_edge {
	u64 sem, backend, owner_start, waiter_start;
	u32 owner, waiter, role, mode;
	u64 generation;
	u32 accounted, pad;
};
#define LC_RW_MAP(name, type_) struct { __uint(type, BPF_MAP_TYPE_LRU_HASH); __uint(max_entries, 4096); __type(key, u32); __type(value, type_); } name SEC(".maps")
LC_RW_MAP(rwsem_pi_calls, struct lc_rw_call);
/* Every charged edge must survive until its own end. Fail closed at the
 * capacity bound instead of evicting another task's outstanding charge. */
struct { __uint(type,BPF_MAP_TYPE_HASH); __uint(max_entries,4096);
 __type(key,u32); __type(value,struct lc_rw_edge); } rwsem_pi_waits SEC(".maps");
LC_RW_MAP(rwsem_pi_history, struct lc_rw_edge);
struct lc_rw_holder { u64 sem, start, backend; u32 tid, pad; };
/* One compare/exchange proves both the hold generation and its live count.
 * The waits map admits 4096 charged edges. The low 13 bits fit that bound. */
#define LC_RW_COUNT_BITS 13
#define LC_RW_COUNT_MASK ((1ULL << LC_RW_COUNT_BITS)-1)
struct lc_rw_count { u64 word; };
u64 rwsem_pi_generation, rwsem_pi_pressure_fault;
static __always_inline void lc_rw_fault(void)
{
 __sync_fetch_and_or(&rwsem_pi_pressure_fault,1);
}
struct { __uint(type,BPF_MAP_TYPE_LRU_HASH); __uint(max_entries,4096);
  __type(key,struct lc_rw_holder); __type(value,struct lc_rw_count); } rwsem_pi_pressure SEC(".maps");
struct { __uint(type, BPF_MAP_TYPE_RINGBUF); __uint(max_entries, 1<<20); } rwsem_pi_events SEC(".maps");
u64 rwsem_pi_lost, rwsem_pi_map_fail, rwsem_pi_donations, rwsem_pi_restores, rwsem_pi_replacements;
u64 rwsem_pi_skipped_match, rwsem_pi_skipped_class, rwsem_pi_stale_owner;

static __always_inline void lc_rw_emit(u32 kind, u32 site, const struct lc_rw_edge *e, u32 donor,
				       u64 before, u64 after, int result)
{
	if (!rwsem_pi_trace) return;
	struct lc_rw_event out = { .ns=bpf_ktime_get_ns(), .kind=kind, .site=site,
		.sem=e->sem, .backend=e->backend, .owner=e->owner, .waiter=e->waiter,
		.role=e->role, .mode=e->mode, .donor=donor, .before=before, .after=after, .result=result };
	if (bpf_ringbuf_output(&rwsem_pi_events, &out, sizeof(out), 0))
		__sync_fetch_and_add(&rwsem_pi_lost, 1);
}

static __always_inline bool lc_rw_rt(void)
{
	return bpf_core_field_exists(((struct rw_semaphore___lc_pi *)0)->rwbase);
}
static __always_inline u64 lc_rw_gate(u64 sem)
{
	if (!lc_rw_rt()) return sem;
	return sem + __builtin_preserve_field_info(((struct rw_semaphore___lc_pi *)0)->rwbase.rtmutex,
						 BPF_FIELD_BYTE_OFFSET);
}
static __always_inline struct task_struct *lc_rw_rt_owner(u64 lock)
{
	return (void *)((u64)BPF_CORE_READ((struct rt_mutex_base *)lock, owner) & ~1ULL);
}
static __always_inline struct task_struct *lc_rw_writer(u64 sem)
{
	if (lc_rw_rt()) {
		struct rw_semaphore___lc_pi *s = (void *)sem;
		if (BPF_CORE_READ(s, rwbase.readers.counter) != (1U << 30))
			return NULL;
		return lc_rw_rt_owner(lc_rw_gate(sem));
	}
	struct rw_semaphore___lc_native *s = (void *)sem;
	unsigned long owner = BPF_CORE_READ(s, owner.counter);
	if (!(BPF_CORE_READ(s, count.counter) & 1) || owner & 1)
		return NULL;
	return (void *)(owner & ~3UL);
}
static __always_inline struct proj63_rwsem_reader___lc *lc_rw_slot(u64 sem, int index)
{
	struct rw_semaphore___lc_pi *s=(void *)sem;
	if (!bpf_core_field_exists(s->reader_pi)) return NULL;
	struct proj63_rwsem_reader___lc *bank=BPF_CORE_READ(s,reader_pi);
	if (!bank) return NULL;
	return (void *)((u64)bank + index * bpf_core_type_size(struct proj63_rwsem_reader___lc));
}
static __always_inline u64 lc_rw_guard(struct proj63_rwsem_reader___lc *slot)
{
	return (u64)slot + __builtin_preserve_field_info(((struct proj63_rwsem_reader___lc *)0)->guard,
						       BPF_FIELD_BYTE_OFFSET);
}
static __always_inline struct task_struct *lc_rw_slot_owner(struct proj63_rwsem_reader___lc *s)
{
	if (!s) return NULL;
	struct task_struct *task = BPF_CORE_READ(s,task);
	return task && lc_rw_rt_owner(lc_rw_guard(s)) == task ? task : NULL;
}
static __always_inline struct task_struct *lc_rw_edge_owner(const struct lc_rw_edge *w)
{
	if (w->role == LC_RW_WRITER && lc_rw_gate(w->sem)==w->backend)
		return lc_rw_writer(w->sem);
	if (w->role == LC_RW_SLOT0 || w->role == LC_RW_SLOT1) {
		struct proj63_rwsem_reader___lc *slot=lc_rw_slot(w->sem,w->role-LC_RW_SLOT0);
		if (slot && lc_rw_guard(slot)==w->backend) return lc_rw_slot_owner(slot);
	}
	return NULL;
}
static __always_inline bool lc_rw_live(const struct lc_rw_edge *w, struct task_struct *owner,
					struct task_struct *donor)
{
	struct rt_mutex_waiter *blocked=BPF_CORE_READ(donor, pi_blocked_on);
	return w && blocked && (u64)BPF_CORE_READ(blocked,lock)==w->backend &&
		BPF_CORE_READ(blocked,task)==donor && w->owner==BPF_CORE_READ(owner,pid) &&
		w->owner_start==BPF_CORE_READ(owner,start_boottime) &&
		w->waiter==BPF_CORE_READ(donor,pid) && w->waiter_start==BPF_CORE_READ(donor,start_boottime) &&
		lc_rw_edge_owner(w)==owner;
}
static __always_inline void lc_rw_enter(struct rw_semaphore *sem, u32 mode)
{
	if (!rwsem_pi_enabled || !evidence_current_allowed()) return;
	u32 tid=current_tid();
	struct task_struct *p=(void *)bpf_get_current_task_btf();
	struct lc_rw_call call={.sem=(u64)sem,.mode=mode,.start=BPF_CORE_READ(p,start_boottime)};
	if (bpf_map_update_elem(&rwsem_pi_calls,&tid,&call,BPF_ANY))
		__sync_fetch_and_add(&rwsem_pi_map_fail,1);
}

/* Only an observed public acquisition creates a generation. A late attach or
 * an eviction is conservative. A waiter cannot charge a subsequent hold of
 * the same address by a task with the same pid. */
static __always_inline void lc_rw_new_hold(const struct lc_rw_call *c, u32 tid)
{
 struct task_struct *p=(void *)bpf_get_current_task_btf();
 u64 backend=0;
 if (c->mode==LOCK_MODE_WRITE && lc_rw_writer(c->sem)==p) backend=lc_rw_gate(c->sem);
 else {
#pragma unroll
  for (int i=0;i<2;i++) {
   struct proj63_rwsem_reader___lc *s=lc_rw_slot(c->sem,i);
   if (s && lc_rw_slot_owner(s)==p && BPF_CORE_READ(s,depth)==1) backend=lc_rw_guard(s);
  }
 }
 if (!backend) return;
 struct lc_rw_holder h={.sem=c->sem,.start=c->start,.backend=backend,.tid=tid};
 u64 epoch=__sync_fetch_and_add(&rwsem_pi_generation,1)+1;
 if (rwsem_pi_pressure_fault || !epoch || epoch>(~0ULL >> LC_RW_COUNT_BITS)) {
  lc_rw_fault();
  bpf_map_delete_elem(&rwsem_pi_pressure,&h);
  return;
 }
 struct lc_rw_count v={.word=epoch<<LC_RW_COUNT_BITS};
 if (bpf_map_update_elem(&rwsem_pi_pressure,&h,&v,BPF_ANY))
  __sync_fetch_and_add(&rwsem_pi_map_fail,1);
}
static __always_inline u64 lc_rw_charge(struct lc_rw_count *v)
{
 if (!v || rwsem_pi_pressure_fault) return 0;
 u64 old=v->word, tag=old&~LC_RW_COUNT_MASK;
 if (!tag) return 0;
#pragma unroll
 for (int i=0;i<8;i++) {
  if ((old&~LC_RW_COUNT_MASK)!=tag) return 0;
  if ((old&LC_RW_COUNT_MASK)>=4096) return 0;
  u64 seen=__sync_val_compare_and_swap(&v->word,old,old+1);
  if (seen==old) return tag;
  old=seen;
 }
 return 0; /* Not charged: generic pressure alone cannot authorize a grant. */
}
static __always_inline u32 lc_rw_uncharge(struct lc_rw_count *v,u64 tag)
{
 if (!v || !tag) return 0;
 u64 old=v->word;
#pragma unroll
 for (int i=0;i<8;i++) {
  if ((old&~LC_RW_COUNT_MASK)!=tag) return 0;
  u32 n=old&LC_RW_COUNT_MASK;
  if (!n) break;
  u64 seen=__sync_val_compare_and_swap(&v->word,old,old-1);
  if (seen==old) return n;
  old=seen;
 }
 /* An ambiguous decrement must never inflate later eligibility. Keep
  * observing, but decline further rwsem slices until the next attach. */
 lc_rw_fault();
 __sync_fetch_and_add(&rwsem_pi_map_fail,1);
 return 0;
}
static __always_inline void lc_rw_drop(struct lc_rw_edge *w)
{
 if (!w || !w->generation || __sync_val_compare_and_swap(&w->accounted,1,0)!=1) return;
 struct lc_rw_holder h={.sem=w->sem,.start=w->owner_start,.backend=w->backend,.tid=w->owner};
 struct lc_rw_count *v=bpf_map_lookup_elem(&rwsem_pi_pressure,&h);
 u32 old=lc_rw_uncharge(v,w->generation);
 /* Fix this object's legacy fan-in only on an unambiguous transition.
  * The decision point independently caps stale generic state with live. */
 struct contention_info *ci=bpf_map_lookup_elem(&contended_tasks,&h.tid);
 if (old && ci && ci->active_key.kind==LOCK_KEY_KERNEL_RWSEM &&
     ci->active_key.addr==h.sem)
  __sync_val_compare_and_swap(&ci->waiter_count,old,old-1);
}
SEC("raw_tp/contention_begin")
int lc_rwsem_begin(struct bpf_raw_tracepoint_args *ctx)
{
	u32 tid=current_tid(), flags=ctx->args[1];
	struct lc_rw_call *c=bpf_map_lookup_elem(&rwsem_pi_calls,&tid);
	if (!c) return 0;
	struct lc_rw_edge w={.sem=c->sem,.waiter=tid,.waiter_start=c->start,.mode=c->mode};
	u64 addr=ctx->args[0], gate=lc_rw_gate(w.sem);
	struct task_struct *owner=NULL;
	if ((!lc_rw_rt() && addr==w.sem && flags==(w.mode==LOCK_MODE_WRITE ? 4 : 2)) ||
	    (lc_rw_rt() && ((addr==gate && flags==8) ||
			     (addr==w.sem && flags==10 && w.mode==LOCK_MODE_READ)))) {
		w.role=LC_RW_WRITER; w.backend=gate; owner=lc_rw_writer(w.sem);
	} else if (lc_rw_rt() && flags==8 && w.mode==LOCK_MODE_WRITE) {
#pragma unroll
		for (int i=0;i<2;i++) {
			struct proj63_rwsem_reader___lc *s=lc_rw_slot(w.sem,i);
			if (s && addr==lc_rw_guard(s)) {
				w.backend=addr; w.role=LC_RW_SLOT0+i; owner=lc_rw_slot_owner(s);
				break;
			}
		}
	}
	if (!w.backend) {
		w.backend=addr;
		lc_rw_emit(LC_RW_REJECT,0,&w,0,gate,0,flags);
		return 0;
	}
	if (!owner) { w.role=LC_RW_ANONYMOUS; lc_rw_emit(LC_RW_UNOWNED,0,&w,0,0,0,flags); return 0; }
	w.owner=BPF_CORE_READ(owner,pid); w.owner_start=BPF_CORE_READ(owner,start_boottime);
	if (!w.owner || w.owner==tid) return 0;
	struct lc_rw_edge *prev=bpf_map_lookup_elem(&rwsem_pi_waits,&tid);
	if (prev && prev->accounted && prev->sem==w.sem && prev->backend==w.backend && prev->waiter_start==w.waiter_start &&
	    prev->owner==w.owner && prev->owner_start==w.owner_start) return 0;
	struct lock_key key=lock_kernel_rwsem_key(w.sem);
	struct waiter_info *other=bpf_map_lookup_elem(&waiters,&tid);
	if (other && !lock_key_equal(&other->key,&key)) { lc_rw_emit(LC_RW_REJECT,0,&w,0,other->key.addr,0,-1); return 0; }
	if (prev) lc_rw_drop(prev);
 struct lc_rw_holder h={.sem=w.sem,.start=w.owner_start,.backend=w.backend,.tid=w.owner};
 struct lc_rw_count *v=bpf_map_lookup_elem(&rwsem_pi_pressure,&h);
 w.generation=lc_rw_charge(v); w.accounted=!!w.generation;
 if (bpf_map_update_elem(&rwsem_pi_waits,&tid,&w,BPF_ANY)) {
  if (w.accounted) lc_rw_uncharge(v,w.generation);
  __sync_fetch_and_add(&rwsem_pi_map_fail,1); return 0;
 }
	struct owner_info *held=bpf_map_lookup_elem(&lock_owners,&key);
	int cpu=held && held->tid==w.owner ? held->cpu : -1;
	u32 state=BPF_CORE_READ(owner,on_cpu) ? OWNER_STATE_RUNNING :
		(BPF_CORE_READ(owner,on_rq) ? OWNER_STATE_RUNNABLE : OWNER_STATE_SLEEPING);
	/* Publish the verified wait witness before the generic boost charge. */
	lc_rw_emit(LC_RW_WAIT,0,&w,0,0,0,flags);
	add_waiter(tid,&key,w.owner,true,cpu,w.role==LC_RW_WRITER ? LOCK_SRC_RWSEM_WRITER : LOCK_SRC_PI_OWNER,state);
	if (cpu>=0) refresh_anchor(&key,w.owner,cpu,LOCK_SRC_RWSEM_WRITER,true,true);
	return 0;
}
SEC("raw_tp/contention_end")
int lc_rwsem_end(struct bpf_raw_tracepoint_args *ctx)
{
	u32 tid=current_tid();
	struct lc_rw_edge *w=bpf_map_lookup_elem(&rwsem_pi_waits,&tid);
	if (w && (ctx->args[0]==w->backend || (w->mode==LOCK_MODE_READ && w->role==LC_RW_WRITER && ctx->args[0]==w->sem))) {
		/* Inner spin/wait-lock contention can finish at the same numeric
		 * address. A zero is diagnostic only; the public return or the next
		 * verified guard retires a successful edge. */
		if ((int)ctx->args[1]<0) lc_rw_drop(w);
		lc_rw_emit(LC_RW_END,0,w,0,0,0,(int)ctx->args[1]);
	}
	return 0;
}
SEC("raw_tp/sched_pi_setprio")
int lc_rwsem_priority(struct bpf_raw_tracepoint_args *ctx)
{
	struct task_struct *p=(void *)ctx->args[0], *donor=(void *)ctx->args[1];
	u32 owner=BPF_CORE_READ(p,pid), tid=donor ? BPF_CORE_READ(donor,pid) : 0;
	int old=BPF_CORE_READ(p,prio), normal=BPF_CORE_READ(p,normal_prio);
	struct lc_rw_edge *hist=bpf_map_lookup_elem(&rwsem_pi_history,&owner);
	if (hist) {
		if (hist->owner_start==BPF_CORE_READ(p,start_boottime)) {
			if (donor) __sync_fetch_and_add(&rwsem_pi_replacements,1);
			else __sync_fetch_and_add(&rwsem_pi_restores,1);
			lc_rw_emit(donor ? LC_RW_REPLACED : LC_RW_RESTORE,0,hist,tid,old,
				   donor ? BPF_CORE_READ(donor,prio) : normal,0);
		}
		bpf_map_delete_elem(&rwsem_pi_history,&owner);
	}
	if (!donor) return 0;
	struct lc_rw_edge *w=bpf_map_lookup_elem(&rwsem_pi_waits,&tid);
	if (!lc_rw_live(w,p,donor)) return 0;
	int inherited=BPF_CORE_READ(donor,prio);
	if (inherited>=0 && inherited<100 && inherited<normal) {
		__sync_fetch_and_add(&rwsem_pi_donations,1);
		if (bpf_map_update_elem(&rwsem_pi_history,&owner,w,BPF_ANY))
			__sync_fetch_and_add(&rwsem_pi_map_fail,1);
		lc_rw_emit(LC_RW_DONATE,0,w,tid,old,inherited,0);
	}
	return 0;
}
static __always_inline void lc_rw_return(u32 tid,int result)
{
	struct lc_rw_call *c=bpf_map_lookup_elem(&rwsem_pi_calls,&tid);
	struct lc_rw_edge *w=bpf_map_lookup_elem(&rwsem_pi_waits,&tid);
	if (w && w->waiter_start==BPF_CORE_READ((struct task_struct *)bpf_get_current_task_btf(),start_boottime))
  lc_rw_drop(w);
 if (c && w && c->sem==w->sem && c->start==w->waiter_start) {
		struct task_struct *owner=lc_rw_writer(w->sem);
		lc_rw_emit(LC_RW_RETURN,0,w,0,0,owner ? BPF_CORE_READ(owner,pid) : 0,result);
	}
	if (c && !result) lc_rw_new_hold(c,tid);
	bpf_map_delete_elem(&rwsem_pi_waits,&tid);
	bpf_map_delete_elem(&rwsem_pi_calls,&tid);
}
static __always_inline void lc_rw_unlock(struct rw_semaphore *sem)
{
	u32 tid=current_tid(); u64 addr=(u64)sem;
	struct lock_key key=lock_kernel_rwsem_key(addr);
	struct task_struct *p=(void *)bpf_get_current_task_btf();
	struct lc_rw_holder h={.sem=addr,.start=BPF_CORE_READ(p,start_boottime),.backend=lc_rw_gate(addr),.tid=tid};
	if (lc_rw_writer(addr)==p) {
		bpf_map_delete_elem(&rwsem_pi_pressure,&h);
		/* Original release handles remembered write owners. */
		struct owner_info *held=bpf_map_lookup_elem(&lock_owners,&key);
		if (!held || held->tid!=tid) mark_owner_unlock(tid,&key,bpf_ktime_get_ns());
	} else {
#pragma unroll
		for (int i=0;i<2;i++) {
			struct proj63_rwsem_reader___lc *s=lc_rw_slot(addr,i);
			if (s && lc_rw_slot_owner(s)==p && BPF_CORE_READ(s,depth)==1) {
				h.backend=lc_rw_guard(s);
				bpf_map_delete_elem(&rwsem_pi_pressure,&h);
				mark_owner_unlock(tid,&key,bpf_ktime_get_ns());
			}
		}
	}
	struct lc_rw_edge *w=bpf_map_lookup_elem(&rwsem_pi_history,&tid);
	if (w && w->sem==addr) lc_rw_emit(LC_RW_RELEASE,0,w,0,0,0,0);
}
/* Downgrade ends the eligible write epoch. The resulting read interval is
 * advisory-only unless witnessed by a public acquisition under our contract. */
SEC("kprobe/downgrade_write")
int BPF_KPROBE(lc_rwsem_downgrade, struct rw_semaphore *sem)
{
 if (rwsem_pi_enabled) lc_rw_unlock(sem);
 return 0;
}
static __always_inline bool lc_rw_candidate(struct task_struct *p,const struct lock_key *key,u32 site)
{
	u32 tid=BPF_CORE_READ(p,pid);
	struct lc_rw_edge e={.sem=key->addr,.owner=tid,.backend=lc_rw_gate(key->addr),.role=LC_RW_WRITER};
	bool held=lc_rw_writer(key->addr)==p;
#pragma unroll
	for (int i=0;i<2;i++) {
		struct proj63_rwsem_reader___lc *s=lc_rw_slot(key->addr,i);
		if (!held && s && lc_rw_slot_owner(s)==p) { e.role=LC_RW_SLOT0+i; e.backend=lc_rw_guard(s); held=true; }
	}
	if (!held) {
		__sync_fetch_and_add(&rwsem_pi_stale_owner,1);
		lc_rw_emit(LC_RW_REJECT,site,&e,0,0,0,-2); return true;
	}
	struct task_struct *top=BPF_CORE_READ(p,pi_top_task);
	if (top) {
		u32 hi=BPF_CORE_READ(top,pid); struct lc_rw_edge *w=bpf_map_lookup_elem(&rwsem_pi_waits,&hi);
		struct lc_rw_edge *hist=bpf_map_lookup_elem(&rwsem_pi_history,&tid);
		if (w && hist && hist->waiter==hi && hist->waiter_start==w->waiter_start &&
		    hist->owner_start==w->owner_start && hist->sem==key->addr && w->sem==key->addr &&
		    hist->backend==w->backend && lc_rw_live(w,p,top)) {
			__sync_fetch_and_add(&rwsem_pi_skipped_match,1);
			lc_rw_emit(LC_RW_SKIP_MATCH,site,w,hi,0,0,BPF_CORE_READ(top,prio)); return true;
		}
	}
	struct lc_rw_holder h={.sem=key->addr,.start=BPF_CORE_READ(p,start_boottime),.backend=e.backend,.tid=tid};
 struct lc_rw_count *v=bpf_map_lookup_elem(&rwsem_pi_pressure,&h);
 struct contention_info *ci=bpf_map_lookup_elem(&contended_tasks,&tid);
 u32 live=v && !rwsem_pi_pressure_fault ? v->word&LC_RW_COUNT_MASK : 0;
 if (!live || !ci || !lock_key_equal(key,&ci->active_key) || ci->waiter_count>live) {
  lc_rw_emit(LC_RW_REJECT,site,&e,0,live,ci ? ci->waiter_count : 0,-3);
  return true;
 }
 int prio=BPF_CORE_READ(p,prio);
	if (prio<100) {
		__sync_fetch_and_add(&rwsem_pi_skipped_class,1);
		lc_rw_emit(LC_RW_SKIP_RT,site,&e,0,0,0,prio); return true;
	}
	return false;
}
static __always_inline void lc_rw_slice(struct task_struct *p,const struct lock_key *key,u32 site,u64 before,u64 after)
{
	if (!rwsem_pi_trace || before>=after) return;
	struct lc_rw_edge e={.sem=key->addr,.owner=BPF_CORE_READ(p,pid),.backend=lc_rw_gate(key->addr),.role=LC_RW_WRITER};
	if (lc_rw_writer(e.sem)!=p) {
		e.role=LC_RW_ANONYMOUS;
#pragma unroll
		for (int i=0;i<2;i++) {
			struct proj63_rwsem_reader___lc *s=lc_rw_slot(e.sem,i);
			if (s && lc_rw_slot_owner(s)==p) { e.role=LC_RW_SLOT0+i; e.backend=lc_rw_guard(s); }
		}
	}
	lc_rw_emit(LC_RW_SLICE,site,&e,0,before,after,BPF_CORE_READ(p,prio));
}
