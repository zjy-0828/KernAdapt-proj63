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
src=src.replace("u64 wake=ns(CLOCK_MONOTONIC);", """if(mode) {
                CHECK(generation && !shared_cancel(slots,wtid+1,generation));
                CHECK(!shared_retire(slots,wtid+1,generation));
                CHECK(!shared_publish(slots,ltid,wtid,round_id+1,previous_service,owner_ticks,helper_ticks));
                if(i%4==0) {
                    CHECK(shared_cancel(slots,wtid,generation));
                    CHECK(!shared_cancel(slots,wtid,generation));
                }
            }
            int sync=pthread_barrier_wait(both);
            CHECK(!sync || sync==PTHREAD_BARRIER_SERIAL_THREAD);
            u64 wake=ns(CLOCK_MONOTONIC);""")
src=src.replace("if(mode && (arm=='J'||arm=='V') && generation) CHECK(shared_retire(slots,wtid,generation));","""if(mode) {
                u64 claim=__atomic_load_n(&slots[wtid&63].req.claim,__ATOMIC_ACQUIRE);
                u64 phase=generation>>6;
                CHECK(i%4 ? (claim==phase || claim==phase+1) : claim==phase+2);
                if(i%4) {
                    if(claim==phase+1) CHECK(!shared_cancel(slots,wtid,generation));
                    CHECK(shared_retire(slots,wtid,generation));
                }
                CHECK(!shared_retire(slots,wtid,generation));
                printf("PAIR stream=%d worker=%d cookie=%u cancelled=%d claimed=%d stale_rejected=1\\n",stream,wtid,round_id,i%4==0,claim==phase+1);
            }""")
assert "PAIR stream=" in src, "retirement validation was not installed"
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
