"""Completed timing pilots only. CPU30, -B. Never starts guests or builds."""
import sys,json,hashlib,re,itertools,traceback
from collections import defaultdict
from statistics import median
from pathlib import Path
args=sys.argv[1:]
import csv,struct
# Run from results/dec16/agent-splits, even if installed in tests/proj63/latency16/review.
assert Path.cwd().parts[-3:]==('results','dec16','agent-splits'), 'run in results/dec16/agent-splits'
row=struct.Struct('<57Q')
read=lambda p:json.loads(p.read_bytes())
def load(p):
 with p.open() as f:return list(csv.DictReader(f))
def save(p,rows):
 with p.open('w') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]))
  w.writeheader()
  w.writerows(rows)
def clock(s):
 delta=list(map(int,itertools.chain.from_iterable(z.split(',') for z in re.findall(r'P63D \d+ \d+ \d+ ([\d,]+)$',s,re.M))))
 h=re.findall(r'P63CLOCK phase=(\d+) cpu=(\d+) cs=5 seq=(\d+) set=(\d+) hres=1 min=(\d+) max=(\d+) bad=0 change=0$',s,re.M)
 assert len(delta)==6144 and len(h)==12 and len({r[2:4] for r in h})==1
 for j,r in enumerate(h):
  v=delta[512*j:512*(j+1)]
  assert (int(r[0]),int(r[1]))==divmod(j,6) and min(v)==int(r[4])>0 and max(v)==int(r[5])
 return max(delta)

# Independently transcribed from the fixture case table; no production parser imports.
MODES=('SOLO INV MULTI CHAIN WW '+'SOLO WW READ_W W_READ TWO MIX INV INV2 '*2+
       'SOLO INV WW INV2 INV2 INV2 INV2').split()
FAMILIES=['mutex']*5+['rwsem']*8+['rwlock']*8+['rt_mutex']*3+['rwsem']*2+['rwlock']*2
names='solo inversion multi chain owner solo ww rw wr w2 mixed inversion inv2 solo ww rw wr w2 mixed inversion inv2 solo inversion owner w2_m0 w2_m1 w2_m0 w2_m1'.split()
NAMES=[family+'/'+n for family,n in zip(FAMILIES,names,strict=True)]
def schedule(cfg):
 total=0
 for i,mode in enumerate(MODES):
  if not cfg['mask']>>i&1:continue
  solo=mode=='SOLO'
  count=cfg['warm']+cfg['u' if solo else 'n']
  for stage,l in enumerate([0] if solo else [cfg['short'],cfg['long']]):
   total+=count
   yield i,stage,l,count,total
assert __debug__
core=[s[:2] for s in Path('../../../kernel/patches/latency16/series').read_text().splitlines()]
suffix=dict(C='48 39 45 55',M='53',X='54',F='',L='',G='48',H='48 49',Q='39',T='39 40',V='39 45',D='39 45 46',W='39 45 47',Y='39 45 46 51',Z='39 45 52',I='41',J='42',K='41 42',S='43',U='43 50',R='37',A='37 38',E='37 38 44')
groups={}
def add(label,arms,mask,timeout,n=512,short=32000,long=1600000,med=4000000,poll=False):
 params=('idle=poll ' if poll else '')+f'p63.n={n} p63.u=10000 p63.warm={n//4} p63.mask=0x{mask} p63.short={short} p63.long={long} p63.med={med}'
 groups[label]=(arms,params,timeout)
add('ordinary-order5','NFGH','c120000',220)
add('only-idle-order5','NFGH','c120000',220,poll=True)
add('polling-order5','NFGH','f121200',220,256,320000,4800000,12000000,True)
for label,arms in [('idle-assist-pilot','NFLQ'),('chain-assist-pilot','NLQT'),('peer-default','NDYZ')]:
 add(label,arms,'f121200',290 if label=='peer-default' else 180,256,320000)
