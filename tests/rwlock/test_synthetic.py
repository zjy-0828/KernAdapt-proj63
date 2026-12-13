#!/usr/bin/env python3
"""Synthetic-only functional parser tests; no device/fixture/kernel execution."""
from audit_typed_reader import audit, AuditError

def ptr(value):
    return f"{value:016x}"

def make(arm,prefix=True):
    # Artificial local IDs and addresses (not actual kernel pointers).
    rows=["SYNTHETIC TEST DATA - NOT GUEST EVIDENCE",
          "Kernel command line: console=ttyS0 panic=1 oops=panic loglevel=7",
          f"P63RUN_BOOT id=synthetic-{arm} arm={arm}",
          "P63RUN_ENV cpus=0-5 controller=0 panic_on_oops=1 console_loglevel=7 scx=disabled",
          "P63RUN_TRIGGER_BEGIN path=/sys/module/proj63_typed_reader_fixture/parameters/run value=1",
          f"P63TR_START pi={int(arm!='A')} slot_pi={int(arm=='C')} cpus=6",
          f"P63TR_DISTINCT legacy={ptr(16)} new={ptr(32)} legacy_unchanged=1 uncontended=1"]
    ns=1000
    for n in (2,3):
        base=n*100
        readers=[base+1+i for i in range(n)]
        writer=base+9
        backend=base*16
        gate=backend+8 if arm!="A" else 0
        guards=[backend+32,backend+64]
        if arm=="C":
            for i in (0,1):
                rows.append(f"P63TR_SLOT n={n} slot={i} reader={readers[i]} guard={ptr(guards[i])} owner={readers[i]} depth=1")
        for first in range(n):
            left=n-first
            edge=guards[first] if arm=="C" and first<2 else 0
            gate_owner=writer if arm!="A" else 0
            count=left if arm!="A" else -1
            raw_cnts=(512*left+256) if arm=="A" else 0
            raw_locked=int(arm=="A")
            ns+=100
            rows.append(f"P63TR_STAGE n={n} first={first} left={left} writer={writer} backend={ptr(backend)} gate={ptr(gate)} blocked={ptr(edge)} entered=0 ns={ns} gate_owner={gate_owner} backend_count={count} raw_cnts=0x{raw_cnts:x} raw_wait_lock={raw_locked}")
            for i,tid in enumerate(readers):
                receiver=(arm=="C" and first<2 and i==first)
                rows.append(f"P63TR_ACTOR n={n} first={first} index={i} tid={tid} base=120 eff={19 if receiver else 120} released={int(i<first)} class={3 if receiver else 1}")
        for i,tid in enumerate(readers):
            rows.append(f"P63TR_READER_DONE n={n} index={i} tid={tid} before=120 after=120 final=120")
        rows.append(f"P63TR_CASE n={n} exclusive=1 drained=1 restored={n} reacquire=1")
    rows.extend([f"P63TR_RAW hard_kind=raw_spinlock soft_kind=native_rwlock hard=1 irq_off=1 hard_held=1 hard_irq_held=1 hard_try=0 hard_released=1 soft=1 soft_try=0 hard_value=67 soft_value=68 hard_lock={ptr(64)} soft_lock={ptr(96)}",
                 "P63TR_DONE cases=2 raw=1 legacy=1",
                 "P63RUN_TRIGGER_END rc=0",
                 "P63RUN_SHUTDOWN clean=1",
                 "[   10.123456] reboot: Power down"])
    if prefix:
        rows=[f"<6>[    {i}.000001] {l}" if l.startswith("P63TR_") else l
              for i,l in enumerate(rows)]
    return ("\r\n".join(rows)+"\r\n").encode("ascii")

def replace_once(raw,a,b):
    a=a.encode(); b=b.encode()
    assert raw.count(a)==1, (a,raw.count(a))
    return raw.replace(a,b,1)

def reject(raw,arm,why=None):
    try:
        audit(raw,arm)
    except (AuditError,UnicodeError) as ex:
        if why is not None:
            assert why in str(ex),(why,str(ex))
        return
    raise AssertionError("accepted invalid synthetic fixture")

