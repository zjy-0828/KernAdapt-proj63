"""Pair off-loop probes in the same H PI syscall; durations are wall time."""
import csv
from decimal import Decimal
from pathlib import Path
import re,subprocess,sys,io

root=Path(sys.argv[1])
decoder=Path(__file__).with_name("h-futex-trace.py")
samples=list(csv.DictReader(io.StringIO(subprocess.check_output(
    [sys.executable,str(decoder),str(root)],text=True))))
w=csv.writer(sys.stdout,lineterminator="\n")
w.writerow("boot seq tid exit_kind branch_enter_ns branch_leave_ns branch_wall_ns scheduled_off_ns h_lock_cpu_ns".split())
for boot in dict.fromkeys(r["boot"] for r in samples):
    trace=(root/(boot+".serial")).read_text(errors="replace")
    marks=[(int(tid),int(Decimal(t)*1_000_000_000),event) for tid,t,event in re.findall(
        r"-(\d+)\s+\[\d+\]\s+\S+\s+(\d+\.\d+): spin_(in|retry|sleep):",trace)]
    used=0
    for r in (r for r in samples if r["boot"]==boot):
        marks_here=[(ns,kind) for tid,ns,kind in marks if tid==int(r["tid"]) and int(r["enter_ns"])<=ns<=int(r["exit_ns"])]
        assert len(marks_here)%2==0 and marks_here,(boot,r["seq"],marks_here)
        for (start,enter),(end,leave) in zip(marks_here[::2],marks_here[1::2]):
            assert enter=="in" and leave in {"sleep","retry"}
            switch=[s.split("@") for s in r["sched_events"].split("|") if s and s.split("@")[0] in {"block","run"}]
            off=0
            for (prev,b),(nxt,c) in zip(switch[::2],switch[1::2]):
                assert (prev,nxt)==("block","run")
                off+=max(0,min(end,int(c))-max(start,int(b)))
            w.writerow([boot,r["seq"],r["tid"],leave,start,end,end-start,off,r["H_lock_cpu_ns"]])
        used+=len(marks_here)
    assert used==len(marks)
