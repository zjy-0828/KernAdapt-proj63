"""Instrument a separate fixture. The unchanged source is used for the control."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
def before(marker, code):
 global s
 assert s.count(marker)==1, marker
 s=s.replace(marker,code+'\n'+marker)
before('static void *high(', 'static u64 segments[2][128][17];\nstatic unsigned request_no;\n#define TS(k) (segments[scenario][request_no][k]=ns(CLOCK_THREAD_CPUTIME_ID))')
before('            round_id=i+1', '            request_no=i; TS(0);')
for i,marker in enumerate(('            u64 cutoff','            PT(pthread_mutex_lock(&gate))','            u64 previous=','            u64 wake=','            long held=','            u64 used=','            printf("FIXTURE_ROW'),1):before(marker,f'            TS({i});')
before('        }\n        printf("FIXTURE_MODE', '            TS(8);')
before('        h_try=','        TS(9);')
before('        h_got=','        TS(10);')
before('        signal_sem(&h_done);','        TS(11);')
before('        w_start_ns=','        TS(12);')
before('        answer=checksum','        TS(13);')
before('        w_cpu=','        TS(14);')
before('        signal_sem(&w_done);','        TS(15);')
before('    puts("FIXTURE_DONE");','''    for(unsigned i=0;i<count;i++) {
        printf("SEG seq=%u",i);
        for(unsigned k=0;k<16;k++) printf(" %llu",(unsigned long long)segments[1][i][k]);
        puts("");
    }''')
Path(sys.argv[2]).write_text(s)
