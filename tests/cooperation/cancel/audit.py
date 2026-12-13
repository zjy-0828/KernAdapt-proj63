"""Validate C-cancel kernel witnesses, and the optional plain boot wrapper."""
import argparse
import re
from pathlib import Path

def check(flag, msg):
    if not flag:
        raise ValueError(msg)

def audit(path, ext):
    lines = path.read_text().splitlines()
    text = "\n".join(lines)
    fault = re.search(r"WARNING:|\bBUG:|kernel BUG at|Oops:|Kernel panic|Invalid wait context|turning off lock debugging|possible circular locking dependency|scheduling while atomic|sleeping function called from invalid context|(?:soft|hard) lockup|RCU.*stall|blocked for more than", text, re.I)
    check(not fault, f"guest fault {fault}")
    markers=[]
    for line in lines:
        if "P63CAN_" in line:
            m=re.fullmatch(r"\[\s*\d+\.\d+\]\s+P63CAN_(\w+) (.+)",line)
            check(m is not None, line)
            fields = m[2].split()
            row=dict(field.split("=",1) for field in fields)
            check(len(row)==len(fields),"duplicate field")
            markers.append((m[1],row))
    check([k for k,_ in markers]==["HELD","DONATED","CANCEL","DONE"],"witness order")
    held,boost,cancel,done=[r for _,r in markers]
    check(len({r["sem"] for _,r in markers})==1 and int(held["sem"],16)>0,"lock identity")
    check(int(held["guard"],16)>0 and held["guard"]==boost["wait_guard"],"guard identity")
    check(len({int(held[x]) for x in ("r0","r1","writer")})==3 and min(int(held[x]) for x in ("r0","r1","writer"))>0,"distinct actors")
    check(held["writer"]==boost["writer"] and held["r0"]==boost["r0"],"actor continuity")
    check(held["base"]=="120" and held["ext"]==str(ext) and cancel["ext"]==str(ext),"scheduler class")
    check((boost["priority"],boost["other"],boost["rt"])==("19","120","1"),"donation")
    check(tuple(cancel[k] for k in ("rc","entered","restored","held","gate_clear","edge_clear"))==("-4","0","120","2","1","1"),"signal unwind")
    check(tuple(done[k] for k in ("drained","restored","reacquire"))==("2","2","1"),"release")
    times=list(map(int,[held["ns"],boost["ns"],cancel["signal_ns"],cancel["ns"],done["ns"]]))
    check(all(0<x<y for x,y in zip(times,times[1:])),"causal timestamps")
    if not ext:
        for phase in ("start","end rc=0"):
            check(re.search(r"P63CBOOT phase="+phase+r" scx=disabled lockdep=\s*debug_locks:\s*1\s*$",text,re.M),phase)
        check("reboot: Power down" in text,"powerdown")
    print(f"PASS ext={ext} selected={held['r0']} writer={held['writer']} rc=-4 priorities=120,19,120")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("serial",type=Path)
    p.add_argument("--ext",choices=(0,1),type=int,default=0)
    a=p.parse_args()
    audit(a.serial,a.ext)
