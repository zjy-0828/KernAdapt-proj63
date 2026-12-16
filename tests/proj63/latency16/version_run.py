"""Preplanned common-image experiment, never overwrite a failed boot."""
from pathlib import Path
from itertools import permutations
import sys, subprocess, json, hashlib
root=Path(sys.argv[1])
image=Path(sys.argv[2]).resolve()
warm=int(sys.argv[5]) if len(sys.argv)>5 else 32
options=f'p63.n=1024 p63.u=10000 p63.warm={warm} p63.mask=0x4050 '+sys.argv[3]
order=[''.join(p) for p in permutations('GAI')]
order+=list(reversed(order))
screen=sys.argv[4]=='screen'
plan=['XX'] if screen else order
root.mkdir(parents=True)
(root/'plan.json').write_text(json.dumps(dict(order=plan,params=options,image=str(image),sha256=hashlib.sha256(image.read_bytes()).hexdigest(),ids=[4,6,14],warm=warm,n=1024,threshold='abs(P50a-P50b)/min(P50a,P50b)<=0.05 for each same-image screening stratum; D//100 > F, F=max paired read cost',failure='retain every boot, do not substitute',roles={'G':'2b35893','A':'ab926dd','I':'1ffef4f'}),indent=2))
for block,sequence in enumerate(plan,1):
 for j,arm in enumerate(sequence):
  name=f'{j+1:02}-X' if screen else f'{block:02}-{arm}'
  print(name,flush=True)
  status=subprocess.run([sys.executable,str(Path(__file__).with_name('boot.py')),str(image),str(root/name),options,'--timeout','40'])
  if status.returncode: sys.exit(status.returncode)
