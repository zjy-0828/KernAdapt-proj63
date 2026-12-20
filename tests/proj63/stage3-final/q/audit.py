from pathlib import Path
import json,hashlib,sys,zipfile,statistics
p=Path(__file__).resolve().parent
s=p.parent
a=Path(sys.argv[1])
def h(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def read(f):return json.loads(f.read_bytes())
d=read(p/'paired.json')
assert len(d['boots'])==40 and (p/'01.rc').read_text().strip()=='0'
files=[p/f for f in ('01.log','01.rc','pins','run.sh','protocol.md','pair.py','control.log','paired.json','audit.py')]
last=None
for n,order in enumerate('NWPR WRNP RPWN PNRW PNRW RPWN WRNP NWPR RP PR PR RP'.split(),1):
 for x in order:
  k=f'{n:02}-{x}'
  g=p/'boots'/k
  m=read(g/'identity.json')
  v=read(g/'monotonic.json')
  row=d['boots'][k]
  folder=s/('qbuild/P' if x=='P' else 'press03-'+x)
  assert m['kernel']==h(folder/'bzImage')==row['meta']['kernel']
  assert m['cmd'][m['cmd'].index('-kernel')+1]==str(folder/'bzImage')
  assert m['initrd']==h(s/'busy.cpio') and 'ka_pressure='+str(3 if n<=8 else 2) in m['cmd'][m['cmd'].index('-append')+1].split()
  assert not last or last['end']<v['start'] and last['boot']==v['boot']
  last=v
  files.extend(g.glob('*'))
  files.extend(folder/f for f in ['.config','files.sha256','checkout','ka3_pressure.c','rwsem.c','rtmutex.c','rwbase_rt.c'] if (folder/f).exists())
assert len(set(z['meta']['serial_sha256'] for z in d['boots'].values()))==40
with zipfile.ZipFile(a/'Q同期原始记录.zip','x',zipfile.ZIP_DEFLATED) as z:
 sums=[]
 for f in sorted(set(files)):
  if f.is_file():
   rel=str(f.relative_to(s))
   z.write(f,rel)
   sums.append(h(f)+'  '+rel)
 z.writestr('SHA256SUMS','\n'.join(sums)+'\n')
with zipfile.ZipFile(a/'Q同期原始记录.zip') as z:
 assert z.testzip() is None
 for row in sums:
  digest,key=row.split('  ',1)
  assert digest==hashlib.sha256(z.read(key)).hexdigest()
print('verified',len(sums))
for x in 'NWRP':
 rows=[v for k,v in d['boots'].items() if k.endswith(x) and v['meta']['mode']==3]
 wins=[w for k,v in d['boots'].items() if k.endswith(x) for w in v['windows']]
 print(x,len(wins),sum(not w['W2'] for w in wins),max(w['full_ns'] for w in wins),sum(w['pending'] for w in wins),[statistics.median(v['meta'][key] for v in rows) for key in ('cpu_ns','queue_ns','slices')])

