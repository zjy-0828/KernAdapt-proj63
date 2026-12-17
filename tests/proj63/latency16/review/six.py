"""Six fixed latency comparisons, repository root: python3 -B tests/proj63/latency16/review/six.py OUTPUT_DIR.
Reads existing artifacts only. Recomputes guest waits and timing gates directly.
Structural qualification additionally checked against archived validation reports.
"""
import argparse,csv,hashlib,json,struct,re,itertools,math
from pathlib import Path
from statistics import median
if not __debug__: raise SystemExit("must run without optimization")
args=argparse.ArgumentParser(description=__doc__)
args.add_argument("output",type=Path)
out=args.parse_args().output
base_dir=Path.cwd()
root=base_dir/'results/dec16'
evidence=base_dir/'evidence/proj63/2026-12-16-latency'
series=base_dir/'kernel/patches/latency16'
assert (series/'series').is_file()
out.mkdir(parents=True,exist_ok=False)
profiles={'stress':(0xf1e5e4e,1600000,4800000,12000000),'extra':(0xf004040c,320000,1600000,4000000),'backend':(0xf1ff200,320000,1600000,4000000)}
targets={'stress':('NPFL','NPF',[1,2,11,12]),'extra':('NPCF','NPF',[3]),'backend':('NBPL','NPL',[18])}
def burn(n):
 a,b,x=1664525,1013904223,1
 while n:
  if n&1:x=(a*x+b)&0xffffffff
  a,b,n=a*a&0xffffffff,(a+1)*b&0xffffffff,n>>1
 return x
metrics=['p50','p95','p99','max']
def read(p):return json.loads(p.read_bytes())
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  while data:=f.read(1024**2):h.update(data)
 return h.hexdigest()
def load(p):
 with p.open() as f:return list(csv.DictReader(f))
def save(p,data):
 with open(out/p,'w',newline='') as f:
  w=csv.DictWriter(f,list(data[0]),lineterminator="\n");w.writeheader();w.writerows(data)
def floor_ns(log):
 assert 'clocksource: Switched to clocksource kvm-clock' in log
 hs=re.findall(r'P63CLOCK phase=(\d+) cpu=(\d+) cs=5 seq=(\d+) set=(\d+) hres=1 min=(\d+) max=(\d+) bad=0 change=0$',log,re.M)
 ds=re.findall(r'P63D (\d+) (\d+) (\d+) ([\d,]+)$',log,re.M)
 assert len(hs)==12 and len(ds)==192 and len({h[2:4] for h in hs})==1
 peak=0
 for j,h in enumerate(hs):
  assert tuple(map(int,h[:2]))==divmod(j,6)
  v=[]
  for phase,cpu,off,chunk in ds[j*16:j*16+16]:
   assert (phase,cpu)==h[:2] and int(off)==len(v)
   v.extend(map(int,chunk.split(',')))
  assert len(v)==512 and min(v)==int(h[4])>0 and max(v)==int(h[5])
  peak=max(peak,max(v))
 return peak