add('dispatch-compare','NVDW','c120000',220,256,1600000,4800000,12000000,True)
add('peer-window','NDYZ','f121200',290,256,1600000,4800000,12000000,True)
for label,arms,mask in [('count-cross','FIJK','131300'),('gate-poll','NPSU','ecec0'),('spin-handoff','NPFS','1f'),('spin-handoff-xm','NPFS','c')]:
 add(label,arms,mask,160)
add('budget-ordinary','NDQY','101000',290,512,320000)
add('budget-poll','NDQY','101000',290,512,1600000,4800000,12000000,True)
add('notify-ordinary','NDVW','c121200',290,256,320000)
add('notify-poll','NDVW','c121200',290,256,1600000,4800000,12000000,True)
add('retire-ordinary','NTJD','c121200',290,256,320000)
add('retire-poll','NTJD','c121200',290,256,1600000,4800000,12000000,True)
add('stretch-ctrl','NCIK','1e',160)
add('stretch-xm','NCIK','c',160)
add('rekey-xm','NCUR','c',160)
add('rekey-ctrl','NCUR','1e',160)
add('owner-ordinary','NPFC','1f',160)
add('owner-xm','NPFC','c',160)
add('join-window','NTJK','f121200',290,256,1600000,4800000,12000000,True)
add('join-default','NTJK','f121200',290,256,320000)
add('select-window','NVCZ','f121200',290,256,1600000,4800000,12000000,True)
add('select-default','NVCZ','f121200',290,256,320000)
add('guard-exit','NFMX','34340',160)
for tag in ('-m','-no-m'):
 for label,arms in [('aged','NFRA'),('early','NFAE')]:add(label+tag,arms,'40400',180,256,1600000,4800000,10000000)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def ranks(v):
 v=sorted(v)
 return [v[(len(v)*k+99)//100-1] for k in (50,95,99,100)]
def wide(rows):
 keys=dict.fromkeys(k for x in rows for k in x)
 return [{k:r.get(k) for k in keys} for r in rows]
def checksum(n):
 # Exponentiate the fixture's affine recurrence modulo 2**32.
 a,b,x=1664525,1013904223,1
 while n:
  if n&1:x=(a*x+b)&0xffffffff
  a,b,n=a*a&0xffffffff,(a+1)*b&0xffffffff,n>>1
 return x
def work_spec(i,l,cfg,xm):
 low=checksum(l) if l else 0
 second=low if i in (9,12,17,20,24,25,26,27) else 0
 extra=low if i in (2,3,10,18) else 0
 m=checksum(cfg['med'])
 m0=m if i in (1,11,12,19,20,24,26) or (extra and xm) else 0
 m1=m if i in (12,20,25,27) else 0
 return low,second,extra,m0,m1
def run(label):
 arms,params,timeout=groups[label]
 kseries=suffix.copy()
 assisted='LQTVDWYZC'
 if label.startswith('budget-'):
  base='48 39 45 55 40 56'
  kseries.update(D=base,Q=base+' 63',Y=base+' 63 64')
 elif label.startswith('rekey-'):
  kseries.update(C='58',U='58 65',R='58 61 65')
  assisted=''
 elif label.startswith('stretch-'):
  kseries.update(C='58',I='58 61',K='58 62')
  assisted=''
 elif label.startswith('notify-'):
  base='48 39 45 55 40 56'
  kseries.update(D=base,V=base+' 59',W=base+' 60')
 elif label.startswith('owner-'):
  kseries['C']='58'
  assisted=assisted.replace('C','')
 elif label.startswith('join-'):
  kseries.update(J='48 39 45 55 40',K='48 39 45 52 40')
  assisted+='JK'
 elif label.startswith('retire-'):
  base='48 39 45 55 40'
  kseries.update(J=base,D=base+' 56')
  assisted+='J'  # T and D are already service arms in older pilots.
 d=Path('..')/label;s=Path('..')/(label+'-stats');out=Path(label)
 if not (d/'outcomes.jsonl').exists():return 'pending'
 out.mkdir(exist_ok=True)
 events=list(map(json.loads,(d/'outcomes.jsonl').read_text().splitlines()))
 (out/'events.json').write_text(json.dumps(events,indent=2))
 assert all(e['rc']==0 for e in events),events
 if len(events)<16:return f'{len(events)}/16'
 if not (s/'role-levels.csv').exists():return 'awaiting tables'
 plan=read(d/'plan.json');images=read(s/'images.json');audit=read(s/'audit.json')
 assert audit['plan']==plan and not audit['failures']
 assert (''.join(plan['images']),plan['params'],plan['timeout'])==groups[label]
 names=[f'{i+1:02}-{arms[(i+j)%4]}' for i in range(4) for j in (0,1,3,2)]
 assert names==[e['name'] for e in events]==[Path(b['path']).name for b in audit['boots']]
 assert set(names)=={p.name for p in d.glob('[0-9]*-*') if p.is_dir()}
 assert plan['order']==[''.join(n[-1] for n in names[j:j+4]) for j in range(0,16,4)]
 xm=label.endswith('-xm') or label in ('aged-m','early-m')
 for field in ('toolchain','normalized_commands','common_config'):
  assert all(images[a][field]==images[arms[0]][field] for a in arms)
 for a,img in images.items():
  p=Path(plan['images'][a]);r=p.parent
  assert img['path']==str(p) and sha(p)==img['image_sha256']==plan['sha256'][a]
  assert sha(r/'.config')==img['config_sha256'] and sha(r/'bench.c')==img['fixture']['sha256']
  assert img['toolchain']==(r/'compile.h').read_text().strip() and '~22.04.5)' in img['toolchain']
  assert img['arm']==(a if a in 'NP' else 'C')
  if a in suffix:
   c=read(r/'candidate.json')
   assert img['candidate']==c and [k[:2] for k in c['patches']]==core+kseries[a].split(),a
  opts=img['fixture']['options']
  assert opts['SERVICE']==(3 if a in assisted else 0) and bool(opts.get('EXTRA_MEDIUM'))==xm and opts['SEPARATE_LINES']==1 and not opts['EVENTS']
  assert bool(opts.get('AGED_ONCE'))==(a in 'AE')
  bench=(r/'bench.c').read_text()
  assert bench.count('proj63_rwsem_set_aged_once(')==(2 if a in 'AE' else 0)
  if a in 'AE':
   for obj in ('sem','typed.backend'):
    assert bench.index('BUG_ON(!proj63_rwsem_set_aged_once(&'+obj+', true));')<bench.index('setup_workers();')
 home=None;t=plan['prepared_mono_ns'];book={};cuts=defaultdict(list);seen=set()
 phases={(r['boot'],int(r['id']),int(r['loops']),r['metric']):r for r in load(Path('..')/(label+'-phases')/'phases.csv')}
 for e,b in zip(events,audit['boots']):
  name=e['name'];p=d/name;a=name[-1];img=images[a]
  assert all(sha(p/f)==h for f,h in b['sha256'].items()) and b['rows_ok'] and b['stride']==456
  m=read(p/'identity.json');o=read(p/'result.json');cmd=m['command']
  assert m['cwd']==str(p.resolve()) and m['host_boot']==plan['host_boot'] and m['timeout']==timeout
  assert t<m['start_mono_ns']<o['end_mono_ns']<=e['end_mono_ns'];t=e['end_mono_ns']
  assert cmd[-3]==img['path'] and m['sha256'][cmd[-3]]==img['image_sha256'] and cmd[-1]=='console=ttyS0,115200 loglevel=7 panic=-1 '+params
  platform=(cmd[:-3],m['env'],m['host'],{k:v for k,v in m['sha256'].items() if k!=cmd[-3]})
  if home is None:home=platform
  assert home==platform and plan['launcher'] in platform[-1].values()
  log=(p/'serial.log').read_text()
  assert ('using polling idle threads' in log)==params.startswith('idle=poll') and re.search(r'LINUX_COMPILER\s+"(.*?)"',img['toolchain'])[1] in log
  floor=clock(log);cfg=b['config']
  assert all(cfg[k]==int(v,0) for k,v in re.findall(r'p63\.(\w+)=(\S+)',params))
  assert re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)',log)==[(str(i),str(l),str(n)) for i,_,l,_,n in schedule(cfg)]
  jobs=re.findall(r'P63JOBS id=(\d+) cpu=2 fifo=50 stopped=1 jobs=(\d+)',log)
  assert len(jobs)==log.count('P63JOBS') and [int(i) for i,_ in jobs]==([i for i,j,*_ in schedule(cfg) if j==0] if a in assisted else [])
  assert cfg['pi']==('00000' if a=='N' else '11111') and cfg['selected_service']==(a in assisted)
  assert cfg['hcpu']==3 and cfg['service_cpu']==(2 if a in assisted else None)
  assert ('P63XM ' in log)==xm and ('P63AGED ' in log)==(a in 'AE')
  assert bool(cfg.get('aged_once'))==(a in 'AE') and bool(cfg.get('extra_medium'))==xm
  if a in 'AE':
   assert log.count('P63AGED enabled=1 before_workers=1')==1 and log.index('P63AGED ')<log.index('P63BEGIN ')
  actors=b['actors']
  assert [(int(k),int(t),int(c),int(f)) for k,t,c,f in re.findall(r'P63ACT role=(\d+) pid=(\d+) cpu=(\d+) fifo=(\d+)',log)]==list(zip(range(6),actors,[1,2,4,1,2,3],[10,10,20,40,40,80]))
  assert floor==b['F_ns'] and o['sha256']==b['sha256']['rows.bin'] and o['sha256'] not in seen
  seen.add(o['sha256'])
  for key,addr in b['objects'].items():
   assert addr==int(img['layout'][dict(mutex='primary',bridge='bridge',rwsem='sem',rwlock='typed')[key]]['address'],16)
  data=row.iter_unpack((p/'rows.bin').read_bytes())
  for spec,g in zip(schedule(cfg),b['stages'],strict=True):
   i,stage,l,count,_=spec
   assert (g['id'],g['loops'],g['family'],g['mode'])==(i,l,FAMILIES[i],MODES[i])
   v=defaultdict(list);over=0
   expected_work=work_spec(i,l,cfg,xm)
   for j,x in enumerate(itertools.islice(data,count)):
    assert x[:3]==(i,l,j)
    assert (x[15],x[23],x[39],x[33],x[34])==expected_work,(name,i,l,j,'work')
    for k in (0,1):
     if expected_work[3+k]:
      assert x[3]<=x[29+k]<x[31+k] and x[35+k]==k+1,(name,i,l,j,'M',k)
     else:assert not (x[29+k] or x[31+k] or x[35+k]),(name,i,l,j,'unexpected M',k)
    primary=b['objects'].get(FAMILIES[i])
    assert x[5]==actors[5] and x[7]==b['objects']['bridge' if i==3 else FAMILIES[i]]
    if l:assert x[40]==actors[0] and x[42]==primary
    if MODES[i] in ('INV2','TWO'):assert x[41]==actors[1] and x[43]==primary
    if MODES[i] in ('MIX','MULTI','CHAIN'):assert x[50]==actors[2] and x[51]==primary
    if j<cfg['warm']:continue
    h=x[4]-x[3];v['h_wait_ns'].append(h)
    if not l:continue
    z=max(x[10],x[18]);tail=x[4]-z;end=max(x[11],x[19]);mend=max(x[31:33])
    v['handoff_ns'].append(tail);v['last'].append(z-x[3]);v['got_minus_all_releases_ns'].append(x[4]-end)
    v['all_recorded_from_h_ns'].append(max(x[37],end,mend,x[26])-x[3])
    if mend:v['last_m_from_h_ns'].append(mend-x[3])
    if x[24]:
     v['x_wait_ns'].append(x[25]-x[24]);v['both_done_from_first_ns'].append(max(x[37],x[26])-x[24])
    if x[18]:
     overlap=max(0,min(x[10],x[18])-max(x[9],x[17]));over+=int(overlap>0)
     v['l_work_overlap_ns'].append(overlap)
     cuts[a,i,l,int(x[18]>x[10]),int(x[54]>0)].append((tail,abs(x[10]-x[18]),h,x[21],x[54]))
   ok=min(v['h_wait_ns'])//100>floor
   r=dict(boot=name,id=i,case=NAMES[i],loops=l,n=len(v['h_wait_ns']),overlap=over,resolved=ok)
   for k,vals in v.items():
    q=ranks(vals)
    if k!='last':
     ref=phases[name,i,l,k]
     assert q==[int(ref[f]) for f in ('p50','p95','p99','maximum')],(name,i,l,k)
    for rank,value in zip((50,95,99,100),q):r[k+str(rank)]=value
   book[name,i,l]=r
  assert next(data,None) is None
 save(out/'direct.csv',wide(list(book.values())))
 splits=[]
 for (a,i,l,last,sw),vals in sorted(cuts.items()):
  r=dict(arm=a,id=i,loops=l,last=last,h_switched=sw,n=len(vals),reader1_prio19=sum(x[3]==19 for x in vals),h_nv_ge2=sum(x[4]>=2 for x in vals))
  for ix,k in enumerate(('tail','end_gap','h_wait')):
   for q,t in zip((50,95,99,100),ranks(x[ix] for x in vals)):r[f'{k}_ns_p{q}']=t
  splits.append(r)
 if splits:
  save(out/'exit5.csv',splits)
  if (s/'exit-order.csv').exists():assert load(out/'exit5.csv')==load(s/'exit-order.csv')
 levels={(int(r['id']),int(r['loops']),r['arm']):r for r in load(s/'levels.csv')}
 paired={(int(r['id']),int(r['loops']),r['base'],r['test'],r['metric']):r for r in load(s/'paired.csv')}
 report=[]
 for i,l in sorted({k[1:] for k in book}):
  rows={a:[book[f'{b:02}-{a}',i,l] for b in range(1,5)] for a in arms}
  for a,rr in rows.items():
   ref=levels[i,l,a]
   assert int(ref['resolution_pass'])==sum(x['resolved'] for x in rr)
   assert [float(ref[k]) for k in ('p50','p95','p99','max')]==[f(r['h_wait_ns'+str(q)] for r in rr) for q,f in [(50,median),(95,median),(99,median),(100,max)]]
  for a,b in itertools.combinations(arms,2):
   bad=' '.join(x['boot'] for x in rows[a]+rows[b] if not x['resolved'])
   r=dict(id=i,case=NAMES[i],loops=l,base=a,test=b,failed=bad,n=sum(z['n'] for z in rows[b]),overlap=sum(z['overlap'] for z in rows[b]))
   for metric in ('h_wait_ns','last','handoff_ns','all_recorded_from_h_ns','last_m_from_h_ns','x_wait_ns','both_done_from_first_ns'):
    for rank in (50,95,99,100):
     k=metric+str(rank)
     if k not in rows[a][0]:continue
     v=[100*(x[k]-y[k])/x[k] for x,y in zip(rows[a],rows[b]) if x[k]]
     if len(v)!=4:continue
     r[k]=round(median(v),4);r[k+'_wins']=sum(t>0 for t in v)
     if metric=='h_wait_ns':
      ref=paired[i,l,a,b,'p'+str(rank) if rank!=100 else 'max']
      assert float(ref['median_pct'])==median(v) and list(map(float,ref['each_pct'].split()))==v
   report.append(r)
 save(out/'paired5.csv',wide(report))
 return f"PASS boots=16 stages={len(book)} failed_resolution={sum(not z['resolved'] for z in book.values())} splits={len(splits)}"
if __name__!='__main__':args=[]
elif args==['--list']:
 print(*groups)
 sys.exit(0)
elif not args:args=list(groups)
failed=False
for label in args:
 try:result=run(label)
 except Exception:
  failed=True;result=traceback.format_exc()
 print(label,result,flush=True)
 if label in groups and Path(label).is_dir():(Path(label)/'status5.txt').write_text(result+'\n')
if __name__=='__main__':sys.exit(failed)
