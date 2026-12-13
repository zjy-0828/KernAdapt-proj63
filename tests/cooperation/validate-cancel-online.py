"""Correlate an online cancelled down_write_killable with actual BPF records."""
import json
from pathlib import Path
import re
import sys

def check(condition,reason):
    if not condition:
        raise ValueError(reason)

def unique(items,label):
    check(len(items)==1,f"{label}: {len(items)}")
    return items[0]

def audit(log):
    def records(marker):
        return [dict(re.findall(r"(\w+)=([^\s]+)",line.split(marker,1)[1])) for line in log.splitlines() if marker in line]
    check(not re.search(r"Kernel panic|BUG:|WARNING: CPU:|Oops:|soft lockup|CANCEL_ABORT|SCX_BUG|libbpf:.*failed",log),"fault")
    held,donated,cancel,done=[unique(records("P63CAN_"+tag+" "),tag) for tag in ("HELD","DONATED","CANCEL","DONE")]
    key=held["sem"]
    check(all(r["sem"]==key for r in (donated,cancel,done)),"object")
    check(held["base"]=="120" and held["ext"]=="1" and donated["priority"]=="19" and donated["rt"]=="1" and donated["other"]=="120","actual class and priorities")
    check(donated["r0"]==held["r0"] and donated["writer"]==held["writer"] and donated["wait_guard"]==held["guard"],"wait and ownership")
    check(all(cancel[k]==v for k,v in dict(rc="-4",entered="0",restored="120",ext="1",held="2",gate_clear="1",edge_clear="1").items()),"cancel")
    check(all(done[k]==v for k,v in dict(drained="2",restored="2",reacquire="1").items()),"cleanup")
    check(unique(records("CANCEL_BEGIN "),"start")==unique(records("CANCEL_FINISH "),"finish"),"pid")
    check(log.count("EXIT: unregistered from user space")==1 and log.count('scheduler "lockcoop" enabled')==1 and log.count('scheduler "lockcoop" disabled (unregistered from user space)')==1 and log.rstrip().endswith("reboot: Power down"),"shutdown")
    check(len(re.findall(r"^ debug_locks:\s+1$",log,re.M))==2,"lockdep")
    events=records("RWSEM_PI ")
    related=[r for r in events if r["sem"]==key and r["backend"]==held["guard"] and r["owner"]==held["r0"] and r["waiter"]==held["writer"]]
    w,d,r,ret=[unique([e for e in related if int(e["kind"])==k],f"kind={k}") for k in (1,2,3,5)]
    check(d["donor"]==held["writer"] and [d["before"],d["after"],r["before"],r["after"],ret["result"]]==["120","19","19","120","-4"],"BPF priority/return")
    times=[int(s) for s in (held["ns"],w["ns"],d["ns"],donated["ns"],cancel["signal_ns"],r["ns"],ret["ns"],cancel["ns"],done["ns"])]
    check(times==sorted(times),"window order")
    check(not any(e["kind"]=="8" and e["sem"]==key and e["owner"]==held["r0"] and times[2]<=int(e["ns"])<=times[5] for e in events),"actual grant within PI window")
    total=unique(records("RWSEM_PI_TOTAL "),"counters")
    check(all(int(total[k])==v for k,v in dict(lost=0,failed=0,pressure_fault=0,donated=1,restored=1).items()),"trace completeness")
    return dict(status="PASS",object=key,guard=held["guard"],owner=held["r0"],writer=held["writer"],donate_ns=times[2],signal_ns=times[4],restore_ns=times[5],return_code=-4,in_window_grants=0)
try:
    print(json.dumps(audit(Path(sys.argv[1]).read_text()),indent=2))
except (ValueError,KeyError) as error:
    print(json.dumps({"status":"FAIL","reason":str(error)}))
    sys.exit(1)
