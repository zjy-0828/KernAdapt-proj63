#include <linux/perf_event.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
static int sample_fd;
static size_t page, ring_size;
static struct perf_event_mmap_page *ring;

static void start_worker_samples(void)
{
    struct perf_event_attr a={
        .size=sizeof(a), .type=PERF_TYPE_SOFTWARE, .config=PERF_COUNT_SW_TASK_CLOCK,
        .sample_period=50000, .sample_type=PERF_SAMPLE_IP|PERF_SAMPLE_CALLCHAIN,
        .sample_max_stack=12, .disabled=1, .exclude_hv=1
    };
    sample_fd=syscall(SYS_perf_event_open,&a,wtid,-1,-1,PERF_FLAG_FD_CLOEXEC);
    CHECK(sample_fd>=0);
    page=sysconf(_SC_PAGESIZE);
    ring_size=page*128;
    ring=mmap(NULL,page+ring_size,PROT_READ|PROT_WRITE,MAP_SHARED,sample_fd,0);
    CHECK(ring!=MAP_FAILED && ring->data_size==ring_size);
    CHECK(!ioctl(sample_fd,PERF_EVENT_IOC_ENABLE,0));
}
struct sampled_address { u64 address, symbol; char name[128]; };
static struct sampled_address addresses[4096];
static unsigned naddr;
static void note_address(u64 ip)
{
    if(ip>=PERF_CONTEXT_MAX || !ip) return;
    for(unsigned i=0;i<naddr;i++) if(addresses[i].address==ip) return;
    CHECK(naddr<4096);
    addresses[naddr++].address=ip;
}
static void stop_worker_samples(void)
{
    CHECK(!ioctl(sample_fd,PERF_EVENT_IOC_DISABLE,0));
    u64 head=__atomic_load_n(&ring->data_head,__ATOMIC_ACQUIRE);
    CHECK(head<ring_size/2 && !ring->data_tail);
    unsigned char *data=(unsigned char *)ring+ring->data_offset;
    unsigned samples=0;
    for(u64 off=0;off<head;) {
        struct perf_event_header h;
        memcpy(&h,data+off,sizeof(h));
        CHECK(h.size>=sizeof(h) && off+h.size<=head && h.type==PERF_RECORD_SAMPLE);
        u64 *v=(u64 *)(data+off+sizeof(h));
        CHECK(h.size>=sizeof(h)+16 && v[1]<=32 && h.size==sizeof(h)+16+8*v[1]);
        printf("WORKER_STACK mode=%u ip=%llx",h.misc&PERF_RECORD_MISC_CPUMODE_MASK,(unsigned long long)v[0]);
        note_address(v[0]);
        for(unsigned j=0;j<v[1];j++) {
            printf(" %llx",(unsigned long long)v[2+j]); note_address(v[2+j]);
        }
        puts(""); samples++; off+=h.size;
    }
    CHECK(samples>0);
    FILE *syms=fopen("/proc/kallsyms","r"); CHECK(syms);
    char line[512],name[128],type;
    unsigned long long addr;
    while(fgets(line,sizeof(line),syms)) {
        if(sscanf(line,"%llx %c %127s",&addr,&type,name)!=3 || !addr) continue;
        for(unsigned i=0;i<naddr;i++) {
            struct sampled_address *sym=&addresses[i];
            if(sym->address>=addr && addr>=sym->symbol) {
                sym->symbol=addr;
                snprintf(sym->name,sizeof(sym->name),"%s",name);
            }
        }
    }
    fclose(syms);
    for(unsigned i=0;i<naddr;i++) printf("WORKER_SYMBOL ip=%llx base=%llx name=%s\n",
        (unsigned long long)addresses[i].address,(unsigned long long)addresses[i].symbol,
        addresses[i].symbol ? addresses[i].name : "unresolved");
    printf("WORKER_PROFILE samples=%u bytes=%llu capacity=%zu\n",samples,(unsigned long long)head,ring_size);
    CHECK(!munmap(ring,page+ring_size) && !close(sample_fd));
}
