"""Collect a wall-time decomposition using existing timestamps without new probes."""
import sys
from pathlib import Path
s=Path(sys.argv[1]).read_text()
def inject(anchor, addition):
    global s
    assert s.count(anchor)==1,anchor
    s=s.replace(anchor,addition+anchor)
inject("int main(int argc","static u64 critical[128][4];\n")
inject("            u64 used=0;", """            if (mode && i<128) {
                critical[i][0]=wake-h_try;
                critical[i][1]=w_start_ns-wake;
                critical[i][2]=w_end-w_start_ns;
                critical[i][3]=h_got-w_end;
                CHECK(critical[i][0]+critical[i][1]+critical[i][2]+critical[i][3]==h_got-h_try);
            }
""")
inject('    puts("FIXTURE_DONE");','''    for(unsigned i=0;i<count && i<128;i++)
        printf("CRITICAL seq=%u before=%llu dispatch=%llu service=%llu after=%llu\\n",i,
            (unsigned long long)critical[i][0],(unsigned long long)critical[i][1],
            (unsigned long long)critical[i][2],(unsigned long long)critical[i][3]);
''')
Path(sys.argv[2]).write_text(s)
