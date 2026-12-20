from pathlib import Path
from hashlib import sha256
import os,json,zipfile,re,sys
from functools import lru_cache
s=Path.home()/'ka-stage3-1220'
a=Path(sys.argv[1])
@lru_cache(None)
def h(f):return sha256(f.read_bytes()).hexdigest()
def load(f):return json.loads(f.read_bytes())
def rel(f):return str(f.relative_to(s))
files=set()
for root in ['qjoint','qmatrix-tools','udfq01','qplain01','qbuild','final-p','final-q']:
 for path,dirs,names in os.walk(s/root):
  dirs[:]=[x for x in dirs if x not in ('obj','linux','repo','.git','__pycache__','lab','objects') and not (root.startswith('final-') and x=='boots')]
  for fn in names:
   f=Path(path)/fn
   if f.is_symlink() or f.stat().st_size>30000000: continue
   if f.suffix in ('.json','.log','.jsonl','.sha256','.c','.h','.sh','.patch','.py','.rc','.config','.txt','.md','.raw','.diff','.path') or fn in ['.config','Makefile','checkout','revision','worktree','begin','end','rc','plan','built','pins','boot-id','passed','start','status','list','imports','modinfo']: files.add(f)
boots=[];images={};intervals=[]
for f in sorted(files):
 if f.name!='identity.json':continue
 m=load(f)
 if 'cmd' not in m:continue
 d=f.parent;c=m['cmd']
 k=Path(c[c.index('-kernel')+1]);init=Path(c[c.index('-initrd')+1])
 assert h(k)==m['kernel'] and h(init)==m['initrd']
 r=load(d/'result.json') if (d/'result.json').exists() else {}
 b=k.parent
 images[rel(k)]=dict(sha=h(k),config=h(b/'.config'),checkout=(b/'checkout').read_text().strip() if (b/'checkout').exists() else None,rwsem=h(b/'rwsem.c') if (b/'rwsem.c').exists() else None)
 log=d/'serial.log'
 clock=load(d/'monotonic.json') if (d/'monotonic.json').exists() else None
 if clock:intervals.append((clock['boot'],clock['start'],clock['end'],rel(d)))
 boots.append(dict(folder=rel(d),kernel=rel(k),initrd=rel(init),serial=h(log),ok=r.get('ok'),exit=r.get('exit'),alarm=bool(re.search(rb'Kernel panic|WARNING:|Oops:|BUG:|FAIL|possible circular|soft lockup',log.read_bytes()))))
intervals.sort()
assert all(l[0]!=r[0] or l[2]<r[1] for l,r in zip(intervals,intervals[1:]))
summary=dict(boots=len(boots),images=len(images),clock=len(intervals),flags=[v['folder'] for v in boots if not v['ok'] or v['alarm']])
print(summary)
out=json.dumps(dict(summary=summary,images=images,boots=boots),indent=2)
(a/'功能索引.json').write_text(out)
with zipfile.ZipFile(a/'Q功能原始记录.zip','x',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
 items=[]
 for f in sorted(files):
  z.write(f,rel(f));items.append(h(f)+'  '+rel(f))
 z.writestr('SHA256SUMS','\n'.join(items)+'\n')
with zipfile.ZipFile(a/'Q功能原始记录.zip') as z:
 for row in items:
  v,f=row.split('  ',1)
  assert sha256(z.read(f)).hexdigest()==v
print('files checked',len(items))
