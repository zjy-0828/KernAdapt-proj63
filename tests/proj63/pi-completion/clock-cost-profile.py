"""Separate diagnostic: fixed arithmetic with and without one monotonic read."""
import sys
from pathlib import Path
s=Path(sys.argv[1]).read_text()
a='    puts("FIXTURE_DONE");'
assert s.count(a)==1
s=s.replace(a,'''    for(unsigned pass=0; pass<4;pass++) {
        int timed=(pass==1 || pass==2);
        volatile u64 end_stamp=0;
        u64 value=1,begin=ns(CLOCK_MONOTONIC),thread=ns(CLOCK_THREAD_CPUTIME_ID);
        for(unsigned i=0;i<100000;i++) {
            for(unsigned j=0;j<1024;j++) value=value*6364136223846793005ULL+1;
            __asm__ volatile("" : "+r"(value));
            if (timed) end_stamp=ns(CLOCK_MONOTONIC);
        }
        u64 used=ns(CLOCK_THREAD_CPUTIME_ID)-thread;
        printf("CLOCK_COST pass=%u timed=%d n=100000 cpu_ns=%llu wall_ns=%llu checksum=%llu stamp=%llu\\n",
               pass,timed,(unsigned long long)used,(unsigned long long)(ns(CLOCK_MONOTONIC)-begin),
               (unsigned long long)value,(unsigned long long)end_stamp);
    }
'''+a);Path(sys.argv[2]).write_text(s)
