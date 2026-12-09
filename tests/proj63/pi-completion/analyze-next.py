"""Rebuild per-boot and prespecified paired decisions from all scheduled UARTs."""
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import statistics as st
import sys

def fields(line):
    return {k:int(v) for k,v in re.findall(r"(\w+)=(-?\d+)",line)}

def verify(ok, reason):
    if not ok:
        raise ValueError(reason)

def parse(folder, tag, arm, expected, factorial=False, worker_mask='2', conditional_ack=False):
    raw=(folder/(tag+".serial")).read_bytes()
    t=raw.decode(errors="replace").replace("\r","")
    meta=json.loads((folder/(tag+".json")).read_text())
    verify(meta["sha"]==hashlib.sha256(raw).hexdigest() and meta["rc"]==0, "boot/hash")
    physical_arm=arm
    arm={"k":"K","j":"K","g":"B","h":"K","e":"B","f":"K","r":"K","q":"K","0":"B","9":"K","5":"B","6":"K","7":"C","2":"K","3":"K","4":"B","1":"K","S":"K","O":"B","Y":"K","Z":"J","N":"B","M":"K","A":"K","T":"K","U":"Q","R":"J"}.get(arm,arm)
    if conditional_ack or physical_arm in "YZN" or "HANDOFF conditional=" in t:
        verify(f"HANDOFF conditional={int(conditional_ack or physical_arm in 'YZN')} owner_check=1" in t,"handoff selection")
    if physical_arm=="M" or "EARLY_SNAPSHOT enabled=" in t:
        verify(f"EARLY_SNAPSHOT enabled={int(physical_arm=='M')}" in t,"snapshot timing")
    if physical_arm in "SO" or "PLACEMENT H=" in t:
        verify(f"PLACEMENT H={int(physical_arm in 'SO')} L=1 W={worker_mask} BG=2" in t,"thread placement")
    if "PARK_EVENT enabled=" in t or physical_arm in "234":
        verify(f"PARK_EVENT enabled={int(physical_arm in '234')}" in t,"park event")
    if "SERVICE_FD enabled=" in t or physical_arm in "567":
        verify(f"SERVICE_FD enabled={int(physical_arm in '567')}" in t,"service transport")
    if physical_arm=="k" or "MAPPED_HITS enabled=" in t:
        verify(f"MAPPED_HITS enabled={int(physical_arm=='k')}" in t,"counter mapping")
    if physical_arm=="j" or "EMPTY_URGENT_FAST enabled=" in t:
        verify(f"EMPTY_URGENT_FAST enabled={int(physical_arm=='j')}" in t,"empty dispatch mode")
    if physical_arm in "gh" or "REQUEST_FD enabled=" in t:
        verify(f"REQUEST_FD enabled={int(physical_arm in 'gh')}" in t, "request transport")
    if physical_arm in "efghjk" or "OWNER_CHECKSUM enabled=" in t:
        verify(f"OWNER_CHECKSUM enabled={int(physical_arm in 'efghjk')}" in t, "checksum role")
    if physical_arm=="r" or "PREPARE_FIELDS enabled=" in t:
        verify(f"PREPARE_FIELDS enabled={int(physical_arm=='r')}" in t,"prepared fields selection")
    state="disabled" if arm in "BX" else "enabled"
    for mark in (f"FIXTURE_START arm={'J' if arm in 'PQK' else {'X':'B','W':'V'}.get(arm,arm)} n=128 ", "FIXTURE_DONE", f"PC_BEFORE {state}",
                 f"PC_AFTER {state}", f"PC_DONE {folder.name}-{tag} {physical_arm} disabled",
                 "reboot: Power down", expected["fixture"]+"  /fixture"):
        verify(mark in t,mark)
    if arm not in "BX":
        binary="progress" if arm in "PQJKVW" else "senior" if arm=="C" else ("next" if arm in "FG" else "candidate")
        if physical_arm in "123ATUR":
            binary="trial"
            verify(("LEAN_FUTEX skip_absent_rwlock=1" in t)==(physical_arm not in "123A"),"lean futex")
        if physical_arm in "13": verify("CURRENT_OWNER enabled=1" in t,"owner flag")
        verify(expected[binary]+"  /"+binary in t,"scheduler hash")
    verify("PC_FAIL" not in t and "Kernel panic" not in t,"guest status")
    if factorial and arm in "PQJKVW":
        verify(f"FACTOR arm={arm} slow={int(arm in 'QKVW')} helper={3 if arm in 'JKVW' else 0}" in t,"factor setup")
        symbol = "proj63_mutex_lock_slowpath" if arm in "QKVW" else "mutex_lock"
        verify(f"MUTEX_ORDINARY_TARGET symbol={symbol} slow_only={int(arm in 'QKVW')}" in t, "attached mutex probe")
    proof=[fields(line) for line in t.splitlines() if line.startswith("PROOF ")]
    if proof or arm in "WX":
        verify([r["mode"] for r in proof]==[0,1], "proof windows")
        for r,count in zip(proof,(8,128)):
            verify(r["guarded"]==int(arm in "WX") and count<=r["reads"]<=r["polls"], "owner observations")
            verify(r["guarded"] or r["reads"]==r["polls"], "unguarded observations")
    allrows=[fields(s) for s in t.splitlines() if s.startswith("FIXTURE_ROW ")]
    neg=[r for r in allrows if r["mode"]==0]
    rows=[r for r in allrows if r["mode"]==1]
    verify([r["seq"] for r in neg]==list(range(8)) and len(allrows)==136,"negative count")
    verify(all(r["donate"]==20 and r["restored"]==20 and not r["helped"] for r in neg),"negative")
    verify([r["seq"] for r in rows]==list(range(128)), "all requests")
    verify(all(r["donate"]==-81 and r["restored"]==20 for r in rows),"real donation and restoration")
    verify(all(r["helped"] in (0,1) and (arm in "EFGJKVW" or not r["helped"]) for r in rows),"bounded action")
    m=fields(next(s for s in t.splitlines() if s.startswith("FIXTURE_MODE mode=1 ")))
    verify(m["n"]==128 and min(m["bg0_work"],m["bg1_work"])>0,"background progress")
    waits=sorted(r["wait_ns"] for r in rows)
    zero=sum(any(y[k]==x[k] for k in ("bg0","bg1")) for x,y in zip(rows,rows[1:]))
    cpu=[list(map(int,line.split()[1:9])) for line in t.splitlines() if line.startswith("cpu ")]
    verify(len(cpu)==2,"guest CPU sample")
    busy=lambda x:sum(x)-x[3]-x[4]
    elapsed=fields(next(s for s in t.splitlines() if s.startswith("FAST count=100000 ")))["ns"]
    roles={k:m[k]/128 for k in ("w_ns","l_ns","h_ns","bg0_cpu","bg1_cpu")}
    return dict(**roles, fast=elapsed/100000,p999=waits[-1],arm=physical_arm, med=st.median(waits),p99=waits[math.ceil(.99*len(waits))-1],
                dispatch=st.median(r["dispatch_ns"] for r in rows),cpu=m["cpu_ns"]/128,
                guest_ticks=(busy(cpu[1])-busy(cpu[0]))/136, bg_rate=min(m["bg0_work"],m["bg1_work"])*1e9/m["wall_ns"],
                maxgap=max(m["bg0_maxgap"],m["bg1_maxgap"]),zero_intervals=zero,hits=sum(r["helped"] for r in rows))

