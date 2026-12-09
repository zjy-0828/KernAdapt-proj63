"""Single outstanding request. Reply remains the original semaphore."""
import sys
from pathlib import Path
s=Path(sys.argv[1]).read_text()
s=s.replace('#include <sys/syscall.h>','#include <sys/syscall.h>\n#include <sys/eventfd.h>')
key='#include "handoff.h"'
s=s.replace(key,key+'''
static int request_fd=-1;
static atomic_uint send_generation;
static unsigned receive_generation;
static void send_work(void)
{
    if (request_fd<0) { signal_sem(&w_start); return; }
    atomic_fetch_add_explicit(&send_generation,1,memory_order_release);
    int rc;
    do { rc=eventfd_write(request_fd,1); } while(rc && errno==EINTR);
    CHECK(!rc);
}
static void receive_work(void)
{
    if (request_fd<0) { wait_sem(&w_start); return; }
    eventfd_t value;
    int rc;
    do { rc=eventfd_read(request_fd,&value); } while(rc && errno==EINTR);
    CHECK(!rc && value==1);
    receive_generation++;
    CHECK(atomic_load_explicit(&send_generation,memory_order_acquire)==receive_generation);
}
''')
before,rest=s.split("static void *high(void *arg)",1)
rest=rest.replace("wait_sem(&w_start);","receive_work();").replace("signal_sem(&w_start);","send_work();")
rest=rest.replace("    prepare_pages();",'''    if(getenv("PC_REQUEST_FD")) {
        request_fd=eventfd(0,EFD_CLOEXEC);
        CHECK(request_fd>=0);
    }
    printf("REQUEST_FD enabled=%d\\n",request_fd>=0);
    prepare_pages();''')
rest=rest.replace('    CHECK(!close(page_fd));','    if(request_fd>=0) CHECK(!close(request_fd));\n    CHECK(!close(page_fd));')
# Do not cancel a publisher between its first shared effect and complete retirement.
rest=rest.replace('if (conditional_ack) PT(pthread_setcancelstate(PTHREAD_CANCEL_DISABLE,&old_cancel));','PT(pthread_setcancelstate(PTHREAD_CANCEL_DISABLE,&old_cancel));').replace('if (conditional_ack) {\n                PT(pthread_setcancelstate(old_cancel,NULL));','{\n                PT(pthread_setcancelstate(old_cancel,NULL));')
Path(sys.argv[2]).write_text(before+"static void *high(void *arg)"+rest)
