"""Inject deferred cancellation of the publisher during a real PI request."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
edit("static void *high(", """static pthread_t publisher;
static bool cancel_injected;
static void *high(""")
edit("        h_got=ns(CLOCK_MONOTONIC);", """        h_got=ns(CLOCK_MONOTONIC);
        if (scenario && round_id==10001) {
            CHECK((__atomic_load_n(&gate.__data.__lock,__ATOMIC_RELAXED)&0x3fffffffU)==(unsigned)htid);
            PT(pthread_cancel(publisher));
            cancel_injected=true;
        }""")
edit("int main(int argc", """static void verify_cancel(void *unused)
{
    (void)unused;
    CHECK(cancel_injected && round_id==10001 && task(ltid).priority==20);
    CHECK(atomic_load(&ack.state)==round_id*4+DRAINED);
    CHECK((__atomic_load_n(&gate.__data.__lock,__ATOMIC_RELAXED)&0x3fffffffU)==0);
    CHECK(ack_begin(round_id+1,round_id) && !ack_finish(round_id));
    puts("CANCEL_PASS generation=10001 restored=20 unlocked=1 drained=1 next_generation=1");
    fflush(stdout);
    _Exit(0);
}
int main(int argc""")
edit("    pin(1);", "    publisher=pthread_self();\n    pthread_cleanup_push(verify_cancel,NULL);\n    pin(1);")
edit("    return 0;\n}", "    pthread_cleanup_pop(0);\n    return 1;\n}")
Path(sys.argv[2]).write_text(s)
