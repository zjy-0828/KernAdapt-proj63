"""Move only the file checksum to the donated owner after the worker's reply."""
from pathlib import Path
import sys

src=Path(sys.argv[1]).read_text()
def change(old,new):
    global src
    if src.count(old)!=1: raise ValueError(old)
    src=src.replace(old,new)
change("static int page_fd;","""static int page_fd;
static unsigned char reply_bytes[PAGE_BYTES];
static bool owner_checksum;
static unsigned reply_generation;
static u64 checksum_bytes(const unsigned char *bytes,unsigned seq)
{
    u64 h=14695981039346656037ULL ^ seq;
    for(unsigned i=0;i<PAGE_BYTES;i++) h=(h^bytes[i])*1099511628211ULL;
    return h;
}""")
change("    unsigned char bytes[PAGE_BYTES];","    unsigned char *bytes=reply_bytes;")
change("while(done<sizeof(bytes))","while(done<PAGE_BYTES)")
change("bytes+done,sizeof(bytes)-done","bytes+done,PAGE_BYTES-done")
old="    u64 h=14695981039346656037ULL ^ seq;\n    for(unsigned i=0;i<PAGE_BYTES;i++) h=(h^bytes[i])*1099511628211ULL;\n    return h;"
pos=src.index("static u64 serve_page")
assert src[pos:].count(old)==1
src=src[:pos]+src[pos:].replace(old,'''    reply_generation=seq;
    if (owner_checksum && scenario) return 0;
    return checksum_bytes(bytes,seq);''')
change('    prepare_pages();','''    owner_checksum=getenv("PC_OWNER_CHECKSUM")!=NULL;
    printf("OWNER_CHECKSUM enabled=%d\\n",owner_checksum);
    prepare_pages();''')
change('signal_sem(&w_start); wait_sem(&w_done);','''signal_sem(&w_start); wait_sem(&w_done);
            CHECK(reply_generation==round_id);
            if(owner_checksum && mode) {
                CHECK(donated==-81);
                answer=checksum_bytes(reply_bytes,round_id);
            }''')
Path(sys.argv[2]).write_text(src)
