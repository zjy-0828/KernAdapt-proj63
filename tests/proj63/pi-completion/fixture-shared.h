#include <sys/mman.h>
struct shared_slot {
    struct v2_slot req;
    u64 helper_tid;
};
_Static_assert(sizeof(struct shared_slot)==64,"shared BPF map ABI");
static struct shared_slot *shared_open(void)
{
    int fd=mapfd("lc_help_shared");
    CHECK(sysconf(_SC_CLK_TCK)==100);
    void *m=mmap(NULL,64*sizeof(struct shared_slot),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    CHECK(m!=MAP_FAILED);
    close(fd);
    return m;
}
/* Request-local immutable fields only. Shared ownership, expiration and the
 * release publication stay at the intervention point after donation proof. */
struct prepared_fields {
    u32 tgid;
    u64 budget;
};
static inline struct prepared_fields prepare_fields(u64 service)
{
    return (struct prepared_fields){.tgid=getpid(), .budget=service>250000 ? 500000 : service*2};
}
static u64 publish_fields(struct shared_slot *slots,u32 owner,u32 helper,u64 cookie,
                          u64 previous,u64 owner_ticks,u64 helper_ticks, const struct prepared_fields *prepared)
{
    struct shared_slot *s=slots+(helper&63);
    u64 free=__atomic_load_n(&s->req.claim,__ATOMIC_ACQUIRE);
    if ((free&3) || free>(UINT64_MAX>>6)-4 ||
        !__atomic_compare_exchange_n(&s->req.claim,&free,free+1,0,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE))
        return 0;
    s->helper_tid=helper;
    s->req.owner_tid=owner;
    s->req.tgid=prepared ? prepared->tgid : getpid();
    s->req.cookie=cookie;
    s->req.helper_ticks=helper_ticks;
    s->req.owner_ticks=owner_ticks;
    s->req.budget_ns=prepared ? prepared->budget : (previous>250000 ? 500000 : previous*2);
    s->req.deadline_ns=ns(CLOCK_MONOTONIC)+30000000;
    __atomic_store_n(&s->req.claim,free+2,__ATOMIC_RELEASE);
    return ((free+2)<<6) | (helper&63);
}
static inline u64 shared_publish(struct shared_slot *slots,u32 owner,u32 helper,u64 cookie,
                                 u64 previous,u64 owner_ticks,u64 helper_ticks)
{
    return publish_fields(slots,owner,helper,cookie,previous,owner_ticks,helper_ticks,NULL);
}
/* Cancel only unclaimed requests. A claimed dispatch cannot be withdrawn;
 * the publisher must await the worker's completion acknowledgement. */
static bool shared_cancel(struct shared_slot *slots,u32 helper,u64 publication)
{
    if ((publication&63)!=(helper&63)) return false;
    publication >>= 6;
    return (publication&3)==2 && __atomic_compare_exchange_n(
        &slots[helper&63].req.claim,&publication,publication+2,0,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE);
}
static bool shared_retire(struct shared_slot *slots,u32 helper,u64 publication)
{
    if (shared_cancel(slots,helper,publication)) return true;
    if ((publication&63)!=(helper&63)) return false;
    publication >>= 6;
    if ((publication&3)!=2) return false;
    u64 claimed=publication+1;
    return __atomic_compare_exchange_n(&slots[helper&63].req.claim,&claimed,publication+2,0,
                                       __ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE);
}
