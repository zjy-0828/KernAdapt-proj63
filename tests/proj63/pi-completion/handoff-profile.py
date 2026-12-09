"""Instrument a separate build: sample the same 16 of 128 positive requests per boot."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
edit("static void *high(", """static u64 samples[16][8];
#define STAMP(slot) do { if (sample) samples[index][slot]=ns(CLOCK_THREAD_CPUTIME_ID); } while(0)
static void *high(""")
edit("        h_try=ns(", """        unsigned index=scenario?(round_id-10001)/8:0;
        bool sample=scenario && (round_id-10001)%8==0;
        STAMP(0); h_try=ns(""")
edit("        h_got=ns(CLOCK_MONOTONIC);","        h_got=ns(CLOCK_MONOTONIC); STAMP(1);")
edit("            unsigned word;", """            unsigned index=i/8;
            bool sample=mode && i%8==0;
            STAMP(2); unsigned word;""")
edit("            u64 previous=", "            STAMP(3); u64 previous=")
edit("            signal_sem(&w_start); wait_sem(&w_done);","            signal_sem(&w_start); STAMP(4); wait_sem(&w_done); STAMP(5);")
edit("            if (conditional_ack) CHECK(ack_drain", "            STAMP(6); if (conditional_ack) CHECK(ack_drain")
edit("            CHECK(task(ltid).priority==base", "            STAMP(7); CHECK(task(ltid).priority==base")
edit('    puts("FIXTURE_DONE");', '''    for(unsigned i=0;i<16;i++) {
        printf("CALLER_CPU seq=%u",i*8);
        for(unsigned j=0;j<8;j+=2) printf(" %llu",(unsigned long long)(samples[i][j+1]-samples[i][j]));
        puts("");
    }
    puts("FIXTURE_DONE");''')
Path(sys.argv[2]).write_text(s)
