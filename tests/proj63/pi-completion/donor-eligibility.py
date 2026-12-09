"""Expose the sleeping H's CPU to the worker and record actual service CPUs."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
def change(old,new):
    global s
    assert s.count(old)==1
    s=s.replace(old,new)
change("static void *worker(void *arg)","""static int service_cpu_begin,service_cpu_end;
static void *worker(void *arg)""")
change('pin(2); wtid=', '''cpu_set_t allowed;
    CPU_ZERO(&allowed); CPU_SET(2,&allowed); CPU_SET(0,&allowed);
    PT(pthread_setaffinity_np(pthread_self(),sizeof(allowed),&allowed)); wtid=''')
change("        w_start_ns=ns(CLOCK_MONOTONIC);","        w_start_ns=ns(CLOCK_MONOTONIC);\n        service_cpu_begin=sched_getcpu();")
change("        w_end=ns(CLOCK_MONOTONIC);","        service_cpu_end=sched_getcpu();\n        w_end=ns(CLOCK_MONOTONIC);")
change(" bg1=%\"PRIu64\"\\n\",mode,i"," bg1=%\"PRIu64\" cpu_begin=%d cpu_end=%d\\n\",mode,i")
change("atomic_load(&bg[1].progress));","atomic_load(&bg[1].progress),service_cpu_begin,service_cpu_end);")
change("W=2 BG=2","W=0,2 BG=2")
Path(sys.argv[2]).write_text(s)
