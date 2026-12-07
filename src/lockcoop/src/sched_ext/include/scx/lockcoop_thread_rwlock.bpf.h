/* SPDX-License-Identifier: GPL-2.0 */
/* Explicit thread API only. Direct rwlock_t, IRQ and BH calls have no scope. */
struct proj63_thread_rwlock___lc_pi { struct rw_semaphore___lc_pi backend; } __attribute__((preserve_access_index));
struct lc_t_native_backend { struct qrwlock raw_lock; } __attribute__((preserve_access_index));
struct proj63_thread_rwlock___lc_spin { struct lc_t_native_backend backend; } __attribute__((preserve_access_index));
struct lc_t_call { u64 key, birth; u32 mode, inner; };
struct lc_t_hold { u64 birth; u32 tid, pad; };
#define LC_T_MAP(name,kt,vt) struct { __uint(type,BPF_MAP_TYPE_HASH); __uint(max_entries,4096); __type(key,kt); __type(value,vt); } name SEC(".maps")
LC_T_MAP(typed_calls,u32,struct lc_t_call);
LC_T_MAP(typed_holds,u64,struct lc_t_hold);
LC_T_MAP(typed_waits,u32,struct lc_rw_edge);
LC_T_MAP(typed_history,u32,struct lc_rw_edge);
struct { __uint(type,BPF_MAP_TYPE_RINGBUF); __uint(max_entries,1<<20); } typed_events SEC(".maps");
u64 typed_lost,typed_failed,typed_wait_count,typed_spin_count,typed_donations,typed_restores,typed_replacements,typed_slice_count;
static __always_inline bool lc_t_pi(void)
{
 return bpf_core_field_exists(((struct proj63_thread_rwlock___lc_pi *)0)->backend.rwbase);
}
static __always_inline u64 lc_t_backend(u64 key)
{
 if (lc_t_pi()) return lc_rw_gate(key);
 return key+__builtin_preserve_field_info(((struct proj63_thread_rwlock___lc_spin *)0)->backend.raw_lock,BPF_FIELD_BYTE_OFFSET);
}
static __always_inline struct lock_key lc_t_key(u64 addr)
{
 struct lock_key k=lock_kernel_rwsem_key(addr);k.kind=LOCK_KEY_THREAD_RWLOCK;return k;
}
static __always_inline void lc_t_emit(u32 kind,u32 site,const struct lc_rw_edge *e,u32 donor,u64 before,u64 after,int result)
{
 if (!typed_pi_trace) return;
 struct lc_rw_event v={.ns=bpf_ktime_get_ns(),.kind=kind,.site=site,.sem=e->sem,.backend=e->backend,.role=e->role,.mode=e->mode,.owner=e->owner,.waiter=e->waiter,.donor=donor,.before=before,.after=after,.result=result};
 if(bpf_ringbuf_output(&typed_events,&v,sizeof(v),0)) __sync_fetch_and_add(&typed_lost,1);
}
static __always_inline bool lc_t_reader_inner(u64 sem,u32 mode,bool exiting)
{
 if(!typed_pi_enabled || mode!=LOCK_MODE_READ)return false;
 u32 tid=current_tid();struct lc_t_call *c=bpf_map_lookup_elem(&typed_calls,&tid);
 if(!c || c->mode!=mode)return false;
 if(exiting) {if(!c->inner)return false;c->inner=0;return true;}
 if(!lc_t_pi() || c->key!=sem)return false;
 c->inner=1;return true;
}
static __always_inline int lc_t_enter(void *outer,u32 mode)
{
 if(!typed_pi_enabled || !evidence_current_allowed())return 0;
 u32 tid=current_tid();struct task_struct *p=(void *)bpf_get_current_task_btf();
 struct lc_t_call c={.key=(u64)outer,.mode=mode,.birth=BPF_CORE_READ(p,start_boottime)};
 if(bpf_map_update_elem(&typed_calls,&tid,&c,BPF_NOEXIST))__sync_fetch_and_add(&typed_failed,1);
 return 0;
}
static __always_inline int lc_t_exit(u32 mode)
{
 u32 tid=current_tid();struct lc_t_call *c=bpf_map_lookup_elem(&typed_calls,&tid);
 if(!c||c->mode!=mode)return 0;
 u64 key=c->key;
 struct lc_rw_edge *e=bpf_map_lookup_elem(&typed_waits,&tid);
 if(e&&e->sem==key&&e->waiter_start==c->birth) {
  struct task_struct *actual=lc_t_pi()?lc_rw_writer(key):NULL;
  lc_t_emit(LC_RW_RETURN,0,e,0,0,lc_t_pi()?(actual?BPF_CORE_READ(actual,pid):0):(mode==LOCK_MODE_WRITE?tid:0),0);
  struct waiter_info *wi=bpf_map_lookup_elem(&waiters,&tid);
  if(wi&&wi->key.kind==LOCK_KEY_THREAD_RWLOCK&&wi->key.addr==key&&wi->owner_tid==e->owner)remove_waiter_value(tid,wi);
  bpf_map_delete_elem(&typed_waits,&tid);
 }
 if(mode==LOCK_MODE_WRITE) {
  struct lc_t_hold h={.tid=tid,.birth=c->birth};
  if(!lc_t_pi() || lc_rw_writer(key)==(void *)bpf_get_current_task_btf())
   if(bpf_map_update_elem(&typed_holds,&key,&h,BPF_ANY))__sync_fetch_and_add(&typed_failed,1);
 }
 bpf_map_delete_elem(&typed_calls,&tid);return 0;
}
static __always_inline int lc_t_unlock(void *outer)
{
 u64 key=(u64)outer;u32 tid=current_tid();struct task_struct *p=(void *)bpf_get_current_task_btf();
 struct lc_t_hold *h=bpf_map_lookup_elem(&typed_holds,&key);
 if(!h||h->tid!=tid||h->birth!=BPF_CORE_READ(p,start_boottime))return 0;
 if(lc_t_pi() && lc_rw_writer(key)!=p)return 0;
 struct lc_rw_edge *hist=bpf_map_lookup_elem(&typed_history,&tid);
 if(hist&&hist->sem==key)lc_t_emit(LC_RW_RELEASE,0,hist,0,0,0,0);
 struct lock_key k=lc_t_key(key);mark_owner_unlock(tid,&k,bpf_ktime_get_ns());
 bpf_map_delete_elem(&typed_holds,&key);return 0;
}
SEC("kprobe/proj63_thread_read_lock") int BPF_KPROBE(lc_t_read_in, void *l) {return lc_t_enter(l,LOCK_MODE_READ);}
SEC("kretprobe/proj63_thread_read_lock") int BPF_KRETPROBE(lc_t_read_out) {return lc_t_exit(LOCK_MODE_READ);}
SEC("kprobe/proj63_thread_write_lock") int BPF_KPROBE(lc_t_write_in, void *l) {return lc_t_enter(l,LOCK_MODE_WRITE);}
SEC("kretprobe/proj63_thread_write_lock") int BPF_KRETPROBE(lc_t_write_out) {return lc_t_exit(LOCK_MODE_WRITE);}
SEC("kprobe/proj63_thread_write_unlock") int BPF_KPROBE(lc_t_write_release, void *l) {return lc_t_unlock(l);}

