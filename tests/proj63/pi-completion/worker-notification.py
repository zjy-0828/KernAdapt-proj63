"""Sample CPU spent inside worker-side wait and notification, without tracing a boot."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
a="""    for(;;) {
        wait_sem(&w_start);
        if(atomic_load(&stop)) return NULL;"""
b="""    struct sample { u64 wait, post, service; unsigned generation; } samples[16];
    unsigned consumed=0, saved=0;
    for(;;) {
        bool sample=consumed>=8 && consumed<136 && (consumed-8)%8==0;
        u64 wait_start=sample ? ns(CLOCK_THREAD_CPUTIME_ID) : 0;
        wait_sem(&w_start);
        u64 waited=sample ? ns(CLOCK_THREAD_CPUTIME_ID)-wait_start : 0;
        if(atomic_load(&stop)) {
            CHECK(saved==16);
            for(unsigned j=0;j<saved;j++)
                printf("WORKER_NOTIFY gen=%u wait_cpu=%llu post_cpu=%llu service_cpu=%llu\\n",
                       samples[j].generation,(unsigned long long)samples[j].wait,
                       (unsigned long long)samples[j].post,(unsigned long long)samples[j].service);
            return NULL;
        }
        unsigned gen=round_id;
        consumed++;
"""
assert s.count(a)==1
s=s.replace(a,b)
a="        signal_sem(&w_done);"
assert s.count(a)==1
s=s.replace(a,"""        u64 post_start=sample ? ns(CLOCK_THREAD_CPUTIME_ID) : 0;
        signal_sem(&w_done);
        if(sample) {
            CHECK(saved<16 && gen==10001+saved*8);
            samples[saved++]=(struct sample){waited,ns(CLOCK_THREAD_CPUTIME_ID)-post_start,w_cpu,gen};
        }""")
Path(sys.argv[2]).write_text(s)
