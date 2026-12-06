#!/usr/bin/env python3
"""Reject realistic mutations of completed trace output, without booting a guest."""
from pathlib import Path
import argparse,re
from audit import inspect,records
p=argparse.ArgumentParser();p.add_argument('serial',type=Path);a=p.parse_args();t=a.serial.read_text();inspect(t,'on','trace')
def must_fail(name,raw):
 try:inspect(raw,'on','trace')
 except (ValueError,KeyError) as e:print('REJECT',name,str(e)[:100]);return
 raise AssertionError('accepted '+name)
fifo=records(t,'P63RW_FIFO')[0];o=records(t,'P63RW_ACTION')[0];c=records(t,'P63RW_CANCEL')[0]
def change(fn):
 return '\n'.join(fn(line) for line in t.splitlines())+'\n'
owner='owner='+str(o['owner'])+' ';pair='owner='+str(fifo['low'])+' waiter='+str(fifo['high'])+' '
must_fail('remove all true grants for first ordinary target',change(lambda l:'' if 'kind=8 ' in l and owner in l else l))
must_fail('swap real RT donor',change(lambda l:re.sub(r'donor=\d+','donor=0',l) if 'kind=2 ' in l and pair in l else l))
must_fail('wrong public/backend identity',change(lambda l:re.sub(r'backend=[a-f0-9]+','backend=cafe',l) if 'RWSEM_PI ns=' in l and owner in l else l))
must_fail('override real waiter return code',change(lambda l:l.replace('rc=-4','rc=0') if 'P63RW_CW i=0 ' in l else l))
bad='RWSEM_PI ns=%d kind=8 site=4 sem=%x backend=%x role=1 mode=0 owner=%d waiter=0 donor=0 before=1 after=500001 result=120'%(c['last']+1,c['sem'],c['sem']+8,c['owner'])
must_fail('fake slice after all public cancellations',t+bad+'\n')
must_fail('false selected guard',change(lambda l:re.sub(r' g0=[0-9a-f]+',' g0=abc0',l) if 'P63AR case=forward phase=waiting ' in l else l))
must_fail('damaged trace record',t+'RWSEM_PI ns=525 kind=4 site=0 sem=z\n')