static __always_inline int lc_t_spin(void *lock,u32 mode)
{
 if(lc_t_pi())return 0;
 u32 tid=current_tid();struct lc_t_call *c=bpf_map_lookup_elem(&typed_calls,&tid);
 if(!c||c->mode!=mode||lc_t_backend(c->key)!=(u64)lock)return 0;
 struct lc_t_hold *h=bpf_map_lookup_elem(&typed_holds,&c->key);
 struct lc_rw_edge e={.sem=c->key,.backend=(u64)lock,.waiter=tid,.waiter_start=c->birth,.mode=mode};
 if(h){e.owner=h->tid;e.owner_start=h->birth;e.role=LC_RW_WRITER;}
 long added=bpf_map_update_elem(&typed_waits,&tid,&e,BPF_NOEXIST);
 if(added){if(added!=-17) __sync_fetch_and_add(&typed_failed,1);return 0;} /* -EEXIST is a duplicate slow entry */
 __sync_fetch_and_add(&typed_spin_count,1);lc_t_emit(13,0,&e,0,0,0,mode==LOCK_MODE_READ?3:5);
 return 0; /* A contended native spin is never a schedulable PI window. */
}
SEC("raw_tp/contention_begin") int lc_t_begin(struct bpf_raw_tracepoint_args *ctx)
{
 u32 tid=current_tid(),flags=ctx->args[1];
 if(!lc_t_pi()){
  if(flags==3 || flags==5) return lc_t_spin((void *)ctx->args[0],flags==3?LOCK_MODE_READ:LOCK_MODE_WRITE);
  return 0;
 }struct lc_t_call *c=bpf_map_lookup_elem(&typed_calls,&tid);
 if(!c)return 0;
 u64 k=c->key,backend=lc_t_backend(k),addr=ctx->args[0];
 if(addr==k && flags==12 && c->mode==LOCK_MODE_WRITE) {
  struct lc_rw_edge anon={.sem=k,.backend=backend,.mode=c->mode,.waiter=tid,.waiter_start=c->birth};
  lc_t_emit(LC_RW_UNOWNED,0,&anon,0,0,0,flags);return 0;
 }
 if(!((addr==backend&&flags==8)||(addr==k&&flags==10&&c->mode==LOCK_MODE_READ)))return 0;
 struct lc_rw_edge e={.sem=k,.backend=backend,.waiter=tid,.waiter_start=c->birth,.mode=c->mode,.role=LC_RW_WRITER};
 struct task_struct *owner=lc_rw_writer(k);struct lc_t_hold *h=bpf_map_lookup_elem(&typed_holds,&k);
 if(!owner||!h||h->tid!=BPF_CORE_READ(owner,pid)||h->birth!=BPF_CORE_READ(owner,start_boottime)) {
  e.role=0;lc_t_emit(LC_RW_UNOWNED,0,&e,0,0,0,flags);return 0;
 }
 e.owner=h->tid;e.owner_start=h->birth;
 if(tid==e.owner||bpf_map_lookup_elem(&typed_waits,&tid))return 0;
 struct lock_key key=lc_t_key(k);struct waiter_info *old=bpf_map_lookup_elem(&waiters,&tid);
 if(old&&!lock_key_equal(&old->key,&key)) {lc_t_emit(LC_RW_REJECT,0,&e,0,0,0,-1);return 0;}
 if(bpf_map_update_elem(&typed_waits,&tid,&e,BPF_NOEXIST)){__sync_fetch_and_add(&typed_failed,1);return 0;}
 u32 state=BPF_CORE_READ(owner,on_cpu)?OWNER_STATE_RUNNING:(BPF_CORE_READ(owner,on_rq)?OWNER_STATE_RUNNABLE:OWNER_STATE_SLEEPING);
 /* The public scope, backend, live writer and typed_waits insertion have
  * all succeeded. Record this genuine wait before making its pressure
  * visible to a scheduler tick on the owner's CPU. */
 lc_t_emit(LC_RW_WAIT,0,&e,0,0,0,flags);
 add_waiter(tid,&key,e.owner,true,-1,LOCK_SRC_RWSEM_WRITER,state);
 __sync_fetch_and_add(&typed_wait_count,1);
 return 0;
}
/* Same address may also generate an inner spin-lock end. These raw records
 * are supplemental; the public return determines the operation's result. */
