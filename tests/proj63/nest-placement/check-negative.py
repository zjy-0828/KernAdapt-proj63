from pathlib import Path
import re
import sys
from audit import inspect

text=Path(sys.argv[1]).read_text()
inspect(text)
first=re.search(r'^[^\n]*NEST tid=[^\n]*$',text,re.M)[0]
other=re.findall(r'NEST tid=\d+ addr=([0-9a-f]+)',text)[1]
end=text.index("tracing_mark_write: NACQ i=1",text.index(first))
block=text[text.index(first)+len(first):end]
run=re.search(r'^[^\n]*sched_switch:.*next_comm=P63nest[^\n]*',block,re.M)[0]
trials={
    "other-lock":text.replace(first,re.sub(r'addr=\w+',f'addr={other}',first),1),
    "other-task":text.replace(first,re.sub(r'tid=\d+','tid=1',first),1),
    "false-direct":text.replace(first,first.replace("reason=0","reason=1"),1),
    "first-run-other-cpu":text[:text.index(first)]+text[text.index(first):].replace(run,re.sub(r'\[\d+\]','[003]',run),1),
    "duplicate-decision":text.replace(first,first+'\n'+first,1),
}
for name,candidate in trials.items():
    try:
        inspect(candidate)
    except ValueError as error:
        print(name, error)
    else:
        raise SystemExit(name+" was accepted")
