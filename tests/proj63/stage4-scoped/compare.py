#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""No-fixture Q reference vs scoped Q-only object comparison."""
import hashlib,json,subprocess,sys
from pathlib import Path
def read(r,n): return (r/'receipt'/n).read_text().strip()
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
a,b=map(Path,sys.argv[1:])
if (read(a,'arm'),read(b,'arm')) != ('reference','q'): raise SystemExit('Expected unchanged Q reference and scoped Q-only')
if read(a,'profile')!=read(b,'profile') or any(read(x,'fixture')!='none' for x in (a,b)): raise SystemExit('Matched profile and no fixtures required')
for r in (a,b):
    if not (r/'receipt'/'built').is_file(): raise SystemExit('Unbuilt image')
    subprocess.run(['sha256sum','-c',str((r/'receipt'/'build.sha256').resolve())],cwd=r,check=True,stdout=subprocess.DEVNULL)
def cfg(r):
    return {x for x in (r/'receipt'/'final.config').read_text().splitlines() if (x.startswith('CONFIG_') or x.startswith('# CONFIG_')) and not any(k in x for k in ('CONFIG_PROJ63_GROUP_PI','CONFIG_PROJ63_SOURCE_PI','CONFIG_PROJ63_SPIN_PI','CONFIG_PROJ63_GROUP_UDF'))}
for sym in ('GROUP_PI','SOURCE_PI','SPIN_PI','GROUP_UDF'):
    if any(line.startswith('CONFIG_PROJ63_'+sym+'=') for line in read(b,'final.config').splitlines()): raise SystemExit('Unexpected option '+sym)
delta=cfg(a)^cfg(b)
if delta: raise SystemExit(f'Unmatched config: {sorted(delta)}')
def listing(r):
    return {p.relative_to(r/'obj') for p in (r/'obj'/'kernel'/'locking').glob('*.o')} | {Path('kernel/fork.o')} | {p.relative_to(r/'obj') for p in (r/'obj/kernel/sched').glob('*.o')}
aa,bb=listing(a),listing(b)
if not {Path('kernel/sched/build_policy.o'),Path('kernel/sched/core.o')} <= aa: raise SystemExit('Missing scheduler objects')
if aa!=bb: raise SystemExit(f'Object inventory mismatch: {sorted(str(x) for x in aa^bb)}')
def dis(p): return b'\n'.join(subprocess.check_output(['objdump','-dr',str(p)]).splitlines()[2:])
rows=[]
for f in sorted(aa):
    p,q=a/'obj'/f,b/'obj'/f
    if not (p.is_file() and q.is_file()): raise SystemExit(f'Missing {f}')
    x,y=sha(p),sha(q)
    rows.append(dict(object=str(f),reference_sha=x,scoped_sha=y,byte_equal=x==y,disassembly_equal=dis(p)==dis(q)))
print(json.dumps(dict(config_equal_except_scoped_unset_symbols=True,reference=str(a),scoped=str(b),objects=rows,total=len(rows),byte_equal=sum(r['byte_equal'] for r in rows),disassembly_equal=sum(r['disassembly_equal'] for r in rows)),indent=2))
if not all(r['disassembly_equal'] for r in rows): raise SystemExit(1)
