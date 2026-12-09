"""Separate the caller CPU charged to each POSIX semaphore/mutex operation."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
def change(a,b):
 global s
 assert s.count(a)==1,a
 s=s.replace(a,b)
change('static void *high(','''static u64 op[2][128][15]; static unsigned request_no;
#define OT(k) (op[md][sq][k]=ns(CLOCK_THREAD_CPUTIME_ID))
static void *high(''')
if 'else signal_sem(&h_done);' in s:
    change('        if (conditional_ack) CHECK(ack_finish', '        OT(10); if (conditional_ack) CHECK(ack_finish')
    change('        else signal_sem(&h_done);', '        else signal_sem(&h_done);\n        OT(11);')
else:
    change('        signal_sem(&h_done);','        OT(10); signal_sem(&h_done); OT(11);')
change('        h_got=ns(CLOCK_MONOTONIC);','        h_got=ns(CLOCK_MONOTONIC);\n        int md=scenario; unsigned sq=request_no; OT(9);')
change('        signal_sem(&w_done);','        int md=scenario; unsigned sq=request_no; OT(7); signal_sem(&w_done); OT(8);')
change('            round_id=i+1','            int md=scenario; unsigned sq=i; request_no=i;\n            round_id=i+1')
change('            signal_sem(&w_start); wait_sem(&w_done);','            OT(0); signal_sem(&w_start); OT(1); wait_sem(&w_done); OT(2);')
change('            PT(pthread_mutex_unlock(&gate));','            OT(3); PT(pthread_mutex_unlock(&gate)); OT(4);')
if 'else wait_sem(&h_done);' in s:
    change('            else wait_sem(&h_done);','            else wait_sem(&h_done);\n            OT(5);')
else:
    change('            wait_sem(&h_done);','            wait_sem(&h_done); OT(5);')
anchor='            u64 used=stats' if '            u64 used=stats' in s else '            u64 used=0'
change(anchor,'            OT(6); '+anchor.lstrip())
change('        h_try=ns(CLOCK_MONOTONIC);','        op[scenario][request_no][12]=ns(CLOCK_THREAD_CPUTIME_ID); h_try=ns(CLOCK_MONOTONIC);')
change('            unsigned word;','            OT(13); unsigned word;')
change('            u64 previous=','            OT(14); u64 previous=')
change('    puts("FIXTURE_DONE");','''    for(unsigned i=0;i<count;i++) {
        printf("OPCPU seq=%u",i);
        for(unsigned k=0;k<15;k++) printf(" %llu",(unsigned long long)op[1][i][k]);
        puts("");
    }
    puts("FIXTURE_DONE");''')
Path(sys.argv[2]).write_text(s)
