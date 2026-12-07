#!/usr/bin/env python3
"""Exercise the typed evidence oracle by changing single properties in real traces."""
import re,sys
from pathlib import Path
from audit import inspect,rows,unpack_loader
raw=Path(sys.argv[1]).read_text();t=unpack_loader(raw);inspect(t,'on','both')
def reject(name,f):
 try:inspect(f(t),'on','both')
 except (ValueError,KeyError) as e:print('REJECT',name,str(e));return
 raise AssertionError('accepted '+name)
def alter(f):return lambda u:'\n'.join(f(l) for l in u.splitlines())+'\n'
x=rows(t,'P63T_ACTION')[0];sig='owner='+str(x['owner'])+' '
def actions(line):return line.startswith('THREAD_RWLOCK_PI ') and 'kind=8 ' in line and sig in line
reject('remove all true actions for one required ordinary owner',alter(lambda l:'' if actions(l) else l))
reject('wrong actual decision site',alter(lambda l:l.replace('site=4 ','site=2 ') if actions(l) else l))
reject('invented positive slice magnitude',alter(lambda l:re.sub(r'after=\d+', 'after=1',l) if actions(l) else l))
reject('mismatched actual backend in action',alter(lambda l:re.sub(r'backend=[0-9a-f]+','backend=abc0',l) if actions(l) else l))
reject('false RT donor',alter(lambda l:re.sub(r'donor=\d+', 'donor=0',l) if l.startswith('THREAD_RWLOCK_PI ') and 'kind=2 ' in l else l))
reject('missing lower-level end',alter(lambda l:'' if l.startswith('THREAD_RWLOCK_PI ') and 'kind=4 ' in l and sig in l else l))
irq=rows(t,'P63T_IRQ')[0];event=next(l for l in t.splitlines() if actions(l))
reject('event for native hard IRQ object',lambda u:u+re.sub(r'lock=[a-f0-9]+ ',f"lock={irq['lock']:x} ",event,count=1)+'\n')
sh=rows(t,'P63T_SHARED')[0]
reject('fabricated anonymous reader donation',lambda u:u+re.sub(r'owner=\d+',f"owner={sh['R0']}",event)+'\n')

# A slice with valid amount, owner and backend must still be rejected when
# its timestamp precedes every real wait inside the owner's work interval.
events=rows(t,'THREAD_RWLOCK_PI')
first_wait=min(e['ns'] for e in events if e['kind']==1 and e['owner']==x['owner'] and e['lock']==x['lock'])
assert x['held'] < first_wait <= x['work_end']
reject('slice before first same-object wait',lambda u:u+re.sub(r'ns=\d+',f"ns={first_wait-1}",event,count=1)+'\n')

if 'STAGE4_LOADER_BEGIN' in raw:
 bad=re.sub(r'(STAGE4_LOADER_BEGIN )[0-9a-f]{64}',r'\g<1>'+'0'*64,raw,count=1)
 reject('loader output digest mismatch',lambda _:bad)
