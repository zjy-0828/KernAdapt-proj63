#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/bpf.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

typedef uint64_t u64;
typedef uint32_t u32;
#define CHECK(c) do { if (!(c)) { fprintf(stderr,"FIXTURE_FAIL line=%d expr=%s errno=%d\n",__LINE__,#c,errno); _Exit(2); } } while (0)
#define PT(c) do { int err=(c); if(err) { errno=err; CHECK(!err); } } while (0)
enum { PAGE_BYTES=16384, BG=2 };
static pthread_mutex_t gate;
static sem_t h_start,h_done,w_start,w_done,ready;
static atomic_bool stop;
static int htid,wtid,ltid,scenario;
static unsigned round_id;
static bool guarded_checks, colocate;
static unsigned char data[PAGE_BYTES];
static u64 h_try,h_got,w_start_ns,w_end,w_cpu,answer;
struct bg { _Atomic u64 progress, max_gap[2]; clockid_t clk; };
static struct bg bg[BG];
static atomic_uint measure_phase;
static u64 ns(clockid_t clock)
{
    struct timespec t;
    CHECK(!clock_gettime(clock,&t));
    return (u64)t.tv_sec*1000000000+t.tv_nsec;
}
static void wait_sem(sem_t *s)
{
    int rc;
    do { rc=sem_wait(s); } while(rc && errno==EINTR);
    CHECK(!rc);
}
static void signal_sem(sem_t *s) { CHECK(!sem_post(s)); }
#include "handoff.h"
static void pin(int cpu)
{
    cpu_set_t set;
    CPU_ZERO(&set); CPU_SET(cpu,&set);
    PT(pthread_setaffinity_np(pthread_self(),sizeof(set),&set));
}
static u64 checksum(unsigned seq)
{
    u64 result=14695981039346656037ULL ^ seq;
    for(unsigned i=0;i<PAGE_BYTES;i++) result=(result^data[i])*1099511628211ULL;
    return result;
}
static void *high(void *arg)
{
    int configured=-1;
    (void)arg; pin(colocate ? 1 : 0); CHECK(sched_getcpu()==(colocate ? 1 : 0)); htid=(int)syscall(SYS_gettid); signal_sem(&ready);
    for(;;) {
        wait_sem(&h_start);
        if(atomic_load(&stop)) return NULL;
        struct sched_param param={.sched_priority=scenario ? 80 : 0};
        if(configured!=scenario || getenv("PC_REPEAT_POLICY")) {
            PT(pthread_setschedparam(pthread_self(),scenario ? SCHED_FIFO : SCHED_OTHER,&param));
            configured=scenario;
        }
        h_try=ns(CLOCK_MONOTONIC);
        PT(pthread_mutex_lock(&gate));
        h_got=ns(CLOCK_MONOTONIC);
        unsigned completed_id=round_id;
        CHECK((__atomic_load_n(&gate.__data.__lock,__ATOMIC_RELAXED)&0x3fffffffU)==(unsigned)htid);
        PT(pthread_mutex_unlock(&gate));
        if (conditional_ack) CHECK(ack_finish(completed_id));
        else signal_sem(&h_done);
    }
}
static void *worker(void *arg)
{
    (void)arg; PT(pthread_setname_np(pthread_self(),"lc_completion")); pin(2); wtid=(int)syscall(SYS_gettid); signal_sem(&ready);
    for(;;) {
        wait_sem(&w_start);
        if(atomic_load(&stop)) return NULL;
        w_start_ns=ns(CLOCK_MONOTONIC);
        u64 begin=ns(CLOCK_THREAD_CPUTIME_ID);
        answer=checksum(round_id);
        w_cpu=ns(CLOCK_THREAD_CPUTIME_ID)-begin;
        w_end=ns(CLOCK_MONOTONIC);
        signal_sem(&w_done);
    }
}
static void *background(void *arg)
{
    struct bg *b=arg;
    pin(2); PT(pthread_getcpuclockid(pthread_self(),&b->clk)); signal_sem(&ready);
    u64 state=12345,last=ns(CLOCK_MONOTONIC);
    unsigned previous_phase=0;
    while(!atomic_load_explicit(&stop,memory_order_relaxed)) {
        for(unsigned j=0;j<1024;j++) state=state*6364136223846793005ULL+1;
        __asm__ volatile("" : "+r"(state));
        u64 now=ns(CLOCK_MONOTONIC);
        unsigned phase=atomic_load_explicit(&measure_phase,memory_order_relaxed);
        if(phase==previous_phase && now-last>atomic_load_explicit(&b->max_gap[phase],memory_order_relaxed))
            atomic_store_explicit(&b->max_gap[phase],now-last,memory_order_relaxed);
        previous_phase=phase; last=now;
        atomic_fetch_add_explicit(&b->progress,1,memory_order_relaxed);
    }
    return NULL;
}
struct snapshot { char state; long priority; };
/* Diagnostic only: the three fixture threads live until all samples finish.
 * Keep validating fresh stat contents on every observation. */
