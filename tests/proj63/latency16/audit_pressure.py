"""Independent replay of diagnostic serial, QMP, SHA, placement and progress records."""
import csv,json,hashlib,re,struct
from pathlib import Path
from statistics import median
import argparse

if not __debug__:
 raise SystemExit('run without -O to enable assertions')
parser=argparse.ArgumentParser(description='Second parser for the four-arm two-level pressure diagnostic')
parser.add_argument('root',type=Path)
parser.add_argument('dest',type=Path)
parser.add_argument('added',nargs='+')
args=parser.parse_args()
root=args.root.resolve()
dest=args.dest
dest.mkdir(parents=True,exist_ok=True)
def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
plan=read(root/'plan.json')
seq=['NPTD','PDNT','DTPN','TNDP']
assert plan['order']==seq and len(set(plan['sha256'].values()))==4
boots=[f'{j:02}-{a}' for j,arms in enumerate(seq,1) for a in arms]
outcomes=list(map(json.loads,(root/'outcomes.jsonl').read_text().splitlines()))
assert [(x['name'],x['rc']) for x in outcomes]==[(x,0) for x in boots]
images={a:Path(img) for a,img in plan['images'].items()}
assert len(set(sha(p.parent/'fair.c') for p in images.values()))==1
for a,p in images.items():
 assert sha(p)==plan['sha256'][a]
 manifest={f:d for d,f in map(str.split,(p.parent/'SHA256SUMS').read_text().splitlines())}
 for name in ['fair.c','bzImage','.config']:
  assert manifest[name]==sha(p.parent/name)
d,t=[read(images[a].parent/'candidate.json') for a in 'DT']
patches=root.parents[2]/'kernel/patches/latency16'
added={p.name:sha(p) for p in patches.glob('*.patch') if p.name[:2] in args.added}
assert len(added)==len(set(args.added)) and not set(d['patches']).intersection(added)
assert t['patches']=={**d['patches'],**added}
assert all(sha(patches/name)==h for name,h in t['patches'].items())
if '38' in args.added:
 names=(patches/'series-v2').read_text().splitlines()
 prefix=(patches/'series').read_text().splitlines()
 assert list(d['patches'])==prefix and list(t['patches'])==names
 assert [p[:2] for p in names[len(prefix):]]==args.added
 assert len({p.with_name('compile.h').read_text() for p in images.values()})==1
 assert all('~22.04.5)' in p.with_name('compile.h').read_text() for p in images.values())
 changed={'kernel/locking/rtmutex.c','kernel/locking/rwsem.c','kernel/locking/rwbase_rt.c','include/linux/rwsem.h'}
else:
 changed={'kernel/locking/rwsem.c','include/linux/rwsem.h'} if '30' in args.added else {'kernel/locking/rwsem.c'}
assert {k for k in d['output'] if d['output'][k]!=t['output'][k]}==changed
assert d['release_probe']==t['release_probe'] and d['us']==t['us']
suffix='_mono_ns' if 'prepared_mono_ns' in plan else '_ns'
prev=plan['prepared'+suffix]
hashes=set()
identities=[]
allrows=[]
cases=[]
def parse(line,tag):
 assert line.startswith(tag+' ')
 words=line.split()[1:]
 v={k:x if k in ['op','lock'] else int(x) for k,x in map(lambda s:s.split('='),words)}
 assert len(words)==len(v)
 return v
