# SPDX-License-Identifier: MIT
"""Offline synthetic/parser checks only; not real guest evidence."""
from pathlib import Path
from unittest.mock import patch
import importlib.util
import re
import subprocess
import sys

p=Path(__file__).with_name('latency-check.py')
spec=importlib.util.spec_from_file_location('latency_check',p)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

for count in (0,1,2,3,17,1000):
    x=1
    for _ in range(count):x=(1664525*x+1013904223)&0xffffffff
    assert m.burn(count)==x

s=subprocess.check_output([sys.executable,'-B',str(p.with_name('latency.py'))],text=True)
assert len(re.findall(r'(?<!%)%[a-z]+', re.search(r'pr_info\("P63WAIT (.*?)\\n"',s).group(1)))==26
assert 'P63LAT PASS' in s and 'ka_thread_read' in s and 'ka_spin_' not in s

lines=['Switched to clocksource kvm-clock',f'P63BEGIN n={m.N} u=10000 warm={m.WARM} mask={m.MASK:x} short={m.LOADS[0]} long={m.LOADS[1]} med={m.MED} pi=11111']
for i,(cpu,fifo) in enumerate(zip((1,2,4,1,2,3),(10,10,20,40,40,80))):
    lines.append(f'P63ACT role={i} pid={100+i} cpu={cpu} fifo={fifo}')
for j,(i,l) in enumerate(m.SCENES):
    lines.append(f'P63DONE id={i} loops={l} rows={(j+1)*(m.N+m.WARM)}')
for phase in range(2):
    for cpu in range(6):
        lines.append(f'P63CLOCK phase={phase} cpu={cpu} cs=5 seq=1 set=1 hres=1 min=10 max=10 bad=0 change=0')
        for k in range(16):lines.append(f'P63D {phase} {cpu} {k*32} '+','.join(['10']*32))
for i,l in m.SCENES:
    for j in range(m.N+m.WARM):
        dual=i in (12,20);med0=i in m.MED_WORK;med1=i in (12,20);extra=i in (2,3,18)
        owner=(900,1000,2500,2800,19,89,m.burn(l))
        row=(4,i,l,j,1000,3000,2000,3100,*owner,*(owner if dual else (0,)*7),*( (1050,4000) if med0 else (0,0)),*((1050,4000) if med1 else (0,0)))
        lines.append('P63WAIT '+' '.join(map(str,row)))
        lines.append(f'P63WORK {i} {l} {j} {m.burn(m.MED_WORK[i]) if med0 else 0} {m.burn(m.MED_WORK[i]) if med1 else 0}')
        hobj=50; o0=51 if i==3 else hobj; o1=hobj if dual else 0
        x=(950,2800,3500,4,19,79,m.burn(l),hobj,o0,o1,o0,102) if extra else (0,0,0,0,0,0,0,hobj,o0,o1,0,0)
        lines.append('P63X '+' '.join(map(str,(i,l,j,*x))))
for k,rd,rep in m.RATES:lines.append(f'P63RATE 4 {k} {rd} {rep} 100000 5000 1005000')
lines+=['P63LAT PASS','GUEST_DONE']
raw='\n'.join(lines)+'\n'
def inspect(x):
    with patch.object(Path,'read_bytes',return_value=x.encode()):return m.inspect('G','synthetic-not-a-guest.log')
assert inspect(raw)['status']=='PASS'
assert inspect(raw.replace('P63LAT PASS','P63LAT FAIL'))['status']=='HOLD'
assert inspect(raw.replace('GUEST_DONE','GUEST_DONE\nGUEST_DONE'))['status']=='HOLD'
assert inspect(raw.replace('pi=11111','pi=00000'))['status']=='HOLD'
assert inspect(raw.replace('P63WAIT 4 1 4800000 0 1000 3000 2000','P63WAIT 4 1 4800000 0 1000 3000 1999',1))['status']=='HOLD'
assert inspect(raw.replace('RT throttling activated','RT throttling activated')+'RT throttling activated\n')['status']=='HOLD'
assert inspect(raw.replace('hres=1','hres=0',1))['status']=='HOLD'
assert inspect(raw.replace('P63LAT PASS','WARNING: synthetic\nP63LAT PASS'))['status']=='HOLD'
print('PASS: offline synthetic/parser checks and generator format. No real guest evidence.')
