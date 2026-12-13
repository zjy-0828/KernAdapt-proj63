#!/usr/bin/env python3
"""Read-only fixture-witness audit for two frozen V5 ordinary task-context entries.

No fixture executes here. Caller must independently qualify outer guest/arm,
controller, exit, configuration, raw console, and lifecycle. No performance,
IRQ, native mutex, or typed-reader-bank claims.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
BUILD=HERE.parent/'dot-typed-reader-build-hardctx-20261210T182932Z-v5'
PINNED={
    HERE/'proj63_typed_action.c':
        'f786601b0cacf8602cf804b0a5d53ffccb648ece9c4768bffdb24ba792a14af3',
    HERE/'proj63_rwsem_fifo.c':
        '686a8aa3750437bd74b46e251365e967ac1ef6392747b7eb881abd18f7deef36',
    HERE/'PLAN.md':'6a67dd79e0a3c2531132d6fd16bfeb7674f0afe65620d9f7ac2146ade28cbb05',
    HERE/'p63-trigger':'538a15294fb60b328c14f81114a5f7b7bbb81a68e28eea9e5fe46d8fce12dc54',
}
FIXTURES={
    'typed-action':('P63T_ACTION','P63T_WAITER','P63T_ACTION_DONE'),
    'rwsem-fifo':('P63RW_FIFO','P63RW_FIFO_DONE'),
}
SCHEMA={
    'P63T_ACTION': 'trial pi lock backend owner waiters held work_end released cpu_ns class end_class prio end_prio max_issued max_sleep max_sleep_oncpu oncpu_samples hash rival rival_start rival_end rival_batches',
    'P63T_WAITER': 'trial slot tid req first_sleep acq rel cpu class prio',
    'P63T_ACTION_DONE': 'trials',
    'P63RW_FIFO': 'trial pi sem mode low high base before class_before waiting class_wait after class_after ns_req ns_release ns_low ns_unlock ns_acquire ns_medium_end low_chk med_chk',
    'P63RW_FIFO_DONE': 'trials',
}
POINTERS={'lock','backend','sem'}
STAMP=re.compile(r'^\[\s*\d+\.\d{1,9}\]\s+(.*)$')
DEC=re.compile(r'(?:0|[1-9][0-9]*)')
HEX=re.compile(r'[0-9a-f]{16}')
FAULT=re.compile(
    r'(?:\bBUG:|\bkernel BUG at\b|\bWARNING:|\bOops:|\bKernel panic\b|\bcut here\b|'
    r'\b(?:KASAN|KCSAN|UBSAN|KFENCE):|\bDEBUG_LOCKS_WARN_ON\b|'
    r'\bUnable to handle kernel\b|\bgeneral protection fault\b|\binvalid opcode\b|'
    r'\bscheduling while atomic\b|\bsleeping function called from invalid context\b|'
    r'\bpossible (?:circular locking dependency|recursive locking|unsafe locking scenario|deadlock)\b|'
    r'\binconsistent lock state\b|\bbad unlock balance\b|\bheld lock freed\b|'
    r'\bturning off lock debugging\b|\btrying to register non-static key\b|'
    r'\blockdep.*(?:error|failed|disabled|warning|not enabled)\b|\binvalid wait context\b|'
    r'\bsuspicious RCU usage\b|\bRCU\b.*\bstall\b|\bblocked for more than\b|'
    r'\b(?:soft|hard) lockup\b|\bhung task\b|\bP63RUN_FAIL\b|\bPC_FAIL\b|'
    r'\b(?:timed out|timeout expired)\b|\b(?:printk|console).{0,100}(?:messages? dropped|dropped messages|messages? lost)\b)',
    re.IGNORECASE)
class Invalid(ValueError): pass

def need(ok,why):
    if not ok: raise Invalid(why)

def sha(data):return hashlib.sha256(data).hexdigest()

def verify_inputs():
    checked={}
    for p,want in PINNED.items():
        need(p.is_file() and not p.is_symlink(),'missing pinned source '+str(p))
        actual=sha(p.read_bytes())
        need(actual==want,'pinned source differs '+str(p))
        checked[str(p)]=actual
    return {'status':'static_sources_only','inputs':checked}

def fields(kind,body,line):
    d={}; tokens=body.split(' '); keys=SCHEMA[kind].split()
    need(len(tokens)==len(keys),f'line {line}: field count {kind}')
    for k,t in zip(keys,tokens):
        need(t.count('=')==1 and t.startswith(k+'='),f'line {line}: field {k} {kind}')
        v=t[len(k)+1:]
        if k in POINTERS:
            need(HEX.fullmatch(v) is not None and int(v,16)>0,f'line {line}: pointer {k}')
            d[k]=v
        else:
            need(DEC.fullmatch(v) is not None,f'line {line}: decimal {k}')
            d[k]=int(v)
            need(d[k] <= 2**64-1,f'line {line}: oversized value {k}')
    return d

def decode(raw,fixture):
    need(fixture in FIXTURES,'fixture allowlist')
    outer=[]; rows=[]
    for i,l in enumerate(raw.decode('utf-8',errors='strict').splitlines(),1):
        need(not FAULT.search(l),f'line {i}: kernel/runner failure')
        if 'P63' not in l:continue
        m=STAMP.fullmatch(l)
        need(m is not None,f'line {i}: unqualified P63 marker')
        body=m[1]
        need(body.count('P63')==1,f'line {i}: multiple or embedded markers')
        if body.startswith('P63RUN_'):
            if body.startswith('P63RUN_TRIGGER_BEGIN '):outer.append(('begin',i))
            elif body.startswith('P63RUN_TRIGGER_END '):outer.append(('end',i))
            continue
        k,sep,payload=body.partition(' ')
        need(sep and k in FIXTURES[fixture],f'line {i}: wrong or unknown fixture marker {k}')
        rows.append((i,k,fields(k,payload,i)))
    need(len(outer)==2 and outer[0][0]=='begin' and outer[1][0]=='end'
         and outer[0][1]<outer[1][1],'missing or duplicate marker boundaries')
    need(rows and all(outer[0][1]<r[0]<outer[1][1] for r in rows),'fixture outside trigger')
    return rows

def audit_typed(rows,arm):
    need(len(rows)==29,'typed record count must be 4+24+1')
    cursor=0; lock=None; backend=None
    tids=set()
    for trial in range(4):
        line,k,a=rows[cursor];cursor+=1
        need(k=='P63T_ACTION' and a['trial']==trial,f'trial {trial}: missing owner row')
        need(a['pi']==(0 if arm=='A' else 1) and a['waiters']==6,'typed mode/count')
        if lock is None:lock=a['lock'];backend=a['backend']
        need((a['lock'],a['backend'])==(lock,backend),'typed lock identity changed')
        # Legacy native raw backend and first rwbase owner guard both begin at
        # the wrapper's storage, but their pointer relationship is not evidence
        # of priority inheritance. Only stable identity is required.
        need(a['owner']>0 and a['owner'] not in tids,'typed owner identity')
        tids.add(a['owner'])
        need(a['class']==a['end_class']==1 and a['prio']==a['end_prio']==120,
             'ordinary typed owner class/prio')
        need(0<a['held']<a['work_end']<=a['released'] and a['hash']<=2**32-1,
             'typed owner order/work hash')
        need(1<=a['max_issued']<=6 and 0<=a['max_sleep_oncpu']<=a['max_sleep']<=a['max_issued']
             and a['oncpu_samples']>=0,'typed sampled bounds')
        if trial%2:
            need(a['rival']>0 and a['rival'] not in tids and
                 0<a['rival_start']<=a['rival_end'],'typed rival identity/order')
            tids.add(a['rival'])
        else:
            need(all(a[k]==0 for k in ('rival','rival_start','rival_end','rival_batches')),
                 'unexpected typed rival in no-rival trial')
        early=0;sleep_count=0;pre_workend_sleep=0
        for slot in range(6):
            line,k,w=rows[cursor];cursor+=1
            need(k=='P63T_WAITER' and w['trial']==trial and w['slot']==slot,'typed waiter ordering')
            need(w['tid']>0 and w['tid'] not in tids,'typed waiter identity')
            tids.add(w['tid'])
            need(w['cpu']==2+slot%2 and w['class']==1 and w['prio']==120,'typed ordinary waiter role')
            need(a['held']<=w['req']<=w['acq']<=w['rel'] and w['acq']>=a['work_end'],
                 'typed request/acquire/release ordering')
            # released is sampled after unlock; do not order the next holder
            # against that timestamp. No fabricated overlap-count witness.
            if w['req']<a['work_end']:early+=1
            if w['first_sleep']:
                need(w['req']<=w['first_sleep']<=w['acq'],'typed sleep witness ordering')
                sleep_count+=1
                # Work_end is sampled before publication; a concurrent sample
                # may straddle it. Require at least one conservative earlier
                # witness, not mislabel every straddling sample.
                if w['first_sleep']<=a['work_end']:pre_workend_sleep+=1
        need(early>0,'no actual contending request before work_end')
        if arm=='A':
            need(a['max_sleep']==0 and a['max_sleep_oncpu']==0 and sleep_count==0,
                 'native raw trial unexpectedly sampled sleeping waiter')
        else:
            need(a['max_sleep']>0 and sleep_count>=a['max_sleep'] and pre_workend_sleep>0,
                 'no independent sampled ordinary waiter sleep')
    _,k,d=rows[cursor]
    need(k=='P63T_ACTION_DONE' and d['trials']==4,'typed DONE')
    return {'trials':4,'waiter_rows':24,'ordinary_contended_writer':True,
            'fifo_priority_donation_verified':False,
            'scope':'legacy typed writer contention/release completion with ordinary SCHED_NORMAL waiters'}

def audit_rwsem(rows,arm):
    need(len(rows)==9,'rwsem record count must be 8+1')
    sem=None;tids=set()
    for trial in range(8):
        _,k,r=rows[trial]
        need(k=='P63RW_FIFO' and r['trial']==trial and r['mode']==trial%2 and r['pi']==1,
             'rwsem trial/role/mode')
        if sem is None:sem=r['sem']
        need(r['sem']==sem,'rwsem identity changed')
        need(r['low']>0 and r['high']>0 and r['low']!=r['high'] and
             r['low'] not in tids and r['high'] not in tids,'rwsem actor identity')
        tids.update((r['low'],r['high']))
        need(r['base']==r['before']==r['after']==120 and r['waiting']==19
             and r['class_before']==r['class_after']==1 and r['class_wait']==3,
             'rwsem writer priority donation/restoration')
        need(0<r['ns_req']<=r['ns_release']<=r['ns_low']<=r['ns_unlock']<=r['ns_acquire']
             and r['ns_medium_end']>=r['ns_release'],'rwsem ordering')
        need(r['low_chk']==3777572519 and r['med_chk']==4054221959,'rwsem fixed workload checksum')
    _,k,d=rows[-1]
    need(k=='P63RW_FIFO_DONE' and d['trials']==8,'rwsem DONE')
    return {'trials':8,'alternating_read_write_waiters':True,
            'fifo_priority_donation_verified':True,
            'scope':'ordinary anonymous rwsem writing-owner priority donation and restoration'}

def audit(raw,fixture,arm):
    need(arm in ('A','B','C'),'arm allowlist')
    rows=decode(raw,fixture)
    result=audit_typed(rows,arm) if fixture=='typed-action' else audit_rwsem(rows,arm)
    return {'fixture_witness_pass':True,'fixture':fixture,'arm':arm,
            'serial_sha256':sha(raw),'runner_qualification':'not evaluated by this parser',
            'performance_claim':False,'reader_bank_verified':False,'irq_verified':False,
            'native_mutex_verified':False,**result}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--verify-inputs',action='store_true')
    p.add_argument('--fixture',choices=tuple(FIXTURES))
    p.add_argument('--arm',choices=('A','B','C'))
    p.add_argument('--serial',type=Path)
    a=p.parse_args()
    try:
        if a.verify_inputs:
            need(a.fixture is None and a.arm is None and a.serial is None,'static input mode exclusive')
            r=verify_inputs()
        else:
            need(a.fixture and a.arm and a.serial,'missing offline audit input')
            verify_inputs()
            r=audit(a.serial.read_bytes(),a.fixture,a.arm)
        print(json.dumps(r,sort_keys=True))
        return 0
    except (Invalid,OSError,UnicodeError,ValueError) as e:
        print('REJECT: '+str(e),file=sys.stderr);return 2

if __name__=='__main__':
    sys.exit(main())