def main():
    a,b,c=(make(x) for x in ("A","B","C"))
    for ar,raw in zip(("A","B","C"),(a,b,c)):
        r=audit(raw,ar)
        assert r["arm"]==ar and r["marker_counts"]["ACTOR"]==13
        assert r["marker_counts"]["STAGE"]==5 and r["marker_counts"]["READER_DONE"]==5
        assert r["cases"][0]["sequential_receiver_indices"]==([0,1] if ar=="C" else [])
        assert r["cases"][1]["anonymous_final_reader"]==(ar=="C")
        assert r["hard_irq_control"]=={"lock_kind":"raw_spinlock_t","hardirq":True,
                "irq_disabled_before_and_held":True,"held":True,
                "failed_exclusive_try":True,"released":True,"value":67}
        assert r["soft_irq_control"]=={"lock_kind":"rwlock_t","native":True,
                "softirq":True,"failed_read_try_under_write":True,"value":68}
        assert r["native_rwlock_hardirq_verified"] is False
        assert r["typed_lock_irq_or_bh_verified"] is False and "raw_irq_bh" not in r
    assert audit(make("C",prefix=False),"C")["marker_counts"]["SLOT"]==4
    # Wrong arm/config identity.
    reject(c,"B","marker counts")
    reject(replace_once(a,"P63TR_START pi=0 slot_pi=0 cpus=6","P63TR_START pi=0 slot_pi=0 cpus=4"),"A","START")
    # Unselected, selected and restored classes/prios can never be inferred from PID alone.
    selected="P63TR_ACTOR n=2 first=0 index=0 tid=201 base=120 eff=19 released=0 class=3"
    unselected="P63TR_ACTOR n=2 first=0 index=1 tid=202 base=120 eff=120 released=0 class=1"
    reject(replace_once(c,selected,selected.replace("class=3","class=1")),"C","ACTOR0")
    reject(replace_once(c,unselected,unselected.replace("class=1","class=2")),"C","ACTOR1")
    reject(replace_once(c,selected,selected.replace("eff=19","eff=120")),"C","ACTOR0")
    reject(replace_once(c,unselected,unselected.replace("eff=120","eff=19")),"C","ACTOR1")
    reject(replace_once(c,unselected,unselected.replace("tid=202","tid=201")),"C","duplicate actor")
    prior="P63TR_ACTOR n=2 first=1 index=0 tid=201 base=120 eff=120 released=1 class=1"
    reject(replace_once(c,prior,prior.replace("tid=201","tid=799")),"C","identity drift")
    reject(replace_once(c,prior,prior.replace("released=1","released=0")),"C","ACTOR0")
    # Exact slot/owner and blocked-on edge (no cross-object substitute).
    slot=f"P63TR_SLOT n=2 slot=0 reader=201 guard={ptr(3232)} owner=201 depth=1"
    reject(replace_once(c,slot,slot.replace("owner=201","owner=209")),"C","SLOT identity")
    reject(replace_once(c,slot,slot.replace("depth=1","depth=0")),"C","SLOT0")
    reject(replace_once(c,slot,slot.replace("reader=201","reader=204").replace("owner=201","owner=204")),"C","SLOT/actor")
    edges=f"backend={ptr(3200)} gate={ptr(3208)} blocked={ptr(3232)}"
    reject(replace_once(c,edges,edges.replace(ptr(3232),ptr(3264))),"C","guard witness")
    reject(replace_once(c,edges,edges.replace(ptr(3208),ptr(16))),"C","gate distinct")
    reject(replace_once(c,edges,edges.replace(ptr(3200),ptr(3232))),"C","backend/writer")
    # Real A and B/C backend count and wait-state witnesses.
    a_stage="entered=0 ns=1100 gate_owner=0 backend_count=-1 raw_cnts=0x500 raw_wait_lock=1"
    reject(replace_once(a,a_stage,a_stage.replace("0x500","0x300")),"A","native waiting")
    reject(replace_once(a,a_stage,a_stage.replace("raw_wait_lock=1","raw_wait_lock=0")),"A","native waiting")
    b_stage="entered=0 ns=1100 gate_owner=209 backend_count=2 raw_cnts=0x0 raw_wait_lock=0"
    reject(replace_once(b,b_stage,b_stage.replace("backend_count=2","backend_count=1")),"B","rwbase/guard")
    reject(replace_once(b,b_stage,b_stage.replace("gate_owner=209","gate_owner=201")),"B","rwbase/guard")
    reject(replace_once(b,b_stage,b_stage.replace("entered=0","entered=1")),"B","STAGE")
    c_overflow=f"n=3 first=2 left=1 writer=309 backend={ptr(4800)} gate={ptr(4808)} blocked={ptr(0)}"
    reject(replace_once(c,c_overflow,c_overflow.replace("left=1","left=0")),"C","STAGE")
    reject(replace_once(c,c_overflow,c_overflow.replace(ptr(0),ptr(4832))),"C","guard witness")
    # Independent read release and final base restoration.
    done="P63TR_READER_DONE n=2 index=0 tid=201 before=120 after=120 final=120"
    reject(replace_once(c,done,done.replace("after=120","after=19")),"C","reader DONE")
    reject(replace_once(c,done,done.replace("tid=201","tid=202")),"C","reader DONE")
    reject(replace_once(c,"P63TR_CASE n=3 exclusive=1 drained=1 restored=3 reacquire=1",
                           "P63TR_CASE n=3 exclusive=1 drained=0 restored=3 reacquire=1"),"C","CASE")
    # Monotonic checkpoints and strict record ordering.
    reject(replace_once(c,"ns=1200 ","ns=1100 "),"C","non-increasing")
    lines=c.splitlines(keepends=True)
    stage_i=next(i for i,l in enumerate(lines) if b"P63TR_STAGE n=2 first=0" in l)
    actor_i=stage_i+1
    bad=list(lines); bad[stage_i],bad[actor_i]=bad[actor_i],bad[stage_i]
    reject(b"".join(bad),"C","expected STAGE")
    done_line=next(l for l in lines if b"P63TR_DONE " in l)
    end_i=next(i for i,l in enumerate(lines) if b"P63RUN_TRIGGER_END " in l)
    reject(b"".join(lines[:end_i]+[done_line]+lines[end_i:]),"C","counts")
    reject(c+done_line,"C","outside P63RUN")
    reject(b"".join(l for l in lines if b"P63TR_DONE " not in l),"C","counts")
    reject(c+b"P63TR_UNEXPECTED foo=1\r\n","C","unknown fixture")
    reject(replace_once(c,selected,selected+" extra=1"),"C","field count")
    reject(replace_once(c,selected,selected.replace("class=3","eff=3")),"C","expected field")
    reject(replace_once(c,slot,slot.replace(ptr(3232),"0x123")),"C","pointer form")
    reject(c+b"garbage P63TR_CASE n=2\r\n","C","malformed")
    # Wrapper values and host rc/config are separate runner gates, but
    # every inner witness must be strictly inside unique trigger markers.
    reject(c.replace(b"P63RUN_TRIGGER_BEGIN",b"P63RUN_TRIG_BEGIN",1),"C","trigger boundaries")
    reject(c+b"P63RUN_TRIGGER_END rc=0\r\n","C","trigger boundaries")
    # A valid pair must not mask any additional malformed trigger token.
    for bad_trigger in (b"garbage P63RUN_TRIGGER_BEGIN path=x",
                        b"badP63RUN_TRIGGER_BEGIN path=x",
                        b"P63RUN_TRIGGER_END\trc=0",
                        b"P63RUN_TRIGGER_BEGIN=1",
                        b"P63RUN_TRIGGER_END_UNEXPECTED rc=0"):
        reject(c+bad_trigger+b"\r\n","C","malformed or multiple P63RUN trigger token")
    reject(replace_once(c,"P63RUN_TRIGGER_END rc=0",
                           "P63RUN_TRIGGER_END rc=0 P63RUN_TRIGGER_BEGIN path=x"),
           "C","malformed or multiple P63RUN trigger token")
    lines=c.splitlines(keepends=True)
    start_i=next(i for i,l in enumerate(lines) if b"P63TR_START " in l)
    begin_i=next(i for i,l in enumerate(lines) if b"P63RUN_TRIGGER_BEGIN " in l)
    outside=list(lines); outside[start_i],outside[begin_i]=outside[begin_i],outside[start_i]
    reject(b"".join(outside),"C","outside P63RUN")
    assert audit(c,"C")["runner_qualification"]=="not evaluated by this parser"
    raw=f"hard_lock={ptr(64)} soft_lock={ptr(96)}"
    reject(replace_once(c,raw,raw.replace(ptr(96),ptr(64))),"C","RAW distinct")
    # v4 hard/soft context controls cannot be inferred from the old RAW schema.
    kinds="hard_kind=raw_spinlock soft_kind=native_rwlock"
    for wrong in ("hard_kind=native_rwlock soft_kind=raw_spinlock",
                  "hard_kind=rwlock soft_kind=native_rwlock",
                  "hard_kind=raw_spinlock soft_kind=raw_spinlock",
                  "hard_kind=raw_spinlock_t soft_kind=native_rwlock"):
        reject(replace_once(c,kinds,wrong),"C","invalid control kind")
    reject(replace_once(c,kinds,"soft_kind=native_rwlock hard_kind=raw_spinlock"),
           "C","expected field")
    reject(replace_once(c,kinds,kinds+" hard_kind=raw_spinlock"),"C","field count")
    reject(replace_once(c,kinds,"hard_kind=raw_spinlock"),"C","field count")
    new_raw="hard_kind=raw_spinlock soft_kind=native_rwlock hard=1 irq_off=1 hard_held=1 hard_irq_held=1 hard_try=0 hard_released=1 soft=1 soft_try=0 hard_value=67 soft_value=68"
    old_raw="hard=1 irq_off=1 hard_try=0 soft=1 soft_try=0 hard_value=67 soft_value=68"
    reject(replace_once(c,new_raw,old_raw),"C","field count")
    for field,expected,wrong in (("hard",1,0),("irq_off",1,0),("hard_held",1,0),
                                 ("hard_irq_held",1,0),("hard_try",0,1),
                                 ("hard_released",1,0),("soft",1,0),("soft_try",0,1),
                                 ("hard_value",67,68),("soft_value",68,67)):
        bad=new_raw.replace(f" {field}={expected}",f" {field}={wrong}",1)
        assert bad!=new_raw
        reject(replace_once(c,new_raw,bad),"C","RAW field value mismatch")
    reject(replace_once(c,"hard_held=1 ",""),"C","field count")
    reject(replace_once(c,raw,raw.replace(ptr(64),ptr(0))),"C","RAW distinct")
    raw_line=next(l for l in lines if b"P63TR_RAW " in l)
    reject(b"".join(lines[:end_i]+[raw_line]+lines[end_i:]),"C","counts")
    # Full raw, including faults after a successful DONE marker.
    reject(b"[ 0.1] WARNING: early boot\r\n"+c,"C","fault marker")
    for fault in (b"[ 10.0] WARNING: CPU: 0",b"BUG: scheduling while atomic",
                  b"kernel BUG at kernel/locking/example.c:12",b"Oops: 0000",
                  b"[ BUG: Invalid wait context ]",
                  b"Kernel panic - not syncing",b"possible circular locking dependency detected",
                  b"possible recursive locking detected",b"turning off lock debugging",
                  b"rcu: INFO: RCU stall",b"INFO: task foo blocked for more than 120 seconds",
                  b"watchdog: hard LOCKUP",b"timeout expired",b"------------[ cut here ]------------"):
        reject(c+fault+b"\r\n","C","fault marker")
    reject(c+b"\xff","C")
    print("SYNTHETIC_ONLY_PASS: A/B/C exact witness streams, identities/classes/slot/gate/counts/order, negative and overflow, final restoration, mixed context control kinds/actual held/IRQ/released values, old schema rejection, malformed/duplicate/missing/unknown records, full raw fault scanning. No actual guest data.")
if __name__=="__main__":
    main()