SEC("raw_tp/contention_end") int lc_t_end(struct bpf_raw_tracepoint_args *ctx)
{
 u32 tid=current_tid();struct lc_rw_edge *w=bpf_map_lookup_elem(&typed_waits,&tid);
 if(w && ((u64)ctx->args[0]==w->backend || (w->mode==LOCK_MODE_READ&&(u64)ctx->args[0]==w->sem)))
  lc_t_emit(LC_RW_END,0,w,0,0,0,(int)ctx->args[1]);
 return 0;
}
SEC("raw_tp/sched_pi_setprio") int lc_t_priority(struct bpf_raw_tracepoint_args *ctx)
{
 if(!lc_t_pi())return 0;
 struct task_struct *p=(void *)ctx->args[0],*d=(void *)ctx->args[1];
 u32 tid=BPF_CORE_READ(p,pid),hi=d?BPF_CORE_READ(d,pid):0;int prio=BPF_CORE_READ(p,prio),base=BPF_CORE_READ(p,normal_prio);
 struct lc_rw_edge *hist=bpf_map_lookup_elem(&typed_history,&tid);
 if(hist) {
  if(hist->owner_start==BPF_CORE_READ(p,start_boottime)){
   if(d)__sync_fetch_and_add(&typed_replacements,1);else __sync_fetch_and_add(&typed_restores,1);
   lc_t_emit(d?LC_RW_REPLACED:LC_RW_RESTORE,0,hist,hi,prio,d?BPF_CORE_READ(d,prio):base,0);
  }bpf_map_delete_elem(&typed_history,&tid);
 }
 if(!d)return 0;
 struct lc_rw_edge *w=bpf_map_lookup_elem(&typed_waits,&hi);
 if(!lc_rw_live(w,p,d))return 0;
 int inherited=BPF_CORE_READ(d,prio);if(inherited<0||inherited>=100||inherited>=base)return 0;
 if(bpf_map_update_elem(&typed_history,&tid,w,BPF_ANY))__sync_fetch_and_add(&typed_failed,1);
 __sync_fetch_and_add(&typed_donations,1);lc_t_emit(LC_RW_DONATE,0,w,hi,prio,inherited,0);return 0;
}
static __always_inline bool lc_t_candidate(struct task_struct *p,const struct lock_key *k,u32 site)
{
 if(!lc_t_pi())return true;
 u32 tid=BPF_CORE_READ(p,pid);u64 addr=k->addr;struct lc_t_hold *h=bpf_map_lookup_elem(&typed_holds,&addr);
 struct lc_rw_edge e={.sem=addr,.backend=lc_t_backend(addr),.owner=tid,.role=LC_RW_WRITER};
 if(!h||h->tid!=tid||h->birth!=BPF_CORE_READ(p,start_boottime)||lc_rw_writer(addr)!=p) {
  lc_t_emit(LC_RW_REJECT,site,&e,0,0,0,-2);return true;
 }
 struct task_struct *top=BPF_CORE_READ(p,pi_top_task);int prio=BPF_CORE_READ(p,prio);
 if(top && prio<100){
  u32 hi=BPF_CORE_READ(top,pid);struct lc_rw_edge *w=bpf_map_lookup_elem(&typed_waits,&hi);
  if(w&&w->sem==addr&&lc_rw_live(w,p,top)){lc_t_emit(LC_RW_SKIP_MATCH,site,w,hi,0,0,prio);return true;}
 }
 if(prio<100){lc_t_emit(LC_RW_SKIP_RT,site,&e,0,0,0,prio);return true;}
 return false;
}
static __always_inline void lc_t_slice(struct task_struct *p,const struct lock_key *k,u32 site,u64 old,u64 updated)
{
 if(updated<=old)return;
 struct lc_rw_edge e={.sem=k->addr,.backend=lc_t_backend(k->addr),.owner=BPF_CORE_READ(p,pid),.role=LC_RW_WRITER};
 __sync_fetch_and_add(&typed_slice_count,1);lc_t_emit(LC_RW_SLICE,site,&e,0,old,updated,BPF_CORE_READ(p,prio));
}
