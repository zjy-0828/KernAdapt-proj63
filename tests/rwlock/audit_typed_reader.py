#!/usr/bin/env python3
"""Strict offline functional audit of the frozen v4-hardctx typed-reader fixture.

This checks the kernel fixture witness stream only. No launch, build, timing,
policy change, or performance claim. An external runner must independently
qualify actual config/kernel/guest, CPU affinity, trigger/exit and timeout.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PINNED = {
    "provenance/fixture-v4-hardctx.c": "6396391ea3da865c05e58a9dffbf36df72b1a710369c938662959f8747d1d331",
    "provenance/README-v4-hardctx.md": "3fcb3de4e6192fb9d9451ba1b72d6f1ca884ae4a580c51154dd42945229c1ddd",
    "provenance/fixture-v4-hardctx.patch": "f04d410e50289290ccebd32190b55c5bb0ccc125a6e22044587050369d217cc5",
    "provenance/fixture-v3b-to-v4-hardctx.diff": "01df7893bdfaedd42e73dc87823e904d6d77cdb0f2d147d6753317ee3451a9ea",
    "provenance/thread-rwlock-reader-pi-v2.patch": "ab9e5961d0058b9979760914482c1817521cb0d85081079085e2cc11b63a2835",
    "provenance/v2/audit_typed_reader.py": "67d0caffa4cc5d0dc368dceb4002cc68e486d52f56ac1b9db7b6c442a01744ea",
    "provenance/v2/test_synthetic.py": "486b449fb54e3e716800343e04e0fb2513871280cef0ee9ac4db830653682123",
}

# Field order and exact names from frozen fixture-v4-hardctx.c.
# All non-RAW fields are unchanged from v3b. No fabricated real serial
# example is used; the old v3b RAW schema does not qualify this fixture.
SCHEMA = {
    "START": "pi slot_pi cpus",
    "DISTINCT": "legacy new legacy_unchanged uncontended",
    "SLOT": "n slot reader guard owner depth",
    "STAGE": "n first left writer backend gate blocked entered ns gate_owner backend_count raw_cnts raw_wait_lock",
    "ACTOR": "n first index tid base eff released class",
    "READER_DONE": "n index tid before after final",
    "CASE": "n exclusive drained restored reacquire",
    "RAW": "hard_kind soft_kind hard irq_off hard_held hard_irq_held hard_try hard_released soft soft_try hard_value soft_value hard_lock soft_lock",
    "DONE": "cases raw legacy",
}
POINTERS = {
    ("DISTINCT","legacy"), ("DISTINCT","new"),
    ("SLOT","guard"), ("STAGE","backend"), ("STAGE","gate"), ("STAGE","blocked"),
    ("RAW","hard_lock"), ("RAW","soft_lock"),
}
CONTROL_KINDS = {
    ("RAW","hard_kind"): "raw_spinlock",
    ("RAW","soft_kind"): "native_rwlock",
}
HEXADECIMAL = re.compile(r"[0-9a-f]{16}")
DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*)")
COUNTER_HEX = re.compile(r"0x[0-9a-f]+")
# Exact printk/dmesg standard prefixes; accept bare message lines for a
# separately documented capture channel. No substring/near-neighbor matching.
PREFIX = re.compile(r"^(?:<[0-7]>)?(?:\[\s*\d+\.\d{1,9}\]\s+)?")
MARKER = re.compile(r"^P63TR_([A-Z_]+)(?: (.*))?$")
# P63RUN_* belongs to the independent runner. Only the two trigger
# boundary names delimit fixture witnesses; all values, external environment,
# lockdep state, shutdown and QEMU host exit/timeout remain runner-owned.
TRIGGER = re.compile(r"^P63RUN_TRIGGER_(BEGIN|END)(?: .+)?$")
TRIGGER_TOKEN = re.compile(r"P63RUN_TRIGGER_(?:BEGIN|END)")
FAULT = re.compile(
    r"(?:\bBUG:|\bkernel BUG at\b|\bWARNING:|\bOops:|\bKernel panic\b|\bcut here\b|"
    r"\b(?:KASAN|KCSAN|UBSAN|KFENCE):|\bDEBUG_LOCKS_WARN_ON\b|"
    r"\bUnable to handle kernel\b|\bgeneral protection fault\b|\binvalid opcode\b|"
    r"\bscheduling while atomic\b|\bsleeping function called from invalid context\b|"
    r"\bpossible (?:circular locking dependency|recursive locking|unsafe locking scenario|deadlock)\b|"
    r"\binconsistent lock state\b|\bbad unlock balance\b|\bheld lock freed\b|"
    r"\bturning off lock debugging\b|\btrying to register non-static key\b|\blockdep.*(?:error|failed|disabled|warning|not enabled)\b|"
    r"\bsuspicious RCU usage\b|\bRCU\b.*\bstall\b|\bblocked for more than\b|"
    r"\b(?:soft|hard) lockup\b|\bhung task\b|"
    r"\bPC_FAIL\b|\bP63TR_FAIL\b|\b(?:timed out|timeout expired)\b)",
    re.IGNORECASE,
)

class AuditError(ValueError):
    pass

def require(ok, why):
    if not ok:
        raise AuditError(why)

def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def verify_identity():
    result={}
    for rel,expected in PINNED.items():
        actual=sha((HERE/rel).read_bytes())
        require(actual==expected,"frozen input SHA mismatch "+rel)
        result[rel]=actual
    return result

def parse_fields(kind, payload, line):
    expected=SCHEMA[kind].split()
    require(payload is not None, f"line {line}: absent fields {kind}")
    fields=payload.split(" ")
    require(len(fields)==len(expected),f"line {line}: field count {kind}")
    result={}
    for token,key in zip(fields,expected):
        require(token.startswith(key+"=") and token.count("=")==1,
                f"line {line}: expected field {key} in {kind}")
        value=token[len(key)+1:]
        if (kind,key) in POINTERS:
            # %px on the intended x86-64 guest: fixed, raw numeric pointer.
            # Unexpected representation fails closed rather than guessing.
            require(bool(HEXADECIMAL.fullmatch(value)),
                    f"line {line}: invalid pointer form {key}")
            value=int(value,16)
        elif (kind,key) in CONTROL_KINDS:
            require(value==CONTROL_KINDS[(kind,key)],
                    f"line {line}: invalid control kind {key}")
        elif (kind,key)==("STAGE","raw_cnts"):
            require(bool(COUNTER_HEX.fullmatch(value)),f"line {line}: raw count form")
            parsed=int(value,16)
            require(f"0x{parsed:x}"==value,f"line {line}: noncanonical raw count")
            value=parsed
        else:
            require(bool(DECIMAL.fullmatch(value)),f"line {line}: invalid decimal {key}")
            parsed=int(value)
            require(str(parsed)==value,f"line {line}: noncanonical decimal {key}")
            value=parsed
        result[key]=value
    return result

def decode(raw):
    # Strict decode avoids silent replacement in recognized or fault records.
    lines=raw.decode("utf-8",errors="strict").splitlines()
    rows=[]; begin=[]; end=[]
    for i,line in enumerate(lines,1):
        require(not FAULT.search(line),f"line {i}: kernel/runner fault marker")
        body=PREFIX.sub("",line,count=1)
        scope=TRIGGER.fullmatch(body)
        trigger_tokens=TRIGGER_TOKEN.findall(line)
        require(not trigger_tokens or (len(trigger_tokens)==1 and scope is not None),
                f"line {i}: malformed or multiple P63RUN trigger token")
        if scope:
            (begin if scope.group(1)=="BEGIN" else end).append(i)
        hit=MARKER.fullmatch(body)
        if hit:
            kind,payload=hit.groups()
            if kind in SCHEMA:
                rows.append((kind,parse_fields(kind,payload,i),i))
            else:
                raise AuditError(f"line {i}: unknown fixture marker {kind}")
        else:
            require("P63TR_" not in line,f"line {i}: malformed fixture or outer marker")
    require(len(begin)==len(end)==1 and begin[0]<end[0],
            "missing/duplicate/invalid P63RUN trigger boundaries")
    require(rows and all(begin[0]<line<end[0] for _,_,line in rows),
            "fixture witness outside P63RUN trigger boundaries")
    return rows

def audit(raw, arm):
    require(arm in ("A","B","C"),"invalid arm")
    rows=decode(raw)
    counts=Counter(kind for kind,_,_ in rows)
    expected={"START":1,"DISTINCT":1,"STAGE":5,"ACTOR":13,
              "READER_DONE":5,"CASE":2,"RAW":1,"DONE":1}
    if arm=="C":
        expected["SLOT"]=4
    require(dict(counts)==expected,"fixture marker counts differ")
    cursor=0
    def take(kind):
        nonlocal cursor
        require(cursor<len(rows),f"missing {kind}")
        actual,data,line=rows[cursor]
        require(actual==kind,f"line {line}: expected {kind}, got {actual}")
        cursor+=1
        return data
    def eq(data, expected, where):
        require(all(data[k]==v for k,v in expected.items()),
                where+" field value mismatch")
    start=take("START")
    eq(start,{"pi":int(arm!="A"),"slot_pi":int(arm=="C"),"cpus":6},"START")
    distinct=take("DISTINCT")
    eq(distinct,{"legacy_unchanged":1,"uncontended":1},"DISTINCT")
    require(distinct["legacy"]>0 and distinct["new"]>0
            and distinct["legacy"]!=distinct["new"],"DISTINCT identities")
    object_ptrs={distinct["legacy"],distinct["new"]}
    slot_ptrs=set()
    gate_ptrs=set()
    previous_ns=0
    summaries=[]
    for n in (2,3):
        slots={}
        if arm=="C":
            for i in (0,1):
                s=take("SLOT")
                eq(s,{"n":n,"slot":i,"depth":1},f"n={n} SLOT{ i}")
                require(s["reader"]>0 and s["owner"]==s["reader"]
                        and s["guard"]>0 and s["guard"] not in slot_ptrs
                        and s["guard"] not in object_ptrs|gate_ptrs,
                        "SLOT identity/owner/depth")
                slot_ptrs.add(s["guard"]); slots[i]=s
            require(slots[0]["reader"]!=slots[1]["reader"],"duplicate SLOT reader")
        ids={}
        backend=None; gate=None; writer=None
        selected=[]
        for first in range(n):
            stage=take("STAGE")
            left=n-first
            where=f"n={n} first={first}"
            eq(stage,{"n":n,"first":first,"left":left,"entered":0},where+" STAGE")
            require(stage["ns"]>previous_ns,f"{where} non-increasing stage ns")
            previous_ns=stage["ns"]
            if first==0:
                backend,gate,writer=stage["backend"],stage["gate"],stage["writer"]
                require(backend>0 and backend not in object_ptrs|slot_ptrs|gate_ptrs
                        and writer>0,where+" backend/writer identity")
                if arm!="A":
                    require(gate>0 and gate not in object_ptrs|slot_ptrs|gate_ptrs,
                            where+" rwbase gate distinct case identity")
                    gate_ptrs.add(gate)
                object_ptrs.add(backend)
            eq(stage,{"backend":backend,"gate":gate,"writer":writer},where+" identity drift")
            if arm=="A":
                eq(stage,{"gate":0,"blocked":0,"gate_owner":0,"backend_count":-1,
                          "raw_cnts":left*512+0x100,"raw_wait_lock":1},
                   where+" native waiting/count witness")
            else:
                require(gate>0 and gate not in slot_ptrs,where+" rwbase gate identity")
                # Gate can physically coincide with backend first field.
                expect_edge=slots[first]["guard"] if arm=="C" and first<2 else 0
                eq(stage,{"blocked":expect_edge,"gate_owner":writer,"backend_count":left,
                          "raw_cnts":0,"raw_wait_lock":0},where+" rwbase/guard witness")
            for i in range(n):
                a=take("ACTOR")
                receiver=arm=="C" and first<2 and i==first
                eq(a,{"n":n,"first":first,"index":i,"base":120,
                      "eff":19 if receiver else 120,"released":int(i<first),
                      "class":3 if receiver else 1},where+f" ACTOR{i}")
                # Kernel-only smoke; the external runner must attest
                # sched_ext is disabled. SCX-compiled alone is not attached.
                require(a["tid"]>0 and a["tid"]!=writer,where+" actor identity")
                if first==0:
                    require(a["tid"] not in ids.values(),where+" duplicate actor TID")
                    ids[i]=a["tid"]
                require(a["tid"]==ids[i],where+" actor identity drift")
                if arm=="C" and i<2:
                    require(ids[i]==slots[i]["reader"],where+" SLOT/actor identity")
                if receiver:
                    selected.append(i)
        for i in range(n):
            d=take("READER_DONE")
            eq(d,{"n":n,"index":i,"tid":ids[i],"before":120,"after":120,"final":120},
               f"n={n} reader DONE{i}")
        case=take("CASE")
        eq(case,{"n":n,"exclusive":1,"drained":1,"restored":n,"reacquire":1},
           f"n={n} CASE")
        require(selected==([0,1] if arm=="C" else []),"unexpected donation sequence")
        summaries.append({"n":n,"readers":list(ids.values()),"writer":writer,
                          "sequential_receiver_indices":selected,
                          "anonymous_final_reader":arm=="C" and n==3,
                          "restored":n,"exclusive":True,"drained":True,"reacquired":True})
    raw_control=take("RAW")
    eq(raw_control,{"hard_kind":"raw_spinlock","soft_kind":"native_rwlock",
                    "hard":1,"irq_off":1,"hard_held":1,"hard_irq_held":1,
                    "hard_try":0,"hard_released":1,"soft":1,"soft_try":0,
                    "hard_value":67,"soft_value":68},"RAW")
    require(raw_control["hard_lock"]>0 and raw_control["soft_lock"]>0
            and raw_control["hard_lock"]!=raw_control["soft_lock"]
            and raw_control["hard_lock"] not in object_ptrs|slot_ptrs|gate_ptrs
            and raw_control["soft_lock"] not in object_ptrs|slot_ptrs|gate_ptrs,
            "RAW distinct nonzero control-lock identity")
    eq(take("DONE"),{"cases":2,"raw":1,"legacy":1},"DONE")
    require(cursor==len(rows),"trailing fixture markers")
    return {"scope":"v4-hardctx kernel fixture functional witness only; no performance/latency claim",
            "fixture_witness_pass":True,
            "runner_qualification":"not evaluated by this parser",
            "arm":arm,"serial_sha256":sha(raw),"marker_counts":dict(counts),
            "cases":summaries,
            "hard_irq_control":{"lock_kind":"raw_spinlock_t","hardirq":True,
                                "irq_disabled_before_and_held":True,
                                "held":True,"failed_exclusive_try":True,
                                "released":True,"value":67},
            "soft_irq_control":{"lock_kind":"rwlock_t","native":True,
                                "softirq":True,"failed_read_try_under_write":True,"value":68},
            "native_rwlock_hardirq_verified":False,"typed_lock_irq_or_bh_verified":False,
            "legacy_uncontended_only":True,
            "external_runner_must_validate":"actual config/image/CPU0 trigger/6CPU, sched_ext disabled, entire raw console, exit/timeout; separate old contended/lockdep/adapter regression"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arm",choices=("A","B","C"))
    p.add_argument("--serial",type=Path)
    p.add_argument("--verify-inputs",action="store_true",
                   help="only verify frozen fixture/source README/patch identities")
    args=p.parse_args()
    identity=verify_identity()
    if args.verify_inputs:
        require(args.arm is None and args.serial is None,
                "verify-inputs alone")
        print(json.dumps({"kind":"static source identity only","checked":identity},indent=2))
        return
    require(args.arm is not None and args.serial is not None,"arm and serial required")
    report=audit(args.serial.read_bytes(),args.arm)
    report["checked_source_sha256"]=identity
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    main()