def main(folder,out):
    plan=json.loads((folder/"plan.json").read_text())
    result=[]; errors={}
    for block,g in enumerate(plan["groups"],1):
        for pos,arm in enumerate(g,1):
            tag=f"{block:02}-{pos}-{arm}"
            try: result.append(dict(block=block,**parse(folder,tag,arm,plan["inputs"],any(set(g) & set("PQVWXYZTURAMSO") for g in plan["groups"]))))
            except (OSError,ValueError,KeyError,StopIteration) as exc: errors[tag]=str(exc)
    out.mkdir()
    if result:
        with (out/"boots.csv").open("w") as f:
            writer=csv.DictWriter(f,fieldnames=result[0]);writer.writeheader();writer.writerows(result)
    decisions={}
    arm_set=set("".join(plan["groups"]))
    comparisons=[("f","e90"),("r","09"),("9","0K"),("6","B5K7"),("3","4B21"),("1","BAK"),("S","BOK"),("M","BK"),("T","BAKUR"),("Y","BNKZ"),
                 ("W","XKV"),("V","BCK"),("K","BCGJ"),("J","BCG"),("G","BEF")]
    candidate,refs=next(((arm,refs) for arm,refs in comparisons if arm in arm_set),("F","BCDE"))
    for ref in refs:
        pairs=[]
        for block in range(1,7):
            by={r["arm"]:r for r in result if r["block"]==block}
            if ref in by and candidate in by:
                pairs.append({k:by[candidate][k]/by[ref][k] for k in ("med","p99","dispatch","cpu","bg_rate","maxgap","fast","p999")})
        if not pairs:continue
        ratios={k:st.median(p[k] for p in pairs) for k in pairs[0]}
        wins=sum(p["p99"]<=.95 for p in pairs)
        passed=(len(pairs)==6 and not errors and wins>=5 and ratios["med"]<1 and ratios["dispatch"]<1 and
                ratios["cpu"]<=1.05 and ratios["maxgap"]<=1.05 and ratios["bg_rate"]>=.95 and ratios["fast"]<=1.05 and
                all(not r["zero_intervals"] and (r["arm"]!=candidate or r["hits"]>0) for r in result))
        decisions[ref]=dict(pairs=pairs,median=ratios,wins=wins,pass_gate=passed)
    (out/"decision.json").write_text(json.dumps(dict(errors=errors,versus=decisions),indent=2)+"\n")
if __name__=="__main__":
    main(Path(sys.argv[1]),Path(sys.argv[2]))
