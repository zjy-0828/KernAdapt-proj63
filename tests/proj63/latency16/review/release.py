"""Independent 57-field replay. Reads raw boots, never imports the primary analysis."""
import argparse
import csv
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import struct

if not __debug__:
    raise SystemExit("run without -O")
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('output',type=Path)
parser.add_argument('--historical',action='store_true',help='only the two original full-coverage matrices')
options=parser.parse_args()
base=Path(__file__).resolve().parents[4]
root=base/'results/dec16'
evidence=base/'evidence/proj63/2026-12-16-latency'
series=base/'kernel/patches/latency16'
options.output.mkdir(parents=True,exist_ok=False)
os.chdir(options.output)
selected={'stress':[1,2,6,9,14,17,12,20], 'final':[1,2,6,9,14,17,12,20],
          'accept':[6,9,14,17,20]}
arms='NPFL'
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
 with open(p,'w',newline='') as f:
  w=csv.DictWriter(f,list(data[0]),lineterminator='\n');w.writeheader();w.writerows(data)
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
 ids=selected[label]
 ev=evidence/label
 hashes={k:v for v,k in (line.split() for line in (ev/'raw.sha256').read_text().splitlines())}
 previous=0;ref=None
 for stage,order in [('screen',['NPFL','LFPN']),('run',['NPLF','PFNL','FLPN','LNFP']*3)]:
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
   assert ('using polling idle threads' in log)==(label in ('stress','accept')) and ('P63JOBS ' in log)==(a=='L') and compiler in log
   assert ('P63BEGIN n={n} u={u} warm={warm} mask={mask:x} short={short} long={long} med={med} pi='.format(**cfg)+('00000' if a=='N' else '11111')) in log
   floor=floor_ns(log)
   boundaries=[];offset=0
   with (p/'rows.bin').open('rb') as f:
    for i in range(28):
     if not cfg['mask']>>i&1:continue
     for l in ([0] if i in (0,5,13,21) else [cfg['short'],cfg['long']]):
      total=256+(1024 if l else 10000)
      boundaries.append((i,l,offset+total))
      if i in ids:
       f.seek(offset*456);buf=f.read(total*456);v=[]
       for j,(case,work,seq,start,end) in enumerate(struct.iter_unpack('<5Q416x',buf)):
        assert (case,work,seq)==(i,l,j) and 0<start<end
        if j>=256:v.append(end-start)
       assert len(v)==1024
       v.sort()
       rec=dict(study=label,stage=stage,boot=name,arm=a,id=i,loops=l,floor_ns=floor,min_ns=v[0],resolved=v[0]//100>floor,
                **dict(zip(metrics,[v[math.ceil(1024*q/100)-1] for q in (50,95,99,100)])))
       book[label,stage,i,l,a,int(name[:2])]=rec
      offset+=total
   assert offset==o['rows'] and boundaries==[tuple(map(int,z)) for z in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)',log)]
  print(label,stage,len(events),'boots verified',flush=True)
profiles={'stress':(0xf1e5e4e,1600000,4800000,12000000),'final':(0xfffffff,320000,1600000,4000000)}
if not options.historical:profiles['accept']=(0x124240,1600000,4800000,12000000)
image_paths={k:Path(v) for k,v in read(root/'stress12/plan.json')['images'].items()}
image_hash={a:digest(p) for a,p in image_paths.items()}
assert len(set(image_hash.values()))==4
compiler,={re.search(r'LINUX_COMPILER\s+"(.+)"',p.with_name('compile.h').read_text())[1] for p in image_paths.values()}
f,l=[read(image_paths[a].with_name('candidate.json')) for a in 'FL']
assert f==l and len(f['patches'])==24 and list(f['patches'])==(series/'series').read_text().splitlines()
assert all(digest(series/k)==v for k,v in f['patches'].items())
book={};seen=set()
for label in profiles:sample(label)
save('boots.csv',list(book.values()))

data=load(Path('boots.csv'))
assert len(data)==sum(2*56*len(selected[label]) for label in profiles)
book={(r['study'],r['stage'],int(r['id']),int(r['loops']),r['arm'],int(r['boot'][:2])):r for r in data}
assert len(book)==len(data)
levels=[];effects=[];gates=[];gaps=[];errors=[];checks=0
def check(k,want,actual):
 global checks
 checks+=1
 if isinstance(want,(float,int)) and not isinstance(want,bool):
  good=math.isclose(float(actual),want,abs_tol=1e-12,rel_tol=1e-14)
 else:good=str(want)==str(actual)
 if not good:errors.append((k,want,actual))