def sample(label):
 ev=evidence/label
 hashes={k:v for v,k in (line.split() for line in (ev/'raw.sha256').read_text().splitlines())}
 previous=0;ref=None
 full,arms,ids=targets[label]
 order12=[''.join(full[(i+k)%4] for k in (0,1,3,2)) for i in range(4)]*3
 for stage,order in [('screen',[full,full[::-1]]),('run',order12)]:
  d=root/(label+('-check' if stage=='screen' else '12'))
  plan=read(d/'plan.json')
  assert plan==read(ev/(stage+'-plan.json')) and plan['order']==order and plan['sha256']==image_hash
  assert plan['prepared_mono_ns']>previous
  previous=plan['prepared_mono_ns']
  signature=[plan[k] for k in ('images','host_boot','launcher','params','protocol')]
  if ref is None:ref=signature
  assert ref==signature
  cfg={k:int(v,0) for k,v in re.findall(r'p63\.(\w+)=(\S+)',plan['params'])}
  assert cfg['n']==1024 and cfg['warm']==256 and cfg['u']==10000
  assert (cfg['mask'],cfg['short'],cfg['long'],cfg['med'])==profiles[label]
  expected=[f'{i:02}-{a}' for i,s in enumerate(order,1) for a in s]
  events=list(map(json.loads,(d/'outcomes.jsonl').read_text().splitlines()))
  assert [(x['name'],x['rc']) for x in events]==[(k,0) for k in expected]
  assert set(expected)=={x.name for x in d.glob('[0-9]*-*') if x.is_dir()}
  for e in events:
   name=e['name'];a=name[-1];p=d/name
   if a not in arms:
    previous=e['end_mono_ns']
    continue
   for f in ('rows.bin','serial.log','identity.json','result.json'):
    h=digest(p/f)
    assert h==hashes[f'{d.name}/{name}/{f}'],(d,name,f)
    if f=='rows.bin':
     assert h not in seen
     seen.add(h);rawsha=h
   m=read(p/'identity.json');o=read(p/'result.json')
   assert previous<m['start_mono_ns']<o['end_mono_ns']<=e['end_mono_ns'] and m['host_boot']==plan['host_boot']
   previous=e['end_mono_ns']
   assert o['ok'] and o['stride']==456 and o['sha256']==rawsha and o['bytes']==o['rows']*456==(p/'rows.bin').stat().st_size
   assert m['command'][-3]==plan['images'][a] and m['sha256'][plan['images'][a]]==image_hash[a] and m['command'][-1].endswith(' '+plan['params'])
   log=(p/'serial.log').read_text()
   assert ('using polling idle threads' in log)==(label=='stress') and ('P63JOBS ' in log)==(a=='L') and compiler in log
   assert ('P63BEGIN n={n} u={u} warm={warm} mask={mask:x} short={short} long={long} med={med} pi='.format(**cfg)+('00000' if a=='N' else '11111')) in log
   assert 'Linux version 6.18.0 ' in log and ('P63XM ' in log)==(label=='extra')
   assert not re.search(r'BUG:|WARNING:|Oops:|Kernel panic|Call Trace:',log)
   acts=[tuple(map(int,g)) for g in re.findall(r'P63ACT role=(\d+) pid=(\d+) cpu=(\d+) fifo=(\d+)',log)]
   assert [(k,c,z) for k,t,c,z in acts]==[(0,1,10),(1,2,10),(2,4,20),(3,1,40),(4,2,40),(5,3,80)]
   assert len(set(t for k,t,c,z in acts))==6
   if a=='L':
    jobs=re.findall(r'P63JOBS id=18 cpu=2 fifo=50 stopped=1 jobs=(\d+)$',log,re.M)
    assert len(jobs)==log.count('P63JOBS id=18 ')==1
    service.append(dict(study=label,stage=stage,boot=name,jobs_both_stages_including_warmup=int(jobs[0])))
   floor=floor_ns(log)
   boundaries=[];offset=0
   with (p/'rows.bin').open('rb') as f:
    for i in range(32):
     if not cfg['mask']>>i&1:continue
     for l in ([0] if i in (0,5,13,21) else [cfg['short'],cfg['long']]):
      total=256+(1024 if l else 10000)
      boundaries.append((i,l,offset+total))
      if i in ids and l==cfg['long']:
       f.seek(offset*456);buf=f.read(total*456);v=[]
       val,med=burn(l),burn(cfg['med'])
       actors=[r[1] for r in acts]
       first=overlap=0
       for j,x in enumerate(struct.iter_unpack('<57Q',buf)):
        case,work,seq,start,end=x[:5]
        assert x[5]==actors[5] and x[6]==x[38]==3 and x[53]==19 and end<x[37]
        assert x[40]==actors[0] and 0<x[8]<start<=x[9]<x[10]<end and x[10]<x[11]
        assert x[12]==1 and x[14]==89 and x[15]==val and x[7] and x[42]
        assert (x[7]!=x[42])==(i==3)
        if i==12:
         assert x[41]==actors[1] and x[43]==x[7] and x[8]<x[16]<start<=x[17]<x[18]<end and x[18]<x[19]
         assert x[20]==2 and x[22]==89 and x[23]==val
         if j>=256:overlap+=min(x[10],x[18])>max(x[9],x[17])
        else:assert not any(x[16:24]) and not (x[41] or x[43])
        if i in (2,3,18):
         assert x[50]==actors[2] and x[51]==x[42] and x[52]==79 and x[27]==4 and x[39]==val
         assert x[8]<x[24]<start and x[10]<x[25]<x[26] and x[25]!=end
         if i==3:assert x[25]<end
         if j>=256:first+=x[25]<end
        else:assert not any(x[24:29]+x[50:53]) and not x[39]
        for k in (0,1):
         m,n,vv,c=x[29+k:37:2]
         if i==12 or (not k and i in (1,3,11)):assert start<=m<n and vv==med and c==k+1
         else:assert not (m or n or vv or c)
        assert (case,work,seq)==(i,l,j) and 0<start<end
        if j>=256:v.append(end-start)
       assert len(v)==1024
       v.sort()
       rec=dict(study=label,stage=stage,boot=name,arm=a,id=i,loops=l,floor_ns=floor,min_ns=v[0],resolved=all(t//100>floor for t in v),x_first=first,overlapping_readers=overlap,
                **dict(zip(metrics,[v[math.ceil(1024*q/100)-1] for q in (50,95,99,100)])))
       book[label,stage,i,l,a,int(name[:2])]=rec
      offset+=total
   assert offset==o['rows'] and boundaries==[tuple(map(int,z)) for z in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)',log)]
  print(label,stage,len(events)*3//4,'selected boots verified',flush=True)

book={};seen=set();service=[];versions=[]
candidate=None
for label,(full,arms,ids) in targets.items():
 plan=read(root/(label+'12')/'plan.json')
 paths={a:root/'images'/Path(plan['images'][a]).relative_to(Path(plan['images'][a]).parents[2]) for a in full}
 image_hash={a:digest(p) for a,p in paths.items()}
 assert len(set(image_hash.values()))==4
 compiler,={re.search(r'LINUX_COMPILER\s+"(.+)"',p.with_name('compile.h').read_text())[1] for p in paths.values()}
 assert '~22.04.4)' in compiler
 c=read(paths[arms[-1]].with_name('candidate.json'))
 if candidate is None:candidate=c
 assert c==candidate and c['us']==32 and len(c['patches'])==24 and list(c['patches'])==(series/'series').read_text().splitlines()
 assert all(digest(series/k)==v for k,v in c['patches'].items())
 for a in arms:
  versions.append(dict(study=label,arm=a,image=plan['images'][a],sha256=image_hash[a],compiler=compiler,params=plan['params']))
 sample(label)
assert len(book)==252 and len(service)==14
save('six-boots.csv',list(book.values()))
save('six-jobs.csv',service)
save('six-images.csv',versions)
levels=[];effects=[];gates=[];gaps=[];errors=[];checks=0
def check(k,want,actual):
 global checks
 checks+=1
 if isinstance(want,(float,int)) and not isinstance(want,bool):
  good=math.isclose(float(actual),want,abs_tol=1e-12,rel_tol=1e-14)
 else:good=str(want)==str(actual)
 if not good:errors.append((k,want,actual))
for label,(full,arms,ids) in targets.items():
 ev=evidence/label
 run=root/(label+'12-stats')
 screen=root/(label+'-check-stats')
 loops=[profiles[label][2]]
 def selected(r):
  return int(r['id']) in ids and int(r['loops']) in loops and all(r[k] in arms for k in ('arm','base','test') if k in r)
 for stage,path in [('screen',screen),('run',run)]:
  ref=load(path/'boots.csv')
  if stage=='run':assert ref==load(ev/'boots.csv')
  ref=[r for r in ref if selected(r)]
  assert len(ref)==len(ids)*3*(2 if stage=='screen' else 12)
  for row in ref:
   key=(label,stage,int(row['id']),int(row['loops']),row['arm'],int(row['block']))
   for k in metrics+['min_ns','floor_ns','resolved','overlapping_readers','x_first']:
    check((key,k),book[key][k],row[k])
  checked=[r for r in load(path/'checked.csv') if selected(r)]
  if stage=='run':assert checked==[r for r in load(ev/'checked.csv') if selected(r)]
  assert len(checked)==len(ref)
  for r in checked:
   key=(label,stage,int(r['id']),int(r['loops']),r['arm'],int(r['block']))
   check((key,'valid'),True,r['valid'])
   for k in metrics+['resolved']:check((key,k),book[key][k],r['clock' if k=='resolved' else k])
 q=read(run/'qualification.json')
 qual={(r['id'],r['base'],r['test']):r for r in q['comparisons'] if selected(r)}
 for l,i in itertools.product(loops,ids):
  base=dict(study=label,id=i,loops=l)
  samples={};stable={};resolved={}
  for a in arms:
   pre=[book[label,'screen',i,l,a,b] for b in (1,2)]
   x,y=[int(r['p50']) for r in pre]
   stable[a]=abs(x-y)*100<=5*min(x,y)
   resolved[a]=all(r['resolved'] for r in pre)
   gaps.append(dict(**base,arm=a,p50_1=x,p50_2=y,gap_pct=100*abs(x-y)/min(x,y),stable=stable[a],resolved=resolved[a]))
   raw=samples[a]=[book[label,'run',i,l,a,b] for b in range(1,13)]
   levels.append(dict(**base,arm=a,boots=12,samples=12288,resolution_pass=sum(r['resolved'] for r in raw),
     **{k:(max if k=='max' else median)(int(r[k]) for r in raw) for k in metrics},median_of_max=median(int(r['max']) for r in raw)))
  for a,b in itertools.combinations(arms,2):
   failgap=''.join(t for t in (a,b) if not stable[t])
   failpre=''.join(t for t in (a,b) if not resolved[t])
   failrun=' '.join(str(j+1) for j in range(12) if any(not samples[t][j]['resolved'] for t in (a,b)))
   gate=not (failgap or failpre or failrun)
   qualification=qual[i,a,b]
   check((label,i,a,b,'formal_ready'),gate,qualification['formal_ready'])
   check((label,i,a,b,'all_pairs_pass'),gate,qualification['all_pairs_pass'])
   gates.append(dict(**base,base=a,test=b,bad_gap=failgap,bad_pre_clock=failpre,bad_run_clock=failrun,timing_pass=gate))
   for k in metrics:
    v,w=[[int(r[k]) for r in samples[t]] for t in (a,b)]
    changes=[100*(u-z)/u for u,z in zip(v,w)]
    ordered=sorted(changes)
    effects.append(dict(**base,base=a,test=b,metric=k,base_median_ns=median(v),test_median_ns=median(w),median_pct=median(changes),
      improved=sum(z>0 for z in changes),ties=changes.count(0),blocks=12,iqr_pct=median(ordered[6:])-median(ordered[:6]),
      worst_pct=min(changes),best_pct=max(changes),ratio_of_medians_pct=100*(median(v)-median(w))/median(v),each_pct=' '.join(map(str,changes)),timing_pass=gate))
 for name,rows,keys in [('levels',levels,['arm']),('paired',effects,['base','test','metric']),('gaps',gaps,['arm']),('timing',gates,['base','test'])]:
  def key(r):return (int(r['id']),int(r['loops']),*(r[k] for k in keys))
  src=[r for r in load(ev/(name+'.csv')) if selected(r)]
  idx={key(r):r for r in src}
  own=[r for r in rows if r['study']==label]
  assert len(src)==len(idx)==len(own)
  for r in own:
   v=idx[key(r)]
   for k in r.keys() & v.keys():check((label,name,key(r),k),r[k],v[k])

for name,rows in [('levels',levels),('paired',effects),('timing',gates),('gaps',gaps)]:
 save('six-'+name+'.csv',rows)
assert len(effects)==72 and len(gates)==18
p99=[r for r in effects if r['metric']=='p99']
save('six-p99.csv',p99)
summary=[f'CSV and qualification checks={checks} differences={len(errors)}',
         f'Backend L id=18 jobs in 2 precheck and 12 formal boots: {sum(r["jobs_both_stages_including_warmup"] for r in service)}']
for r in p99:
 summary.append('{study} {id} {base}->{test} P99 median reduction {median_pct:+.3f}% improved {improved}/12 IQR {iqr_pct:.3f} worst {worst_pct:+.3f}% pass {timing_pass}'.format(**r))
summary.extend(map(str,errors))
(out/'six-review.txt').write_text('\n'.join(summary)+'\n')
print('\n'.join(summary[:20]),flush=True)
assert not errors,errors[:3]
