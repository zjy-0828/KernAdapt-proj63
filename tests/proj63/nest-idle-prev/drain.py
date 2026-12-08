"""Match anonymous reader drain to the FIFO writer's actual off/on CPU history."""
import csv
from decimal import Decimal
import importlib.util
from pathlib import Path
import re
import sys
spec=importlib.util.spec_from_file_location('fa',Path(__file__).with_name('functional-audit.py'))
fa=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fa)

def measure(text,policy):
    fa.audit(text,policy)
    rows=fa.typed.rows
    expanded=fa.typed.unpack_loader(text)
    shared,=rows(text,'P63T_SHARED')
    waiter=shared['H']
    drain,=[e for e in rows(expanded,'THREAD_RWLOCK_PI') if e['kind']==12 and e['waiter']==waiter and e['lock']==shared['lock']]
    switches=[]
    for line in text.splitlines():
        if 'sched_switch:' not in line:continue
        match=re.search(r'\[(\d+)\].*? ([\d.]+): sched_switch: ',line)
        t=int(Decimal(match[2])*10**9)
        if t<shared['req'] or f'p63typed/drain' not in line:continue
        switches.append((t,int(match[1]),line))
    count=re.search(r'entries-in-buffer/entries-written: (\d+)/(\d+)',text)
    fa.typed.ck(count and count[1]==count[2],'trace not overwritten')
    off=next(s for s in switches if f'prev_comm=p63typed/drain prev_pid={waiter} prev_prio=19 prev_state=D' in s[2])
    on=next(s for s in switches if s[0]>off[0] and f'next_comm=p63typed/drain next_pid={waiter} next_prio=19' in s[2])
    end=next(s for s in switches if s[0]>on[0] and f'prev_comm=p63typed/drain prev_pid={waiter} prev_prio=19' in s[2])
    fa.typed.ck(shared['req']<=drain['ns']<=off[0]+1000 and off[0]<=shared['both']<=shared['one']<=on[0]+1000,'lock/schedule order')
    fa.typed.ck('prev_state=X' in end[2] and end[1]==on[1],'continuous postwait run')
    return [policy,waiter,shared['e0'],shared['e1'],off[1],on[1],(on[0]-off[0])//1000,(end[0]-on[0])//1000]
if __name__=='__main__':
    out=csv.writer(sys.stdout)
    out.writerow('policy writer reader0_effective reader1_effective blocked_cpu resumed_cpu blocked_to_run_us run_to_exit_us'.split())
    for policy in ('D','E'):
        out.writerow(measure((Path(sys.argv[1])/('drain-'+policy)/'serial.txt').read_text(),policy))
