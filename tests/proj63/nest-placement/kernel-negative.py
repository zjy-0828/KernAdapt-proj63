import hashlib
from pathlib import Path
import re
import runpy
import sys

check=runpy.run_path(str(Path(__file__).with_name('kernel-audit.py')))['inspect_kernel']
text=Path(sys.argv[1]).read_text()
rows=check(text,True)
_,addr,low,high,*_=rows[0]
wakeup=re.search(rf'^[^\n]*sched_switch:[^\n]*next_pid={low} next_prio=19[^\n]*$',text,re.M)[0]
donation=re.search(rf'^MUTEX_PI [^\n]*kind=2 [^\n]*owner={low} waiter={high} donor={high} [^\n]*$',text,re.M)[0]
mutations={
    'wrong-class':text.replace('class_wait=3','class_wait=2',1),
    'wrong-lock': text.replace(donation,donation.replace('lock='+addr[2:], 'lock=1'),1),
    'wrong-kernel-cpu':text.replace(wakeup,re.sub(r'\[\d+\]','[003]',wakeup),1),
    'spurious-selector':text.replace(wakeup,wakeup+'\n'+wakeup.split('sched_switch:')[0]+f'bpf_trace_printk: NSELECT tid={low} prio=19 policy=0 allowed=1',1),
}
for name,case in mutations.items():
    payload=re.search(r'\nTRACE_BEGIN\n(.*?)TRACE_END\n',case,re.S)[1]
    case=re.sub(r'^[a-f0-9]{64} TRACE_SHA256$',hashlib.sha256(payload.encode()).hexdigest()+' TRACE_SHA256',case,flags=re.M)
    try: check(case,True)
    except ValueError as exc: print(name,exc)
    else: raise SystemExit(name+' accepted')
