"""Verify on-CPU fixture snapshots, mixed chains and actual candidate attachment."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
base=Path(__file__).resolve().parents[1]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
typed=module('typed',base/'route-stage4/audit.py')
mixed=module('mixed',base/'mixed-vm/measurement.py')
def audit(text,policy):
    expanded=typed.unpack_loader(text)
    for mark in (f'STAGE4_ATTACH id={policy} mode=both suite=functional state=enabled',
                 f'STAGE4_AFTER id={policy} state=enabled',f'STAGE4_EXIT id={policy} ok=1 rc=0 state=disabled'):
        typed.ck(mark in expanded,mark)
    if policy=='E': typed.ck('MUTEX_ORDINARY_TARGET symbol=proj63_mutex_lock_slowpath slow_only=1' in expanded,'E target')
    # The complete typed validator checks six FIFO transfers, weak-reader and IRQ controls.
    typed.inspect(text,'on','both')
    num={}
    for tag in ('P63ROUTE','P63RW_FIFO'):
        trials=typed.rows(text,tag)
        typed.ck([r['trial'] for r in trials]==list(range(8)),tag+' count')
        for r in trials:
            typed.ck((r['pi'],r['base'],r['before'],r['waiting'],r['after'])==(1,120,120,19,120),tag+' priority')
            typed.ck((r['class_before'],r['class_wait'],r['class_after'])==(2,3,2) and
                    r['ns_req']<r['ns_release']<=r['ns_low']<=r['ns_unlock']<=r['ns_acquire'],tag+' ordering')
        num[tag]=len(trials)
    records,errors=mixed.decode(text)
    for case in mixed.CASES:
        errs=mixed.check_case(case,'11',[r for r in records if r.get('case')==case])
        errors.extend(errs)
    typed.ck(not errors,'mixed '+str(errors))
    return dict(**num,typed_fifo=6,mixed_cases=len(mixed.CASES))
if __name__=='__main__':
    d=Path(sys.argv[1])
    m=json.loads((d/'boot.json').read_text())
    raw=(d/'serial.txt').read_bytes()
    typed.ck(m['rc']==0 and hashlib.sha256(raw).hexdigest()==m['serial'],'serial identity')
    print(json.dumps(audit((d/'serial.txt').read_text(),m.get('policy','E')),indent=2))