for label in profiles:
 ids=selected[label]
 ev=evidence/label
 run=root/(label+'12-stats')
 screen=root/(label+'-check-stats')
 for stage,path in [('screen',screen),('run',run)]:
  ref=load(path/'boots.csv')
  if stage=='run':assert ref==load(ev/'boots.csv')
  for row in ref:
   if int(row['id']) not in ids:continue
   key=(label,stage,int(row['id']),int(row['loops']),row['arm'],int(row['block']))
   for k in metrics+['min_ns','floor_ns','resolved']:check((key,k),book[key][k],row[k])
 for name,path in [('levels',run),('paired',run),('gaps',screen),('timing',root/('independent-'+label))]:
  assert load(path/(name+'.csv'))==load(ev/(name+'.csv'))
 loops=sorted({int(r['loops']) for r in data if r['study']==label})
 for l,i in itertools.product(loops,ids):
  base=dict(study=label,id=i,loops=l)
  samples={};stable={};resolved={}
  for a in arms:
   pre=[book[label,'screen',i,l,a,b] for b in (1,2)]
   x,y=[int(r['p50']) for r in pre]
   stable[a]=abs(x-y)*100<=5*min(x,y)
   resolved[a]=all(r['resolved']=='True' for r in pre)
   gaps.append(dict(**base,arm=a,p50_1=x,p50_2=y,gap_pct=100*abs(x-y)/min(x,y),stable=stable[a],resolved=resolved[a]))
   raw=samples[a]=[book[label,'run',i,l,a,b] for b in range(1,13)]
   levels.append(dict(**base,arm=a,boots=12,samples=12288,resolution_pass=sum(r['resolved']=='True' for r in raw),
     **{k:(max if k=='max' else median)(int(r[k]) for r in raw) for k in metrics},median_of_max=median(int(r['max']) for r in raw)))
  for a,b in itertools.combinations(arms,2):
   failgap=''.join(t for t in (a,b) if not stable[t])
   failpre=''.join(t for t in (a,b) if not resolved[t])
   failrun=' '.join(str(j+1) for j in range(12) if any(samples[t][j]['resolved']=='False' for t in (a,b)))
   gate=not (failgap or failpre or failrun)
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
  src=[r for r in load(ev/(name+'.csv')) if int(r['id']) in ids]
  idx={key(r):r for r in src}
  own=[r for r in rows if r['study']==label]
  assert len(src)==len(idx)==len(own)
  for r in own:
   v=idx[key(r)]
   for k in r.keys() & v.keys():check((label,name,key(r),k),r[k],v[k])
 def times(i,l,a,fields,n):
  z=next(r for r in levels if (r['study'],r['id'],r['loops'],r['arm'])==(label,i,l,a))
  return ' / '.join(f'{z[k]/1000:.{n}f}' for k in fields)
 def delta(i,l,pair,each=False):
  z=[r for r in effects if (r['study'],r['id'],r['loops'],r['base']+r['test'])==(label,i,l,pair) and r['metric'] in ('p50','p99')]
  mark='' if z[0]['timing_pass'] else '＊'
  return ' / '.join(f"{r['median_pct']:+.2f}%"+(mark if each else '') for r in z)+('' if each else mark)
 for l in loops:
  sec=(ev/'all.md').read_text().split(f'## 每名持有者执行 {l:,} 次递推')[1].split('\n## ')[0]
  assert [line for line in sec.splitlines() if line.startswith('| ID |')]==[
   '| ID | 竞争场景 | 原生 N | 默认 F | 服务 L |',
   '| ID | 默认 F → 服务 L | 原生 N → 默认 F | 原生 N → 服务 L |']
  for i in ids:
   v=[line.split('|')[2:-1] for line in sec.splitlines() if line.startswith(f'| {i} |')]
   assert len(v)==2
   # Recompute and verify all four configurations from raw records above.
   # The public tables show Linux, the default and the opt-in service.
   for a,actual in zip('NFL',v[0][1:],strict=True):check((label,l,i,a,'all'),times(i,l,a,metrics,3),actual.strip())
   for pair,actual in zip(['FL','NF','NL'],v[1],strict=True):check((label,l,i,pair,'all'),delta(i,l,pair),actual.strip())
  path=ev/('primary.md' if l==max(loops) else 'lower.md')
  if label!='accept' and (l==max(loops) or label=='stress'):
   lines=path.read_text().splitlines()
   assert lines[0]=='| 锁类型 | 测试场景 | 原生 N 时延 | 配置 F 时延 | 相对原生降幅 |'
   for i,line in zip(ids[:6],lines[2:8],strict=True):
    expect=[times(i,l,a,['p50','p99'],2) for a in 'NF']+[delta(i,l,'NF',True)]
    for want,got in zip(expect,line.split('|')[3:-1],strict=True):check((label,l,i,path.name),want,got.strip())
for name,rows in [('levels',levels),('paired',effects),('timing',gates),('gaps',gaps)]:save(name+'.csv',rows)
Path('diff.txt').write_text(f'checks={checks} differences={len(errors)}\n'+'\n'.join(map(str,errors)))
print(checks,len(errors),errors[:3])
for label,l in dict.fromkeys((r['study'],r['loops']) for r in levels):
 part=lambda rows:[r for r in rows if (r['study'],r['loops'])==(label,l)]
 print(label,l,'stable',sum(r['stable'] for r in part(gaps)),'screen clock',sum(r['resolved'] for r in part(gaps)),'run clock',sum(r['resolution_pass'] for r in part(levels)),'pass',sum(r['timing_pass'] for r in part(gates)))
 for pair in ['NF','NL','FL']:
  print(pair,[(r['id'],round(r['median_pct'],2),r['timing_pass']) for r in part(effects) if r['base']+r['test']==pair and r['metric']=='p99'])
if errors:raise ValueError('acceptance comparison differs, see diff.txt')