for boot,out in zip(boots,outcomes):
 p=root/boot
 a=boot[-1]
 meta=read(p/'identity.json')
 resp=read(p/'result.json')
 assert meta['command'][-4:]==['-kernel',str(images[a]),'-append','console=ttyS0,115200 loglevel=7 panic=-1 p63.tiers=1 p63.n=8 p63.u=16 p63.warm=2 p63.mask=0x2']
 assert meta.get('host_boot')==plan.get('host_boot')
 assert prev<meta['start'+suffix]<resp['end'+suffix]<=out['end'+suffix]
 prev=out['end'+suffix]
 assert meta['cwd']==str(p) and meta['timeout']==80 and meta['sha256'][str(images[a])]==plan['sha256'][a]
 runtime={k:v for k,v in meta['sha256'].items() if k!=str(images[a])}
 if boot==boots[0]:
  profile=(meta['host'],meta['command'][:-4],runtime,meta['env'])
  for source,digest in runtime.items():
   path=Path(source)
   if path.name=='boot.py' and root.name in ('tiers1','tiers2'):
    # The launcher later gained monotonic timestamps. Check the archived
    # code that these two matrices actually ran, without switching HEAD.
    import subprocess
    archived=subprocess.check_output(['git','show',
        'b80db2b335679e72b6e19e1548954e7672de3089:'+str(path.relative_to(root.parents[2]))],
        cwd=root.parents[2])
    assert hashlib.sha256(archived).hexdigest()==digest==plan['launcher']
   else:
    assert sha(path)==digest,source
 else:assert profile==(meta['host'],meta['command'][:-4],runtime,meta['env'])
 log=(p/'serial.log').read_text()
 assert not (p/'stderr.log').read_bytes() and not re.search('FAIL|panic:|WARNING:|BUG:|Oops:|P63TIERS partial',log)
 assert resp['ok'] and resp['rows']==20 and resp['stride']==456 and resp['bytes']==9120
 assert f"P63DUMP addr={resp['addr']:x} bytes=9120 rows=20 stride=456" in log
 q=list(map(json.loads,(p/'qmp.jsonl').read_text().splitlines()))
 assert [v['arguments'] for v in q if v.get('execute')=='pmemsave']==[dict(val=resp['addr'],size=9120,filename=str(p/'rows.bin'))]
 assert not any('error' in x for x in q)
 digest=sha(p/'rows.bin')
 assert digest==resp['sha256'] and digest not in hashes
 hashes.add(digest)
 records=list(struct.iter_unpack('<57Q',(p/'rows.bin').read_bytes()))
 for j,x in enumerate(records):
  assert x[:3]==(1,(32000,320000)[j//10],j%10) and x[3]<x[4] and x[6]==3
 identities.append(dict(boot=boot,serial=sha(p/'serial.log'),rows=digest,image=plan['sha256'][a]))
 pi=int(a!='N')
 lines=[l.split('P63TIERS ')[1] for l in log.splitlines() if 'P63TIERS ' in l]
 assert len(lines)==26 and lines[-1]=='DONE' and lines[0]==f'BEGIN half_ns=1000000000 lead_ns=20000000 hold_us=8 sem_pi={pi} typed_pi={pi} cutoff=acquire offsets=end'
 assert 'P63BEGIN n=8 u=16 warm=2 mask=2 short=32000 long=320000 med=1500000 pi='+str(pi)*5 in log
 for j,(lock,n) in enumerate([('rwsem',0),('rwsem',2),('typed',0),('typed',2)]):
  roles=[parse(x,'row') for x in lines[1+j*6:6+j*6]]
  c=parse(lines[6+j*6],'case')
  for cpu,v in enumerate(roles,1):
   fifo=(10,50,50,50,25)[cpu-1]
   assert (v['lock'],v['readers'],v['cpu'],v['fifo'],v['op'])==(lock,n,cpu,fifo,'R' if 2<=cpu<=1+n else 'W')
   assert v['base']==v['final']==99-fifo and v['bad_prio']==0 and v['post'] in (0,1)
   assert all(v[key]>=0 for key in v if key not in ('lock','op','last_drop_ns','last_got_ns'))
   assert v['last_drop_ns']>v['last_got_ns'] and (v['last_got_ns']>=0)==bool(v['post'])
   assert all((v[k]>0)==(v[m]>0) for k,m in [('first','max1_ns'),('second','max2_ns'),('post','post_max_ns')])
   assert v['max_ns']==max(v['max1_ns'],v['max2_ns'])
   assert v['all_max_ns']>=max(v['max_ns'],v['post_max_ns'])
   if fifo!=50:
    assert v['lead']==v['cross_start']==0 and v['all_max_ns']==max(v['max_ns'],v['post_max_ns'])
    if not v['first'] and not v['second']:
     assert v['post']==1 and v['post_max_ns']==2000000000+v['last_got_ns']-v['lag_ns']
   allrows.append(dict(boot=boot,**v))
  assert (c['lock'],c['readers'],c['restored'],c['exclusive'],c['timeout'])==(lock,n,1,1,0)
  for idx,prefix in [(0,'low'),(4,'mid')]:
   for k in ['first','second','post']:assert c[prefix+'_'+k]==roles[idx][k]
  high=roles[1:4]
  low=[roles[0],roles[4]]
  def moves(a):return all(v['first']>0 and v['second']>0 for v in a)
  loaded=moves(high) and all(v['lag_ns']<20000000 for v in high)
  assert c['both']==moves(low) and c['loaded']==loaded
  win=loaded and moves(low) and all(v['lag_ns']<20000000 for v in low)
  cases.append(dict(arm=a,boot=boot,case=lock+str(n),passed=int(win),loaded=int(loaded),
    empty=sum(v[k]==0 for v in low for k in ('first','second')),
    first10=low[0]['first'],second10=low[0]['second'],first25=low[1]['first'],second25=low[1]['second'],
    low10=low[0]['all_max_ns'],low25=low[1]['all_max_ns'],
    high_max=max(v['all_max_ns'] for v in high),high_ops=sum(v['first']+v['second'] for v in high)))
for name,items in [('cases',cases),('roles',allrows),('ids',identities)]:
 with (dest/(name+'.csv')).open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(items[0]),lineterminator='\n')
  w.writeheader()
  w.writerows(items)
print('worst start lag',max(x['lag_ns'] for x in allrows if x['fifo']<50))
for a in 'NPDT':
 r=[x for x in cases if x['arm']==a]
 print(a,'pass',sum(x['passed'] for x in r),'loaded',sum(x['loaded'] for x in r),'empty',sum(x['empty'] for x in r),'worst ns',*[max(x[k] for x in r) for k in ['low10','low25','high_max']],'high ops',sum(x['high_ops'] for x in r))
 for c in ['rwsem0','rwsem2','typed0','typed2']:
  g=[x for x in r if x['case']==c]
  print(c,sum(x['passed'] for x in g),max(x['high_max'] for x in g),median(x['high_ops'] for x in g))

paired=[]
for x in cases:
 if x['arm']!='D':continue
 y,=[item for item in cases if item['arm']=='T' and item['case']==x['case'] and item['boot'][:2]==x['boot'][:2]]
 paired.append(dict(block=int(x['boot'][:2]),scenario=x['case'],D_count=x['high_ops'],T_count=y['high_ops'],
  change_count_pct=100*(y['high_ops']-x['high_ops'])/x['high_ops'],D_max_ns=x['high_max'],T_max_ns=y['high_max'],
  change_max_pct=100*(y['high_max']-x['high_max'])/x['high_max']))
assert len(paired)==16
with (dest/'paired50.csv').open('w',newline='') as f:
 w=csv.DictWriter(f,fieldnames=list(paired[0]),lineterminator='\n')
 w.writeheader()
 w.writerows(paired)
for key in ['change_count_pct','change_max_pct']:
 print(key,median(x[key] for x in paired),'decreases',sum(x[key]<0 for x in paired))
