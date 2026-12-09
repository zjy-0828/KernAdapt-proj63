"""Build a diagnostic variant; the timed single-request fixture stays unchanged."""
import sys
from pathlib import Path
src=Path(__file__).with_name("fixture.c").read_text()
src=src.replace("int main(int argc,char **argv)", """#include <sys/mman.h>
#include <sys/wait.h>
static pthread_barrier_t *both;
static int stream;
static int service(int argc,char **argv)""")
src=src.replace("round_id=i+1+mode*10000;", "round_id=i+1+mode*10000+stream*100000;")
src=src.replace("u64 wake=ns(CLOCK_MONOTONIC);", """if (mode) {
                u32 key=wtid;
                struct v2_slot before;
                union bpf_attr at={.map_fd=once,.key=(uintptr_t)&key,.value=(uintptr_t)&before};
                CHECK(!call_bpf(BPF_MAP_LOOKUP_ELEM,&at) && before.cookie==round_id);
                at.flags=BPF_NOEXIST;
                before.cookie++;
                CHECK(call_bpf(BPF_MAP_UPDATE_ELEM,&at)<0 && errno==EEXIST);
                if (i==0) {
                    int pid=fork(), status=0;
                    CHECK(pid>=0);
                    if (!pid) { v2_retire(once,key,round_id+1); _Exit(99); }
                    CHECK(waitpid(pid,&status,0)==pid && WIFEXITED(status) && WEXITSTATUS(status)==2);
                    puts("WRONG_COOKIE_REJECTED");
                }
            }
            int sync=pthread_barrier_wait(both);
            CHECK(!sync || sync==PTHREAD_BARRIER_SERIAL_THREAD);
            u64 wake=ns(CLOCK_MONOTONIC);""")
src=src.replace("if(mode && arm=='F') v2_retire(once,wtid,round_id);","""if(mode) {
                u32 key=wtid; struct v2_slot after;
                union bpf_attr at={.map_fd=once,.key=(uintptr_t)&key,.value=(uintptr_t)&after};
                CHECK(!call_bpf(BPF_MAP_LOOKUP_ELEM,&at));
                CHECK(after.owner_tid==(u32)ltid && after.cookie==round_id && (!after.claim || after.claim==round_id));
                used=(after.claim==round_id); v2_retire(once,key,round_id);
                CHECK(call_bpf(BPF_MAP_LOOKUP_ELEM,&at)<0 && errno==ENOENT);
                printf("PAIR stream=%d worker=%d cookie=%u claim=%"PRIu64" duplicate=EEXIST retired=1\\n",stream,wtid,round_id,used);
            }""")
src+="""
int main(int argc,char **argv) {
    both=mmap(NULL,sizeof(*both),PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANONYMOUS,-1,0);
    CHECK(both!=MAP_FAILED);
    pthread_barrierattr_t attr; PT(pthread_barrierattr_init(&attr));
    PT(pthread_barrierattr_setpshared(&attr,PTHREAD_PROCESS_SHARED));
    PT(pthread_barrier_init(both,&attr,2));
    int ids[2];
    for(int i=0;i<2;i++){
        ids[i]=fork(); CHECK(ids[i]>=0);
        if(!ids[i]) {stream=i; _Exit(service(argc,argv));}
    }
    for(int i=0;i<2;i++) {int st=0; CHECK(waitpid(ids[i],&st,0)==ids[i] && WIFEXITED(st) && WEXITSTATUS(st)==0);}
    puts("PAIR_DONE"); return 0;
}
"""
Path(sys.argv[1]).write_text(src)
