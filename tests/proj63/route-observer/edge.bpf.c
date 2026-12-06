#include <linux/bpf.h>
#include <asm/ptrace.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_core_read.h>
#include <bpf/bpf_tracing.h>
#include "edge.h"
struct task_struct { int pid,prio,normal_prio; char comm[16]; } __attribute__((preserve_access_index));
struct rt_mutex_base { struct task_struct *owner; } __attribute__((preserve_access_index));
struct mutex___proj { struct rt_mutex_base rtmutex; } __attribute__((preserve_access_index));
struct { __uint(type,BPF_MAP_TYPE_HASH); __uint(max_entries,64); __type(key,__u32); __type(value,__u64); } active SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_ARRAY); __uint(max_entries,1); __type(key,__u32); __type(value,__u32); } count SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_ARRAY); __uint(max_entries,4096); __type(key,__u32); __type(value,struct edge_event); } events SEC(".maps");
static __always_inline int role(const char *c) {
 return c[0]=='p' && c[1]=='6' && c[2]=='3' && c[3]=='r' && c[4]=='o' && c[5]=='u' && c[6]=='t' && c[7]=='e' && c[8]=='/' && (c[9]=='L'||c[9]=='H') && !c[10];
}
static __always_inline int selected(void) { char c[16]={}; bpf_get_current_comm(c,sizeof(c)); return role(c); }
static __always_inline struct task_struct *owner(__u64 addr) {
 struct rt_mutex_base *r=(void *)addr;
 return (void *)((unsigned long)BPF_CORE_READ(r,owner)&~1UL);
}
static __always_inline __u64 backend(__u64 addr) { return addr+__builtin_preserve_field_info(((struct mutex___proj *)0)->rtmutex, BPF_FIELD_BYTE_OFFSET); }
static __always_inline void emit(struct edge_event *e) {
 __u32 zero=0,index,*n=bpf_map_lookup_elem(&count,&zero);
 if (!n) return;
 index=__sync_fetch_and_add(n,1);
 e->ns=bpf_ktime_get_ns();
 e->tid=(__u32)bpf_get_current_pid_tgid();
 if (index<4096) bpf_map_update_elem(&events,&index,e,BPF_ANY);
}
SEC("kprobe/mutex_lock") int mutex_enter(struct pt_regs *ctx) {
 if (!selected()) return 0;
 __u32 tid=bpf_get_current_pid_tgid(); __u64 lock=PT_REGS_PARM1(ctx);
 struct edge_event e={.kind=1,.lock=lock,.rtm=backend(lock)};
 struct task_struct *o=owner(e.rtm); e.target=o?BPF_CORE_READ(o,pid):0;
 bpf_map_update_elem(&active,&tid,&lock,BPF_ANY);emit(&e);return 0;
}
SEC("kretprobe/mutex_lock") int mutex_got(struct pt_regs *ctx) {
 if(!selected())return 0;
 __u32 tid=bpf_get_current_pid_tgid();__u64 *l=bpf_map_lookup_elem(&active,&tid);
 if (!l) return 0;
 struct edge_event e={.kind=2,.lock=*l,.rtm=backend(*l)};struct task_struct *o=owner(e.rtm);
 e.target=o?BPF_CORE_READ(o,pid):0;emit(&e);return 0;
}
SEC("kprobe/mutex_unlock") int mutex_release(struct pt_regs *ctx) {
 __u32 tid=bpf_get_current_pid_tgid();__u64 *l=bpf_map_lookup_elem(&active,&tid);
 if (!l||*l!=PT_REGS_PARM1(ctx))return 0;
 struct edge_event e={.kind=3,.lock=*l,.rtm=backend(*l)};struct task_struct *o=owner(e.rtm);
 e.target=o?BPF_CORE_READ(o,pid):0;emit(&e);return 0;
}
SEC("kretprobe/mutex_unlock") int released(struct pt_regs *ctx) {
 if(!selected())return 0;
 __u32 tid=bpf_get_current_pid_tgid(); bpf_map_delete_elem(&active,&tid); return 0;
}
SEC("raw_tp/contention_begin") int wait_begin(struct bpf_raw_tracepoint_args *c) {
 __u32 tid=bpf_get_current_pid_tgid();__u64 *l=bpf_map_lookup_elem(&active,&tid);
 if (!l||!(c->args[1]&8)||c->args[0]!=backend(*l))return 0;
 struct edge_event e={.kind=4,.lock=*l,.rtm=c->args[0],.detail=c->args[1]};
 struct task_struct *o=owner(e.rtm);e.target=o?BPF_CORE_READ(o,pid):0;emit(&e);return 0;
}
SEC("raw_tp/contention_end") int wait_end(struct bpf_raw_tracepoint_args *c) {
 __u32 tid=bpf_get_current_pid_tgid();__u64 *l=bpf_map_lookup_elem(&active,&tid);
 if (!l||c->args[0]!=backend(*l))return 0;
 struct edge_event e={.kind=5,.lock=*l,.rtm=c->args[0],.detail=c->args[1]};emit(&e);return 0;
}
SEC("raw_tp/sched_pi_setprio") int pi_change(struct bpf_raw_tracepoint_args *c) {
 struct task_struct *t=(void *)c->args[0],*p=(void *)c->args[1];char name[16]={};
 bpf_core_read_str(name,sizeof(name),&t->comm);
 if (!role(name))return 0;
 struct edge_event e={.kind=6,.target=BPF_CORE_READ(t,pid),.oldprio=BPF_CORE_READ(t,prio)};
 e.newprio=BPF_CORE_READ(t,normal_prio); e.detail=-1;
 if (p) { e.donor=BPF_CORE_READ(p,pid); e.detail=BPF_CORE_READ(p,prio); if(e.detail<e.newprio)e.newprio=e.detail; }
 __u32 target=e.target;
 __u64 *l=bpf_map_lookup_elem(&active,&target);if(l)e.lock=*l;
 emit(&e);return 0;
}
char LICENSE[] SEC("license")="GPL";
