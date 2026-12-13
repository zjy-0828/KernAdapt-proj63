"""Verify a signal-free contended grant through the opt-in killable guard path."""
import re
import sys
from pathlib import Path
from audit import check

raw = Path(sys.argv[1]).read_text()
check(not re.search(r"WARNING:|Oops:|BUG:|kernel BUG at|Kernel panic|invalid wait context|lockup|turning off lock debugging|circular locking dependency|scheduling while atomic",raw,re.I),"guest fault")
patterns = [r"P63CBOOT phase=start scx=disabled lockdep=\s*debug_locks:\s*1",
            r"P63CAN_HELD sem=(\w+) r0=(\d+) r1=(\d+) writer=(\d+) guard=(\w+) base=120 ext=0 ns=(\d+)",
            r"P63CAN_DONATED sem=(\w+) writer=(\d+) r0=(\d+) priority=19 other=120 rt=1 wait_guard=(\w+) ns=(\d+)",
            r"P63CGRANT second_guard=(\w+) second=(\d+) second_prio=19 entered=0",
            r"P63CGRANT_DONE nosignal=1 rc=0 entered=1 restored=2 reacquire=1",
            r"P63CBOOT phase=end rc=0 scx=disabled lockdep=\s*debug_locks:\s*1",r"reboot: Power down"]
rows=[]
for pattern in patterns:
    matches=list(re.finditer(r"(?m)^\[\s*\d+\.\d+\]\s+"+pattern+r"\s*$",raw))
    check(len(matches)==1,pattern)
    rows.append(matches[0])
check(all(a.start()<b.start() for a,b in zip(rows,rows[1:])),"marker order")
held,first,second=rows[1:4]
check(held[1]==first[1] and held[2]==first[3] and held[3]==second[2] and held[4]==first[2] and held[5]==first[4] and held[5]!=second[1],"guard binding")
print("PASS no signal, both guards transferred donation, writer acquired, readers restored, semaphore reacquired")
