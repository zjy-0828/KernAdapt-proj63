"""Audit one guest serial against the kernel fixture and LockCoop ring records."""
import argparse
import hashlib
import json
import pathlib
import re
import sys

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def one(items, label):
    require(len(items) == 1, f"{label}: expected one, got {len(items)}")
    return items[0]

def fields(line):
    return dict(re.findall(r"(\w+)=([^\s]+)", line))

def audit(path):
    data = path.read_bytes()
    log = data.decode("ascii").replace("\r\n", "\n")
    require(not re.search(r"BUG:|WARNING: CPU:|Oops:|Kernel panic|WORKLOAD_ABORT|lost events|soft lockup|hard LOCKUP|invalid wait context|possible circular locking dependency|blocked for more than|detected stalls|SCX_BUG|libbpf:.*failed", log, re.I), "fault")
    def records(marker):
        return [fields(line.split(marker, 1)[1]) for line in log.splitlines() if marker in line]
    begin = one(records("WORKLOAD_BEGIN "), "begin")
    require(begin == one(records("WORKLOAD_FINISH "), "finish"), "loader identity")
    marks = ['scheduler "lockcoop" enabled','WORKLOAD_BEGIN ','P63TR_DONE cases=2 raw=1 legacy=1','WORKLOAD_TRIGGER_RETURN','scheduler "lockcoop" disabled (unregistered from user space)','EXIT: unregistered from user space','WORKLOAD_FINISH ','reboot: Power down']
    positions = [log.index(m) for m in marks]
    require(positions == sorted(positions) and all(log.count(m)==1 for m in marks), "guest witness order")
    require(len(re.findall(r"^ debug_locks:\s+1$", log, re.M))==2, "lockdep snapshots")
    total = one(records("RWSEM_PI_TOTAL "), "PI counters")
    for k,v in dict(donated=4,restored=4,replaced=0,lost=0,failed=0,pressure_fault=0).items():
        require(int(total[k])==v, k)
    events = records("RWSEM_PI ")
    windows=[]
    for n in (2,3):
        def fixture(marker):
            return [s for s in records("P63TR_"+marker+" ") if int(s["n"])==n]
        case=one(fixture("CASE"),"case")
        require(all(int(case[k])==v for k,v in dict(exclusive=1,drained=1,restored=n,reacquire=1).items()), "fixture result")
        for slot in (0,1):
            identity=one([s for s in fixture("SLOT") if int(s["slot"])==slot],"slot")
            stage=one([s for s in fixture("STAGE") if int(s["first"])==slot],"stage")
            actor=one([s for s in fixture("ACTOR") if int(s["first"])==slot and int(s["index"])==slot],"selected reader")
            owner=identity["reader"]
            key=stage["backend"]
            guard=identity["guard"]
            writer=stage["writer"]
            require(owner==identity["owner"]==actor["tid"] and guard==stage["blocked"] and stage["entered"]=="0" and actor["base"]=="120" and actor["eff"]=="19" and actor["class"]=="3","kernel identity and class")
            fan=[e for e in events if e['sem']==key and e['backend']==guard and e['owner']==owner and e['waiter']==writer and int(e['role'])==2+slot]
            wait,loan,restore=[one([e for e in fan if int(e["kind"])==k],f"event {k}") for k in (1,2,3)]
            start,end=int(loan['ns']),int(restore['ns'])
            require(int(wait['ns'])<=start<end and loan["donor"]==writer and (loan["before"],loan["after"],restore["before"],restore["after"])==("120","19","19","120"),"donation/restoration")
            slices=[int(e["ns"]) for e in events if e["kind"]=="8" and e["owner"]==owner and e["sem"]==key]
            require(not any(start<=ts<=end for ts in slices),"extra slice during PI")
            windows.append(dict(readers=n,slot=slot,owner=owner,waiter=writer,sem=key,guard=guard,donate_ns=start,restore_ns=end,outside_slice_ns=slices))
    return dict(status="PASS",kernel_fixture_cases=2,windows=windows,cancellation="unverified",sha256=hashlib.sha256(data).hexdigest())

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("serial",type=pathlib.Path)
    try:
        print(json.dumps(audit(parser.parse_args().serial),indent=2))
    except (ValueError,KeyError,OSError) as exc:
        print(json.dumps({"status":"FAIL","reason":str(exc)}))
        sys.exit(1)
