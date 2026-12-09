"""Diagnostic on every eighth positive SQL request. Time the actual publisher."""
import sys
from pathlib import Path
s=Path(sys.argv[1]).read_text()
def change(old,new):
    global s
    assert s.count(old)==1,old
    s=s.replace(old,new)
change('    for(unsigned mode=0;mode<2;mode++) {','    u64 costs[16][6]={};\n    for(unsigned mode=0;mode<2;mode++) {')
change('            int old_cancel=0;', '''            int old_cancel=0;
            bool sampled=mode && i%8==0;
            u64 *times=costs[i/8];
            if(sampled) times[0]=ns(CLOCK_THREAD_CPUTIME_ID);''')
change('            struct prepared_fields fields;', '''            if(sampled) times[1]=ns(CLOCK_THREAD_CPUTIME_ID);
            struct prepared_fields fields;''')
change('            u64 previous=stats', '            if(sampled) times[2]=ns(CLOCK_THREAD_CPUTIME_ID);\n            u64 previous=stats')
change('            u64 wake=ns', '            if(sampled) times[3]=ns(CLOCK_THREAD_CPUTIME_ID);\n            u64 wake=ns')
change('            long held=task', '            if(sampled) times[4]=ns(CLOCK_THREAD_CPUTIME_ID);\n            long held=task')
change('            printf("FIXTURE_ROW','            if(sampled) times[5]=ns(CLOCK_THREAD_CPUTIME_ID);\n            printf("FIXTURE_ROW')
change('    puts("FIXTURE_DONE");','''    for(unsigned i=0;i<16;i++) {
        printf("OWNER_COST gen=%u",10001+8*i);
        for(unsigned j=1;j<6;j++) {
            CHECK(costs[i][j]>=costs[i][j-1]);
            printf(" t%u=%llu",j,(unsigned long long)(costs[i][j]-costs[i][j-1]));
        }
        puts("");
    }
    puts("FIXTURE_DONE");''')
Path(sys.argv[2]).write_text(s)
