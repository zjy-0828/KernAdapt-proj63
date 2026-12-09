/* Requires a trusted single publisher per active worker slot. The worker
 * signals completion before the publisher retires; parallel workers never
 * share a slot. A busy slot fails closed (BPF_NOEXIST). */
struct v2_slot {
    u32 owner_tid, tgid;
    u64 cookie, deadline_ns, helper_ticks, owner_ticks, claim, budget_ns;
};
static u64 v2_start(int tid)
{
    char path[80], buf[2048];
    snprintf(path,sizeof(path),"/proc/self/task/%d/stat",tid);
    FILE *f=fopen(path,"r"); CHECK(f && fgets(buf,sizeof(buf),f)); fclose(f);
    char *end=strrchr(buf,')'); CHECK(end);
    char *save=NULL, *field=strtok_r(end+1," ",&save);
    for(int i=3;i<22 && field;i++) field=strtok_r(NULL," ",&save);
    CHECK(field);
    return strtoull(field,NULL,10);
}
static int v2_ticket_fd(void)
{
    CHECK(sysconf(_SC_CLK_TCK)==100);
    return mapfd("lc_help_v2");
}
static void v2_publish_ids(int fd,u32 owner,u32 helper,u64 cookie,u64 previous_ns,u64 owner_ticks,u64 helper_ticks)
{
    struct v2_slot s={.owner_tid=owner,.tgid=getpid(),.cookie=cookie,
        .helper_ticks=helper_ticks,.owner_ticks=owner_ticks,
        .budget_ns=previous_ns>250000 ? 500000 : 2*previous_ns,
        .deadline_ns=ns(CLOCK_MONOTONIC)+30000000};
    union bpf_attr a={.map_fd=fd,.key=(uintptr_t)&helper,.value=(uintptr_t)&s,.flags=BPF_NOEXIST};
    CHECK(!call_bpf(BPF_MAP_UPDATE_ELEM,&a));
}
static void v2_retire(int fd,u32 helper,u64 cookie)
{
    struct v2_slot s;
    union bpf_attr a={.map_fd=fd,.key=(uintptr_t)&helper,.value=(uintptr_t)&s};
    CHECK(!call_bpf(BPF_MAP_LOOKUP_ELEM,&a) && s.cookie==cookie);
    a=(union bpf_attr){.map_fd=fd,.key=(uintptr_t)&helper};
    CHECK(!call_bpf(BPF_MAP_DELETE_ELEM,&a));
}

static void v2_publish(int fd,u32 owner,u32 helper,u64 cookie,u64 previous_ns)
{
    v2_publish_ids(fd,owner,helper,cookie,previous_ns,v2_start(owner),v2_start(helper));
}
