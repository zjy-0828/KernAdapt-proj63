#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Assert actual post-olddefconfig options; hidden unset means n."""
from pathlib import Path
import sys
cfg, arm, profile = sys.argv[1:]
text = Path(cfg).read_text()
d = dict(line.split('=',1) for line in text.splitlines() if line.startswith('CONFIG_') and '=' in line)
def want(key, value):
    got=d.get('CONFIG_'+key,'n')
    if got != value: raise SystemExit(f'CONFIG_{key}: expected {value}, found {got}')
for k in ('MUTEX_PI','RWSEM_PI','RWSEM_READER_PI','RWLOCK_PI','RWLOCK_READER_PI'):
    want('PROJ63_'+k,'y' if arm in ('reference','q','group','spin','both') else 'n')
for k in ('RWSEM_VM_TEST','RWLOCK_VM_TEST','RWLOCK_READER_VM_TEST','LEGACY_VM_TESTS','THREAD_RWLOCK_OBSERVE'):
    want('PROJ63_'+k,'n')
want('PROJ63_GROUP_PI','y' if arm in ('group','both') else 'n')
want('PROJ63_SPIN_PI','y' if arm in ('spin','both') else 'n')
want('PROJ63_GROUP_UDF','n')
want('PROJ63_SOURCE_PI','y' if arm in ('group','spin','both') else 'n')
for k in ('GROUP_ADAPTIVE_WAIT','GROUP_SHORT_WAIT'):
    if 'CONFIG_PROJ63_'+k in text: raise SystemExit('Excluded symbol: '+k)
if arm in ('native','reference') and ('CONFIG_PROJ63_GROUP_PI' in text or 'CONFIG_PROJ63_SOURCE_PI' in text):
    raise SystemExit('Reference contains scoped symbols')
if arm in ('native','off','invalid'): want('PROJ63_UDF_CRED_RWLOCK','n')
for k in ('SMP','RT_MUTEXES','IRQ_WORK','PREEMPT','PREEMPT_COUNT','BUG','IKCONFIG','FUTEX_PI'): want(k,'y')
for k in ('PREEMPT_RT','SCHED_PROXY_EXEC'): want(k,'n')
for k in ('PROVE_LOCKING','LOCKDEP','DEBUG_LOCK_ALLOC','DEBUG_ATOMIC_SLEEP','DEBUG_RT_MUTEXES','DEBUG_RWSEMS'):
    want(k,'n' if profile=='release' else 'y')
want('KASAN','y' if profile=='kasan' else 'n')
want('KCSAN','y' if profile=='kcsan' else 'n')
if profile=='kasan': want('KASAN_GENERIC','y')
print(f'CONFIG PASS arm={arm} profile={profile} group={d.get("CONFIG_PROJ63_GROUP_PI","n")} source={d.get("CONFIG_PROJ63_SOURCE_PI","n")}')
if arm=='native' and 'CONFIG_PROJ63_' in text: raise SystemExit('Native arm has project symbols')
if arm=='invalid': print('CONFIG EXPECTED REJECTION: requested group=y with Q RWSEM_PI=n, resolved group=n/source=n')
