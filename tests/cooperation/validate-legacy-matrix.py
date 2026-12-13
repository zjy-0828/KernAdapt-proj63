"""Check one fresh four-arm functional block with the original eight kernel oracles."""
from pathlib import Path
import sys,json,hashlib,re
here=Path(__file__).resolve()
repo=Path(sys.argv[1]).resolve()
run=Path(sys.argv[2])
sys.dont_write_bytecode=True
sys.path.insert(0,str(repo/"tests/proj63/mutex-vm"))
from analyze import decode,check_case,check_chain,CASES,CHAIN_CASES
def demand(condition,detail):
    if not condition:
        raise ValueError(detail)
results={}
for arm in ("plain","coop","pi","both"):
    meta=json.loads((run/f"{arm}.json").read_text())
    raw=(run/f"{arm}.serial").read_bytes()
    log=raw.decode().replace("\r","")
    scx=arm in ("coop","both")
    pi=arm in ("pi","both")
    demand(meta["rc"]==0 and meta["serial_sha256"]==hashlib.sha256(raw).hexdigest() and meta['finished'],arm)
    demand(not re.search(r"Kernel panic|BUG:|WARNING: CPU:|ROUTE_ATTACH_FAILED|Oops:",log),arm)
    demand(log.count("ROUTE_ATTACHED ops=lockcoop seq=1")==int(scx) and log.count('EXIT: unregistered from user space')==int(scx),arm)
    demand(f"ROUTE_DONE id={meta['boot_id']} arm={arm} active={'enabled' if scx else 'disabled'} final=disabled" in log,arm)
    rec,errors=decode(log)
    demand(not errors and len(rec["start"])==len(rec["complete"])==1,arm)
    start=rec["start"][0]
    demand(start["mode"]=="native" and start["pi_config"]==str(int(pi)) and start["critical_iters"]=="250000" and start["medium_iters"]=="12000000" and start["cpus"]=="4",arm)
    cases=list(CASES)+list(CHAIN_CASES)+["chain_retry"]
    demand([r["case"] for r in rec["begin"]]==[r["case"] for r in rec["end"]]==cases and all(r["in_lock"]==r["violations"]=="0" for r in rec["end"]),arm)
    for case in cases:
        f=check_chain if case.startswith("chain_") else check_case
        errors=f(case,[e for e in rec['event'] if e['case']==case],pi,{'mode':'native'})
        demand(not errors,(arm,case,errors))
    results[arm]=cases
print(json.dumps(dict(status="PASS",cases=results,scope="one fresh functional block on historical kernel images; no performance comparison"),indent=2))
