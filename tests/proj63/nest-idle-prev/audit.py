"""Link each request to the last blocked CPU and first post-decision run."""
import csv
from decimal import Decimal
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
spec=importlib.util.spec_from_file_location('original',Path(__file__).resolve().parents[1]/'nest-placement/audit.py')
base=importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

def check(text,enabled):
    rows=base.inspect(text,idle_prev=enabled)
    result=[]
    for req,tid,addr,scope,reason,anchor,selected,first in rows:
        segment=text.split(f'NREQ i={req} tid={tid} addr={addr}',1)[1].split(f'NACQ i={req} cpu=',1)[0]
        prior,later=segment.split('NEST tid=')
        blocked=[line for line in prior.splitlines() if f'prev_comm=P63nest prev_pid={tid} prev_prio=120 prev_state=S' in line][-1]
        prev=int(re.search(r'\[(\d+)\]',blocked)[1])
        actual=next(line for line in later.splitlines() if f'next_comm=P63nest next_pid={tid} next_prio=120' in line)
        def stamp(line):
            return Decimal(re.search(r' (\d+\.\d+):',line)[1])
        delay=int((stamp(actual)-stamp(prior.splitlines()[-1]))*1000000)
        base.require(prev==2 and first==selected and delay>=0, 'prev/selected/run time')
        result.append((req,tid,addr,scope,reason,anchor,prev,selected,first,int(prev!=first),delay))
    if enabled: base.require(any(r[4]==5 for r in result),'idle previous CPU positive control')
    return result

if __name__=='__main__':
    root=Path(sys.argv[1])
    writer=csv.writer(sys.stdout)
    writer.writerow('boot request tid address scope reason anchor blocked selected first migrated decision_to_first_us'.split())
    for boot in sorted(root.glob('[1-4]-*')):
        if not boot.is_dir():continue
        raw=(boot/'serial.txt').read_bytes()
        meta=json.loads((boot/'boot.json').read_text())
        base.require(meta['exit']==0 and hashlib.sha256(raw).hexdigest()==meta['serial_sha'],'serial digest')
        for row in check(raw.decode(),boot.name.endswith('-on')):
            writer.writerow((boot.name,*row))