#ifdef PC_CACHE_STAT
static int stat_fd(int tid, const char *path)
{
    static struct { int tid, fd; } slots[3];
    for(unsigned i=0;i<3;i++) {
        if(slots[i].tid==tid) return slots[i].fd;
        if(!slots[i].tid) {
            int fd=open(path,O_RDONLY|O_CLOEXEC);
            CHECK(fd>=0);slots[i].fd=fd;slots[i].tid=tid;return fd;
        }
    }
    CHECK(0);return -1;
}
#endif
static struct snapshot task(int tid)
{
    char path[80],buf[1024];
    snprintf(path,sizeof(path),"/proc/self/task/%d/stat",tid);
#ifdef PC_CACHE_STAT
    int fd=stat_fd(tid,path);
    ssize_t n=pread(fd,buf,sizeof(buf)-1,0); CHECK(n>0); buf[n]=0;
#else
    int fd=open(path,O_RDONLY|O_CLOEXEC); CHECK(fd>=0);
    ssize_t n=read(fd,buf,sizeof(buf)-1); CHECK(n>0); close(fd); buf[n]=0;
#endif
    char *p=strrchr(buf,')'); CHECK(p && p[1]==' ');
    struct snapshot s={.state=p[2]}; p+=4;
    for(int i=4;i<=18;i++) {
        char *end;
        long v=strtol(p,&end,10); CHECK(p!=end);
        if(i==18) s.priority=v;
        p=end;
    }
    return s;
}
static int call_bpf(enum bpf_cmd cmd,union bpf_attr *attr)
{
    return syscall(__NR_bpf,cmd,attr,sizeof(*attr));
}
static int mapfd(const char *name)
{
    u32 id=0;
    for(;;) {
        union bpf_attr a={.start_id=id};
        CHECK(call_bpf(BPF_MAP_GET_NEXT_ID,&a)==0);
        id=a.next_id; a=(union bpf_attr){.map_id=id};
        int fd=call_bpf(BPF_MAP_GET_FD_BY_ID,&a); CHECK(fd>=0);
        struct bpf_map_info i={0};
        a=(union bpf_attr){.info={.bpf_fd=fd,.info_len=sizeof(i),.info=(uintptr_t)&i}};
        CHECK(!call_bpf(BPF_OBJ_GET_INFO_BY_FD,&a));
        if(!strcmp((char *)i.name,name)) return fd;
        close(fd);
    }
}
struct hint { u32 owner,reserved; u64 cookie,deadline; };
static u64 hits(int fd)
{
    u32 key=0; u64 value=0;
    union bpf_attr a={.map_fd=fd,.key=(uintptr_t)&key,.value=(uintptr_t)&value};
    CHECK(!call_bpf(BPF_MAP_LOOKUP_ELEM,&a)); return value;
}
#include "fixture-v2.h"
#include "fixture-shared.h"
int main(int argc,char **argv)
{
    char arm='?'; unsigned count=128;
    for(int i=1;i+1<argc;i+=2) {
        if(!strcmp(argv[i],"--arm")) arm=argv[i+1][0];
        else if(!strcmp(argv[i],"--requests")) count=(unsigned)atoi(argv[i+1]);
        else CHECK(0);
    }
    CHECK(strchr("BCDEFGJV",arm) && count>=100 && count<=10000);
    colocate=getenv("PC_COLOCATE")!=NULL;
    printf("PLACEMENT H=%d L=1 W=2 BG=2\n",colocate?1:0);
    conditional_ack=getenv("PC_ACK")!=NULL;
    CHECK(!sem_init(&ack.ready,0,0));
    unsigned previous_id=0;
    printf("HANDOFF conditional=%u owner_check=1\n",conditional_ack);
    bool early_snapshot=getenv("PC_EARLY_SNAPSHOT")!=NULL;
    printf("EARLY_SNAPSHOT enabled=%d\n",early_snapshot);
    bool prepare_request=getenv("PC_PREPARE_FIELDS")!=NULL;
    printf("PREPARE_FIELDS enabled=%d\n",prepare_request);
    guarded_checks=getenv("PC_GUARD_STAT")!=NULL;
    setvbuf(stdout,NULL,_IOLBF,0);
    pin(1); ltid=(int)syscall(SYS_gettid); long base=task(ltid).priority; CHECK(base==20);
    for(unsigned i=0;i<PAGE_BYTES;i++) data[i]=(unsigned char)(i*47u+i/7);
    int once=-1, stats=-1;
    if(arm=='F'||arm=='G') { once=v2_ticket_fd(); stats=mapfd("lc_help_stats"); }
    struct shared_slot *slots=NULL;
    if((arm=='J'||arm=='V')) { slots=shared_open(); stats=mapfd("lc_help_stats"); }
    if(arm=='E') { once=mapfd("lc_help_once"); stats=mapfd("lc_help_stats"); }
    pthread_mutexattr_t attr; PT(pthread_mutexattr_init(&attr));
    PT(pthread_mutexattr_setprotocol(&attr,PTHREAD_PRIO_INHERIT));
    PT(pthread_mutex_init(&gate,&attr));
    CHECK(!sem_init(&h_start,0,0) && !sem_init(&w_start,0,0) && !sem_init(&ready,0,0));
    CHECK(!sem_init(&h_done,0,0) && !sem_init(&w_done,0,0));
    pthread_t h,w,b[BG]; PT(pthread_create(&h,NULL,high,NULL));
    PT(pthread_create(&w,NULL,worker,NULL));
    for(unsigned j=0;j<BG;j++) PT(pthread_create(&b[j],NULL,background,&bg[j]));
    for(int j=0;j<2+BG;j++) wait_sem(&ready);
    printf("FIXTURE_START arm=%c n=%u L=%d H=%d W=%d base=%ld\n",arm,count,ltid,htid,wtid,base);
    clockid_t wc,hc; PT(pthread_getcpuclockid(w,&wc)); PT(pthread_getcpuclockid(h,&hc));
    u64 owner_ticks=0,helper_ticks=0,previous_service=250000;
    if(arm=='G'||(arm=='J'||arm=='V')) { owner_ticks=v2_start(ltid); helper_ticks=v2_start(wtid); }
    for(unsigned mode=0;mode<2;mode++) {
        unsigned iterations=mode ? count : 8;
        u64 accounted=0, first_hits=arm=='V' ? hits(stats) : 0;
        scenario=(int)mode; atomic_store(&measure_phase,mode);
        u64 start_cpu=ns(CLOCK_PROCESS_CPUTIME_ID), start=ns(CLOCK_MONOTONIC);
        u64 sw=ns(wc), sh=ns(hc), sl=ns(CLOCK_THREAD_CPUTIME_ID);
        u64 start_progress[BG], start_bg_cpu[BG];
        for(unsigned j=0;j<BG;j++) {
            start_progress[j]=atomic_load(&bg[j].progress); start_bg_cpu[j]=ns(bg[j].clk);
        }
        u64 proof_reads=0, poll_rounds=0;
        for(unsigned i=0;i<iterations;i++) {
            round_id=i+1+mode*10000;
            int old_cancel=0;
            if (conditional_ack) PT(pthread_setcancelstate(PTHREAD_CANCEL_DISABLE,&old_cancel));
            if (conditional_ack) CHECK(ack_begin(round_id,previous_id));
            previous_id=round_id;
            u64 expected=checksum(round_id);
            u64 cutoff=ns(CLOCK_MONOTONIC)+1000000000;
            while(task(wtid).state!='S') CHECK(ns(CLOCK_MONOTONIC)<cutoff);
            struct prepared_fields fields;
            if(mode && prepare_request) fields=prepare_fields(previous_service);
            PT(pthread_mutex_lock(&gate));
            u64 early_hits=early_snapshot && stats>=0 ? hits(stats) : 0;
            signal_sem(&h_start);
            /* Wait until THIS mutex records H as blocked. The owner TID and
             * FUTEX_WAITERS flag distinguish this wait from a semaphore sleep. */
            unsigned word;
            long donated=base;
            do {
                poll_rounds++;
                word=__atomic_load_n(&gate.__data.__lock,__ATOMIC_ACQUIRE);
                if(!guarded_checks || ((word&0x3fffffffU)==(unsigned)ltid && (word&0x80000000U))) {
                    donated=task(ltid).priority;
                    proof_reads++;
                }
                CHECK(ns(CLOCK_MONOTONIC)<cutoff);
            } while((word&0x3fffffffU)!=(unsigned)ltid || !(word&0x80000000U) ||
                    donated!=(mode ? -81 : base) || task(htid).state!='S');
            u64 previous=stats<0 || arm=='V' ? 0 : early_snapshot ? early_hits : hits(stats);
            u64 before_worker=0;
            u64 generation=0;
            if(mode && (arm=='J'||arm=='V')) {
                before_worker=ns(wc);
                generation=publish_fields(slots,ltid,wtid,round_id,previous_service,owner_ticks,helper_ticks,prepare_request ? &fields : NULL);
            }
            if(mode && arm=='G') {
                before_worker=ns(wc);
                v2_publish_ids(once,ltid,wtid,round_id,previous_service,owner_ticks,helper_ticks);
            }
            if(mode && arm=='F') v2_publish(once,ltid,wtid,round_id,w_cpu);
            if(mode && arm=='E') {
                struct hint hint={(u32)ltid,0,round_id,ns(CLOCK_MONOTONIC)+30000000};
                u32 key=wtid;
                union bpf_attr a={.map_fd=once,.key=(uintptr_t)&key,.value=(uintptr_t)&hint,.flags=BPF_NOEXIST};
                CHECK(!call_bpf(BPF_MAP_UPDATE_ELEM,&a));
            }
            u64 wake=ns(CLOCK_MONOTONIC);
            signal_sem(&w_start); wait_sem(&w_done);
            long held=task(ltid).priority;
            PT(pthread_mutex_unlock(&gate));
            if (conditional_ack) CHECK(ack_drain(round_id));
            else wait_sem(&h_done);
            CHECK(task(ltid).priority==base && held==donated && expected==answer);
            CHECK(h_try<wake && wake<=w_start_ns && w_start_ns<=w_end && w_end<=h_got);
            u64 used=0;
            if(arm=='V') {
                if(generation) {
                    struct shared_slot *slot=&slots[wtid&63];
                    u64 state=__atomic_load_n(&slot->req.claim,__ATOMIC_ACQUIRE);
                    CHECK(slot->helper_tid==(u32)wtid && slot->req.cookie==round_id);
                    CHECK(state==(generation>>6) || state==(generation>>6)+1);
                    used=state==(generation>>6)+1;
                }
                accounted+=used;
            } else if(stats>=0) used=hits(stats)-previous;
            if(!mode) CHECK(!used);
            if(mode && (arm=='J'||arm=='V') && generation) CHECK(shared_retire(slots,wtid,generation));
            if(mode && (arm=='G'||(arm=='J'||arm=='V'))) previous_service=ns(wc)-before_worker;
            if(mode && (arm=='F'||arm=='G')) v2_retire(once,wtid,round_id);
            if(mode && arm=='E') {
                /* Expired/unused hints cannot affect the next request. Their
                 * lack of effect remains visible in the per-request hit count. */
                u32 key=wtid; union bpf_attr a={.map_fd=once,.key=(uintptr_t)&key};
                int rc=call_bpf(BPF_MAP_DELETE_ELEM,&a); CHECK(!rc || errno==ENOENT);
            }
            if (conditional_ack) {
                PT(pthread_setcancelstate(old_cancel,NULL));
                pthread_testcancel();
            }
            printf("FIXTURE_ROW mode=%u seq=%u donate=%ld restored=%ld wait_ns=%"PRIu64" dispatch_ns=%"PRIu64" service_cpu_ns=%"PRIu64" helped=%"PRIu64" checksum=%"PRIu64" bg0=%"PRIu64" bg1=%"PRIu64"\n",mode,i,donated,base,h_got-h_try,w_start_ns-wake,w_cpu,used,answer,atomic_load(&bg[0].progress),atomic_load(&bg[1].progress));
        }
        if(arm=='V') CHECK(hits(stats)-first_hits==accounted);
        printf("PROOF mode=%u guarded=%d polls=%"PRIu64" reads=%"PRIu64"\n",mode,guarded_checks,poll_rounds,proof_reads);
        printf("FIXTURE_MODE mode=%u n=%u cpu_ns=%"PRIu64" wall_ns=%"PRIu64,mode,iterations,ns(CLOCK_PROCESS_CPUTIME_ID)-start_cpu,ns(CLOCK_MONOTONIC)-start);
        for(unsigned j=0;j<BG;j++) printf(" bg%u_work=%"PRIu64" bg%u_cpu=%"PRIu64" bg%u_maxgap=%"PRIu64,j,atomic_load(&bg[j].progress)-start_progress[j],j,ns(bg[j].clk)-start_bg_cpu[j],j,atomic_load(&bg[j].max_gap[mode]));
        printf(" w_ns=%"PRIu64" h_ns=%"PRIu64" l_ns=%"PRIu64,ns(wc)-sw,ns(hc)-sh,ns(CLOCK_THREAD_CPUTIME_ID)-sl);
        puts("");
    }
    atomic_store(&stop,true); signal_sem(&h_start); signal_sem(&w_start);
    PT(pthread_join(h,NULL)); PT(pthread_join(w,NULL));
    for(unsigned j=0;j<BG;j++) PT(pthread_join(b[j],NULL));
    /* All helpers and contenders have exited. Exercise the same PI mutex
     * without contention in each guest; keep this outside the service window. */
    u64 fast_start=ns(CLOCK_MONOTONIC);
    for(unsigned i=0;i<100000;i++) {
        PT(pthread_mutex_lock(&gate));
        PT(pthread_mutex_unlock(&gate));
    }
    printf("FAST count=100000 ns=%"PRIu64"\n", ns(CLOCK_MONOTONIC)-fast_start);
    puts("FIXTURE_DONE");
    return 0;
}
