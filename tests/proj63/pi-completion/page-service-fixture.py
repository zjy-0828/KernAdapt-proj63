"""Build the matched, warm-cache POSIX read service from the frozen fixture."""
from pathlib import Path
import sys

p=Path(__file__).resolve().parent
src=(p/"fixture.c").read_text()
def change(old,new):
    global src
    if src.count(old)!=1:
        raise ValueError(old)
    src=src.replace(old,new)
change("static void *high(void *arg)", """enum { FILE_PAGES=64 };
static int page_fd;
static u64 oracle[2][129];
static unsigned char file_byte(unsigned page, unsigned pos)
{
    return (unsigned char)(page*31u + pos*47u + pos/7);
}
static void prepare_pages(void)
{
    char name[]="/tmp/pc-pages-XXXXXX";
    int fd=mkstemp(name);
    CHECK(fd>=0);
    unsigned char page[PAGE_BYTES];
    for(unsigned j=0;j<FILE_PAGES;j++) {
        for(unsigned k=0;k<PAGE_BYTES;k++) page[k]=file_byte(j,k);
        CHECK(write(fd,page,sizeof(page))==(ssize_t)sizeof(page));
    }
    CHECK(!close(fd));
    page_fd=open(name,O_RDONLY|O_CLOEXEC);
    CHECK(page_fd>=0 && !unlink(name));
    for(unsigned m=0;m<2;m++) for(unsigned i=1;i<=128;i++) {
        unsigned seq=i+10000*m;
        u64 h=14695981039346656037ULL ^ seq;
        for(unsigned k=0;k<PAGE_BYTES;k++) h=(h^file_byte(seq%FILE_PAGES,k))*1099511628211ULL;
        oracle[m][i]=h;
    }
}
static u64 serve_page(unsigned seq)
{
    unsigned char bytes[PAGE_BYTES];
    off_t offset=(off_t)(seq%FILE_PAGES)*PAGE_BYTES;
    size_t done=0;
    while(done<sizeof(bytes)) {
        ssize_t n=pread(page_fd,bytes+done,sizeof(bytes)-done,offset+done);
        if(n<0 && errno==EINTR) continue;
        CHECK(n>0);
        done+=(size_t)n;
    }
    u64 h=14695981039346656037ULL ^ seq;
    for(unsigned i=0;i<PAGE_BYTES;i++) h=(h^bytes[i])*1099511628211ULL;
    return h;
}
static void *high(void *arg)""")
change("answer=checksum(round_id);","answer=serve_page(round_id);")
change("u64 expected=checksum(round_id);","u64 expected=oracle[mode][i+1];")
change("    colocate=getenv",'''    CHECK(count==128);
    prepare_pages();
    puts("PAGE_SERVICE bytes=16384 pages=64 warm=1 expected=independent");
    colocate=getenv''')
change('    puts("FIXTURE_DONE");','    CHECK(!close(page_fd));\n    puts("FIXTURE_DONE");')
Path(sys.argv[1]).write_text(src)
