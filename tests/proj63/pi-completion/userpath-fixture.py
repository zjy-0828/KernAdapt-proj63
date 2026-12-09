"""Produce an independent diagnostic; leave the frozen FAST window intact."""
from pathlib import Path
import sys
p=Path(__file__).with_name("fixture.c")
s=p.read_text().replace("#include <fcntl.h>","""#include <fcntl.h>
#include <linux/perf_event.h>
#include <linux/futex.h>
#include <sys/ioctl.h>
#include <sys/resource.h>""")
key='    puts("FIXTURE_DONE");'
assert s.count(key)==1
s=s.replace(key,'''    FILE *id=fopen("/sys/kernel/tracing/events/raw_syscalls/sys_enter/id","r");
    unsigned tp=0;
    CHECK(id && fscanf(id,"%u",&tp)==1);
    fclose(id);
    struct perf_event_attr ev={.type=PERF_TYPE_TRACEPOINT,.size=sizeof(ev),.config=tp,.disabled=1,
                              .read_format=PERF_FORMAT_TOTAL_TIME_ENABLED|PERF_FORMAT_TOTAL_TIME_RUNNING};
    int perf=syscall(SYS_perf_event_open,&ev,0,-1,-1,PERF_FLAG_FD_CLOEXEC);
    CHECK(perf>=0);
    char filter[64];
    snprintf(filter,sizeof(filter),"id == %ld",(long)SYS_futex);
    CHECK(!ioctl(perf,PERF_EVENT_IOC_SET_FILTER,filter));
    unsigned dummy=0;
    _Atomic unsigned reference=0;
    for (unsigned i=0;i<9;i++) {
        bool user=i==2 || i==3 || i==6 || i==7;
        struct rusage before,after;
        u64 values[3],cpu0=ns(CLOCK_THREAD_CPUTIME_ID);
        CHECK(!getrusage(RUSAGE_THREAD,&before));
        CHECK(!ioctl(perf,PERF_EVENT_IOC_RESET,0));
        CHECK(!ioctl(perf,PERF_EVENT_IOC_ENABLE,0));
        u64 start=ns(CLOCK_MONOTONIC);
        if(i==0) {
            CHECK(syscall(SYS_futex,&dummy,FUTEX_WAKE_PRIVATE,1,NULL,NULL,0)==0);
        } else if(user) {
            for(unsigned n=0;n<100000;n++) {
                unsigned empty=0;
                CHECK(atomic_compare_exchange_strong_explicit(&reference,&empty,(unsigned)ltid,
                       memory_order_acquire,memory_order_relaxed));
                unsigned owner=(unsigned)ltid;
                CHECK(atomic_compare_exchange_strong_explicit(&reference,&owner,0,
                       memory_order_release,memory_order_relaxed));
            }
        } else {
            for(unsigned n=0;n<100000;n++) {
                PT(pthread_mutex_lock(&gate));
                PT(pthread_mutex_unlock(&gate));
            }
        }
        u64 elapsed=ns(CLOCK_MONOTONIC)-start;
        CHECK(!ioctl(perf,PERF_EVENT_IOC_DISABLE,0));
        CHECK(read(perf,values,sizeof(values))==sizeof(values));
        CHECK(values[2]>0 && values[1]==values[2]);
        CHECK(!getrusage(RUSAGE_THREAD,&after));
        if (!i) printf("FAST_CONTROL count=%llu\\n",(unsigned long long)values[0]);
        if (!i) CHECK(values[0]==1);
        printf("USER_PATH pass=%u reference=%d futex=%llu wall_ns=%llu cpu_ns=%llu voluntary=%ld involuntary=%ld\\n",
               i,user,(unsigned long long)values[0],(unsigned long long)elapsed,
               (unsigned long long)(ns(CLOCK_THREAD_CPUTIME_ID)-cpu0),
               after.ru_nvcsw-before.ru_nvcsw,after.ru_nivcsw-before.ru_nivcsw);
    }
    CHECK(!close(perf));
'''+key)
Path(sys.argv[1]).write_text(s)
