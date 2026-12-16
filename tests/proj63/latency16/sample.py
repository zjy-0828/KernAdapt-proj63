"""Print one real acquisition and the full-stratum rank calculation."""
from pathlib import Path
import argparse,json
from stats import ROW,EXTENDED,capture,NAMES
import re

p=argparse.ArgumentParser()
p.add_argument('path',type=Path)
p.add_argument('id',type=int)
p.add_argument('loops',type=int)
args=p.parse_args()
d=args.path
g=capture(d)[args.id,args.loops]
m=json.loads((d/'result.json').read_text())
fmt=ROW if m['stride']==320 else EXTENDED
print('KernAdapt / KVM    |    '+d.name+'    |    '+NAMES[args.id]+'    |    monotonic nanoseconds')
print('rows.bin   SHA-256  '+m['sha256'])
cmd=json.loads((d/'identity.json').read_text())
print('bzImage    SHA-256  '+cmd['sha256'][cmd['command'][-3]])
print()
v=[x for x in fmt.iter_unpack((d/'rows.bin').read_bytes()) if x[:2]==(args.id,args.loops)]
a=v[g['warm']:]
x=a[0]
print('First measured attempt (zero-based sequence, warm-up retained)')
print(f'  seq={x[2]}  H.pid={x[5]}  H.cpu={x[6]} -> {x[38]}  object=0x{x[7]:x}')
print(f'  holder.cpu={x[12]}  held={x[8]}  pre-unlock={x[10]}  post-unlock={x[11]}')
print(f'  holder.prio={x[13]}  restored={x[14]}  loops={x[1]}  checksum={x[15]}')
print(f'  wait = got - attempt = {x[4]} - {x[3]} = {x[4]-x[3]} ns')
print()
print(f"All {len(a):,} measured requests  /  {g['warm']} warm-up records  /  no tail trimming")
s=sorted(x[4]-x[3] for x in a)
for k in (50,95,99,100):
    r=(len(s)*k+99)//100
    print(f"  {'MAX' if k==100 else 'P'+str(k):>4}  rank {r:5} of {len(s):5}    {s[r-1]:12,d} ns   {s[r-1]/1000:11.3f} us")
print()
print(f"100x clock gate: min(wait) // 100 = {s[0]//100:,} vs F = {g['floor_ns']:,} ns   "
      +('PASS' if g['resolved'] else 'HOLD'))
print('Snapshot before release does not isolate scheduler cost. All times are unadjusted.')
