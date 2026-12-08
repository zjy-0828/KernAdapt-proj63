"""Reject counterexamples against the real enabled placement run."""
import re
from pathlib import Path
import sys
from audit import check

raw=Path(sys.argv[1]).read_text()
check(raw,True)
rules={
    'wrong decision CPU':(r'anchor=1 selected=2 reason=5','anchor=1 selected=1 reason=5'),
    'invented default direct':(r'anchor=1 selected=2 reason=5','anchor=1 selected=2 reason=0'),
    'wrong pre-block CPU':(r'\[002\]([^\n]*prev_comm=P63nest prev_pid=\d+ prev_prio=120 prev_state=S)',r'[001]\1'),
    'wrong first run':(r'(reason=5\n[^\n]*?)\[002\]([^\n]*next_comm=P63nest)',r'\1[003]\2'),
}
for name,(pat,repl) in rules.items():
    changed,n=re.subn(pat,repl,raw,count=1)
    if n!=1:raise ValueError('mutation absent '+name)
    try: check(changed,True)
    except ValueError as err: print(name, 'rejected', err)
    else:raise ValueError('mutation accepted '+name)
