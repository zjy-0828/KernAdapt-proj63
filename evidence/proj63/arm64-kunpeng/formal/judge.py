"""Replay the two Linux 6.18 ARM64 functional fixtures without booting."""
import csv,sys,re
from pathlib import Path

root=Path(sys.argv[1])
rows=[]
for i in range(1,4):
    for mode in ('check','chaincheck'):
        stem=root/f'{i}-{mode}'
        def load(ext):
            f=stem.with_suffix(ext)
            return f.read_text(errors='replace') if f.is_file() else ''
        log=load('.serial')
        checks={'qemu':load('.exit').strip()=='0',
                'linux6.18':'Linux version 6.18' in log,
                'arm64':'Booting Linux on physical CPU' in log,
                'init':'P63_ARM64_USERSPACE' in log,
                'shutdown':'Power down' in log,
                'clean':not re.search(r'BUG:|Oops:|WARNING:|Kernel panic|possible circular locking|inconsistent lock state|P63\w+ FAIL|blocked for more than',log,re.I)}
        if mode=='check':
            for tag in ('native rwlock read_write=1 preempt=1 irqsave=1 bh=1 restored=1','mutex cancel rc=-4 prio=120,59,24,59,120','rwsem cancel rc=-4 prio=120,59,24,59,120','rwsem downgrade shared=1 exclusive_after=1','progress reads=256 writes=256','typed readers=79,74 donor=24 restored=79,74','PASS'):
                checks[tag]=log.count('P63CHECK '+tag)==1
        else:
            checks['handoff+withdraw']=sorted(re.findall(r'P63CHAIN case=(\d+) [^\n]*restored=1 clean=1 reusable=1',log))==['0','1']
            checks['chain']=log.count('P63CHAIN PASS')==1
            checks["handoff"]= "P63CHAIN case=0 highest_rc=-4 second_rc=0 x_after_a=44 x_order=1 second_order=2 restored=1 clean=1 reusable=1" in log
            checks["withdraw"]= "P63CHAIN case=1 highest_rc=-4 second_rc=-4 x_after_a=79 x_order=1 second_order=0 restored=1 clean=1 reusable=1" in log
        bad=[k for k,v in checks.items() if not v]
        rows.append((i,mode,'FAIL' if bad else 'PASS',' | '.join(bad)))
        print(*rows[-1])
with (root/'summary.csv').open('w',newline='') as f:
    writer=csv.writer(f)
    writer.writerow(('round','fixture','result','failed_checks'))
    writer.writerows(rows)
sys.exit(int(any(r[2]!='PASS' for r in rows)))
