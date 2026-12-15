"""Derived 2/4 CPU opt-in event parser; no standalone receipt mode."""
import re

def require(ok, label):
    if not ok:
        raise ValueError(label)


def one(pattern, text):
    m = re.findall(pattern, text, flags=re.M)
    require(len(m)==1, "expected exactly one: "+pattern)
    return m[0]


def audit(mode, serial, uid):
    sem = mode == 'rwsem'
    marker = "P63RW" if sem else "P63TL"
    cases = ["writer_reader", "writer_writer"]
    cases += ["cancel", "readers", "downgrade", "nonowner"] if sem else ["readers_writer"]
    require(not re.search(r"WARNING:|BUG:|Kernel panic|Oops:|Call Trace:|Invalid wait context|"
                          r"possible circular locking|lockdep is turned off|turning off the locking|"
                          r"rcu.+stall|soft lockup|scheduling while atomic|DEBUG_LOCKS_WARN_ON",
                          serial, re.I), "guest error")
    cmd = one(r"Kernel command line: (.*)$", serial).split()
    require("proj63.audit="+uid in cmd and "proj63."+mode+"=1" in cmd, "wrong guest")
    lines = [re.sub(r"^\[\s*\d+\.\d+\] ", "", line) for line in serial.splitlines()]
    require(lines.count("P63_OPT_PID=1 RC=0")==1 and lines[-1]=="reboot: Power down", "exit")
    fixture = [line for line in lines if line.startswith(("P63RW", "P63TL"))]
    first = marker+"_BEGIN pi=1"+("" if sem else " control=0")
    require(fixture and fixture[0]==first and fixture.count(first)==1, "bad begin")
    events = {}
    tids = {}
    index = 0
    specials = []
    for i, line in enumerate(fixture[1:]):
        if line.startswith(marker+"_END "):
            require(index<len(cases) and line==marker+"_END case="+cases[index]+" violations=0", line)
            index += 1
            continue
        if not sem and line.startswith(("P63TL_PULSE ", "P63TL_NATIVE ")):
            specials.append(line)
            continue
        words = line.split()
        require(words[0]==marker and index<len(cases), "foreign event")
        row = dict(w.split("=", 1) for w in words[1:])
        require(len(row)==len(words)-1 and row['case']==cases[index], line)
        role = row["role"]
        phase = row["event" if sem else "phase"]
        case = row["case"]
        key = case,role,phase
        require(key not in events, "duplicate "+str(key))
        base = dict(L=79,H=19,R1=79,R2=59,M=39,W=39 if case=="downgrade" else 19)[role]
        require(row["base"]==str(base), "base "+line)
        pair = case,role
        tid = int(row["tid"])
        require(tid>0 and tids.setdefault(pair,tid)==tid, "tid "+line)
        require(row["cpu"]==("1" if sem else dict(L="1",H="2",R1="1",R2="2",W="3")[role]),"cpu "+line)
        readers,writers = int(row['readers']),int(row['writers'])
        require((readers,writers) in [(0,0),(1,0),(2,0),(0,1)], "occupancy "+line)
        events[key] = i,row
    require(index==len(cases), "missing cases")
    for case in cases:
        ids = [tid for (name,role),tid in tids.items() if name==case]
        require(len(set(ids))==len(ids), "actor identity")
    def event(c,r,p,**want):
        i,row = events[(c,r,p)]
        require(all(row[k]==str(v) for k,v in want.items()), "witness mismatch: "+str(row))
        return i
    def ordered(*seq):
        require(all(a<b for a,b in zip(seq,seq[1:])), "event order")
    for c in cases[:2]:
        if sem:
            ordered(event(c,'L','entered',eff=79),event(c,'L','try_mask',value=0),
                    event(c,'H','blocked',value=2),event(c,'L','with_high',eff=19,value=1),
                    event(c,'L','leaving',eff=19),event(c,'L','released',eff=79))
            ordered(event(c,'H','blocked'),event(c,'H','entered'),event(c,'H','released'))
        else:
            ordered(event(c,'L','acquired',eff=79),event(c,'H','waiting',state=2,evidence=1),
                    event(c,'L','with_waiter',eff=19,evidence=1),event(c,'L','released',eff=79),
                    event(c,'H','acquired'),event(c,'H','released'))
    if sem:
        c='cancel'
        ordered(event(c,'L','entered',eff=79),event(c,'M','blocked',value=258),
                event(c,'L','with_mid',eff=39),event(c,'H','blocked',value=1),
                event(c,'L','with_high',eff=19),event(c,'H','interrupted',value=-4),
                event(c,'L','after_high_cancel',eff=39),event(c,'M','interrupted',value=-4),
                event(c,'L','after_mid_cancel',eff=79),event(c,'L','released',eff=79))
        require(not any(a==c and r in ('M','H') and p in ('entered','released') for a,r,p in events),
                "cancelled waiter acquired")
        c='downgrade'
        ordered(event(c,'L','with_high',eff=19),event(c,'L','downgraded',eff=79),
                event(c,'W','blocked'),event(c,'L','shared',readers=2),event(c,'H','shared',readers=2),
                event(c,'W','entered',writers=1),event(c,'W','released'))
        c='nonowner'
        ordered(event(c,'R1','entered'),event(c,'W','blocked'),event(c,'R2','attempt'),
                event(c,'W','entered'),event(c,'W','released'))
        event(c,'R2','nonowner_put')
    else:
        expected = [f"P63TL_PULSE case={name} active=1 owner_on_cpu=0 done=1 cpu=1 base=9"
                    for name in cases[:2]]
        for suffix,held,irq,bh in [('',1,0,0),('_irqsave',1,1,0),('_bh',513,0,1)]:
            for op in ('read','write'):
                expected.append(f"P63TL_NATIVE op={op}{suffix} held={held} irq={irq} bh={bh} after=0 restored=1")
        require(specials==expected, "native contract / pulse")
    c='readers' if sem else 'readers_writer'
    phase='with_writer' if sem else 'shared'
    ordered(event(c,'W','blocked' if sem else 'waiting',readers=2),
            event(c,'R1',phase,eff=79,readers=2),event(c,'R2',phase,eff=59,readers=2),
            event(c,'R2','released',eff=59),event(c,'R1','last_reader' if sem else 'last',eff=79,readers=1),
            event(c,'W','entered' if sem else 'acquired',writers=1),event(c,'W','released'))
    event(c,'R1','released',eff=79)
    # Per-actor order only: a successor may enter before the old holder's
    # released message. Cross-actor dependencies above use deliberate barriers.
    waiter = "attempt blocked entered leaving released"
    if sem:
        writer = dict(L="attempt entered try_mask with_high leaving released",H=waiter)
        expected = dict(writer_reader=writer,writer_writer=writer,
            cancel=dict(L="attempt entered with_mid with_high after_high_cancel after_mid_cancel leaving released",
                        M="attempt blocked interrupted",H="attempt blocked interrupted"),
            readers=dict(R1="attempt entered with_writer last_reader leaving released",
                         R2="attempt entered with_writer leaving released",W=waiter),
            downgrade=dict(L="attempt entered with_high downgraded shared leaving released",
                           H="attempt blocked entered shared leaving released",W=waiter),
            nonowner=dict(R1="attempt entered",R2="attempt nonowner_put",W=waiter))
    else:
        writer = dict(L="acquired with_waiter released",H="waiting acquired released")
        expected = dict(writer_reader=writer,writer_writer=writer,
                        readers_writer=dict(R1="acquired shared last released",R2="acquired shared released",
                                            W="waiting acquired released"))
    require(set(tids)=={(case,r) for case,roles in expected.items() for r in roles},"actors")
    for (case,r) in tids:
        phases = [p for (c,role,p) in events if c==case and role==r]
        require(phases==expected[case][r].split(), "missing, unexpected or out-of-order actor events")
    return dict(mode=mode,uuid=uid,cases=cases,events=len(events),writer_PI=[79,19,79],
                cancel=[79,39,19,39,79] if sem else None, ordinary_readers_unchanged=[79,59],
                native_contracts=0 if sem else 6, performance=False)
