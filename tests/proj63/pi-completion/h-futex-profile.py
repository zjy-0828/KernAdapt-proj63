"""Generate a separate diagnostic fixture; record only H and one in 16 requests."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
def put(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
put('static void *high(', '''static int trace_ctl;
static void trace_setting(const char *path,const char *value) {
    char name[256];
    snprintf(name,sizeof(name),"/sys/kernel/tracing/%s",path);
    int fd=open(name,O_WRONLY); CHECK(fd>=0);
    CHECK(write(fd,value,strlen(value))==(ssize_t)strlen(value)); CHECK(!close(fd));
}
static void trace_event(const char *name,const char *filter) {
    char path[160];
    snprintf(path,sizeof(path),"events/%s/filter",name); trace_setting(path,filter);
    snprintf(path,sizeof(path),"events/%s/enable",name); trace_setting(path,"1");
}
static void *high(''')
put('    printf("FIXTURE_START', '''    char filter[128];
    trace_setting("tracing_on","0"); trace_setting("trace_clock","mono");
    snprintf(filter,sizeof(filter),"common_pid == %d",htid);
    trace_event("syscalls/sys_enter_futex",filter); trace_event("syscalls/sys_exit_futex",filter);
    snprintf(filter,sizeof(filter),"prev_pid == %d || next_pid == %d",htid,htid);
    trace_event("sched/sched_switch",filter);
    snprintf(filter,sizeof(filter),"pid == %d",htid);
    trace_event("sched/sched_wakeup",filter);
    trace_ctl=open("/sys/kernel/tracing/tracing_on",O_WRONLY); CHECK(trace_ctl>=0);
    printf("FIXTURE_START''')
put('            signal_sem(&h_start);','''            bool sampled=mode && i%16==0;
            if(sampled) CHECK(pwrite(trace_ctl,"1",1,0)==1);
            signal_sem(&h_start);''')
put('CHECK(task(ltid).priority==base','''            if(sampled) CHECK(pwrite(trace_ctl,"0",1,0)==1);
            CHECK(task(ltid).priority==base''')
put('    puts("FIXTURE_DONE");','''    CHECK(!system("cat /sys/kernel/tracing/trace"));
    puts("FIXTURE_DONE");''')
Path(sys.argv[2]).write_text(s)
