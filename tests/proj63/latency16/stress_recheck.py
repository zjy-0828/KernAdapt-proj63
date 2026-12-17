"""Offline full stress12 coverage. Keep every completed boot incl mixed periods.
Wall dates only classify whole boots. The guest times are never joined to an
individual power event. A 'post' label denotes time after the known event,
not confirmation of continued AC. Baseline = blocks 1..9 per arm/case/load.
"""
import csv,sys,hashlib,json,os,struct,re,datetime,time
from statistics import median
import itertools, tempfile
from pathlib import Path
assert sys.flags.optimize==0
repo=next(p for p in Path(__file__).resolve().parents if (p/'results/dec16/stress12/plan.json').exists())
dest=Path(tempfile.mkdtemp(prefix='stress-host-review-',dir=repo/'results/dec16'))
os.chdir(dest)
root=Path('../stress12')
def read(p):return json.loads(p.read_bytes())
def write(p,rows):
 with open(p+'.csv','w') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]))
  w.writeheader();w.writerows(rows)
def epoch(t):return datetime.datetime.fromisoformat(re.sub(r'(\.\d{6})\d+',r'\1',t)).timestamp()
def clock(v):return datetime.datetime.fromtimestamp(v,datetime.timezone(datetime.timedelta(hours=8))).isoformat()
ev=read(Path('../../../evidence/proj63/2026-12-16-latency/stress/power-through.json'))
times=[(epoch(e['local']),e['ac_online']) for e in ev['events'] if e['id']==105]
assert len(times)==2
down=next(t for t,b in times if not b)
up=next(t for t,b in times if b and t>down)
coverage=epoch(ev['through'])
plan=read(root/'plan.json')
boots=[f'{j:02}-{a}' for j,s in enumerate(plan['order'],1) for a in s]
outcomes=list(map(json.loads,(root/'outcomes.jsonl').read_text().splitlines()))
assert len(outcomes)==len(boots)==48
assert [(x['name'],x['rc']) for x in outcomes]==[(b,0) for b in boots[:len(outcomes)]]
rows=[];summary=[];prev=plan['prepared_mono_ns']
ids=[i for i in range(28) if (1<<i)&0xf1e5e4e]
R=struct.Struct('<5Q24x4Q32x4Q32x5Q16x2Q32x1Q152x')
assert R.size==456
for o in outcomes:
 name=o['name']
 p=root/name; arm=name[-1];block=int(name[:2])
 m=read(p/'identity.json');r=read(p/'result.json')
 assert prev<m['start_mono_ns']<r['end_mono_ns']<=o['end_mono_ns'] and m['host_boot']==plan['host_boot']
 prev=o['end_mono_ns']
 im=plan['images'][arm]
 assert r['ok'] and m['sha256'][im]==plan['sha256'][arm] and m['command'][-1].endswith(plan['params'])
 start=m['start_ns']/1e9;end=r['end_ns']/1e9
 assert end<=coverage
 period='before' if end<down else 'loss' if start<down else 'between' if end<up else 'restore' if start<up else 'post'
 log=(p/'serial.log').read_text()
 stages=[tuple(map(int,v)) for v in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)',log)]
 assert [(i,l) for i,l,n in stages]==[(i,l) for i in ids for l in (1600000,4800000)]
 F=max(int(x) for x in re.findall(r'P63CLOCK .*?max=(\d+)',log))
 b=dict(boot=name,arm=arm,block=block,period=period,within_log=int(end<=coverage),start=clock(start),end=clock(end),
   duration_mono_s=(r['end_mono_ns']-m['start_mono_ns'])/1e9,elapsed_wall_s=end-start,F=F)
 h=hashlib.sha256();st=[]
 with open(p/'rows.bin','rb') as f:
  for i,l,n in stages:
   data=f.read(1280*456);h.update(data)
   assert f.tell()==n*456
   vals=dict(H=[],last=[],work0=[],tail=[],all=[],m=[],x=[])
   for j,x in enumerate(R.iter_unpack(data)):
    assert x[:3]==(i,l,j)
    a,g=x[3:5];held,s,e,rel=x[5:9];_,s1,e1,rel1=x[9:13];xt,xg,xd=x[13:16];me=max(x[18:20]);hd=x[20]
    assert held<a<=s<e<g<hd and e<rel
    if j<256:continue
    for k,y in zip(vals,(g-a,max(e,e1)-a,e-s,g-max(e,e1),max(rel,rel1,xd,me,hd)-a,max(0,me-a),xg-xt)):
     vals[k].append(y)
   z=dict(id=i,loops=l)
   for k,v in vals.items():
    assert len(v)==1024
    v.sort()
    for fkey,index in [('min',0),('50',511),('95',972),('99',1013),('max',1023)]:z[k+fkey]=v[index]
   st.append(z)
 assert h.hexdigest()==r['sha256'] and (p/'rows.bin').stat().st_size==r['bytes']
 for y in st:rows.append(dict(**b,**y,clock_ok=int(y['Hmin']//100>F)))
 summary.append(b)
for y in rows:
 base=[z for z in rows if z['arm']==y['arm'] and z['id']==y['id'] and z['loops']==y['loops'] and z['block']<=9]
 assert len(base)==9 and all(x['period']=='before' for x in base)
 for k in ['H50','H99','all50','last50','work050','m50','x50']:
  normal=median(z[k] for z in base)
  y[k+'_vs_first9_pct']=100*(y[k]/normal-1) if normal else None
for b in summary:
 for l in [1600000,4800000]:
  take=[x for x in rows if x['boot']==b['boot'] and x['loops']==l]
  for k in ['H50','H99','all50','work050']:
   b[f'{k}_{l}']=median(x[k+'_vs_first9_pct'] for x in take)
 if b['block']>=10:
  print(b['boot'],b['period'],b['within_log'],*(round(b[k],2) for k in ('duration_mono_s','H50_1600000','H50_4800000','all50_1600000','all50_4800000')))
write('ac_stages',rows);write('ac_boots',summary)
print(len(rows),'stages. Mixed periods retained. Post labels reflect date, not inferred power status.')


# Cross-check the published table against all cold boots and the clock floor.
e=Path('../../../evidence/proj63/2026-12-16-latency/stress')
def load(path):return list(csv.DictReader(path.open()))
boots={(x['boot'],x['id'],x['loops']):x for x in load(Path('ac_stages.csv'))}
assert len(boots)==1632
for x in load(e/'checked.csv'):
 r=boots[x['boot'],x['id'],x['loops']]
 assert all(int(x[a])==int(r[b]) for a,b in [('p50','H50'),('p95','H95'),('p99','H99'),('max','Hmax'),('F','F')])
 assert x['clock']==str(bool(int(r['clock_ok']))) and x['valid']=='True'
pre={}
for p in sorted(Path('../stress-check').glob('??-?')):
 blob=(p/'rows.bin').read_bytes()
 assert hashlib.sha256(blob).hexdigest()==json.loads((p/'result.json').read_bytes())['sha256']
 delta=[int(z) for s in re.findall(r'P63D \d+ \d+ \d+ ([\d,]+)',(p/'serial.log').read_text()) for z in s.split(',')]
 assert len(delta)==6144 and min(delta)>0
 F=max(delta)
 r=list(struct.iter_unpack('<5Q416x',blob))
 for j in range(0,len(r),1280):
  group=r[j+256:j+1280];i,l=group[0][:2]
  assert all(x[:3]==(i,l,k+256) for k,x in enumerate(group))
  w=sorted(x[4]-x[3] for x in group)
  pre[p.name,str(i),str(l)]=(w[511],min(w)//100>F)
assert len(pre)==272
checks={}
for x in load(e/'gaps.csv'):
 a,i,l=x['arm'],x['id'],x['loops']
 first,last=[pre[j+a,i,l] for j in ('01-','02-')]
 gap=100*abs(first[0]-last[0])/min(first[0],last[0])
 assert (first[0],last[0],gap)==(int(x['p50_1']),int(x['p50_2']),float(x['gap_pct']))
 checks[a,i,l]=(gap<=5,first[1] and last[1])
 assert x['valid']=='True' and x['stable']==str(checks[a,i,l][0]) and x['resolved']==str(checks[a,i,l][1])
gates={}
for x in load(e/'timing.csv'):
 a,b,i,l=x['base'],x['test'],x['id'],x['loops']
 gap,pre_bad=[''.join(t for t in (a,b) if not checks[t,i,l][k]) for k in (0,1)]
 failures=[j for j in range(1,13) if any(boots[f'{j:02}-{t}',i,l]['clock_ok']=='0' for t in (a,b))]
 gates[a,b,i,l]=not(gap or pre_bad or failures)
 assert (gap,pre_bad,failures,str(gates[a,b,i,l]))==(x['bad_gap'],x['bad_pre_clock'],list(map(int,x['bad_run_clock'].split())),x['timing_pass'])
effects={}
for x in load(e/'paired.csv'):
 a,b,i,l,m=[x[k] for k in ('base','test','id','loops','metric')]
 A,B=[[int(boots[f'{j:02}-{c}',i,l]['H'+m.lstrip('p')]) for j in range(1,13)] for c in (a,b)]
 d=[100*(u-v)/u for u,v in zip(A,B)]
 assert d==list(map(float,x['each_pct'].split())) and median(d)==float(x['median_pct'])
 effects[a,b,i,l,m]=median(d)
# Keep the complete historical matrix under audit even though the reader-facing
# report only displays N, F and L. Compare all four levels and all six pairs.
levels={}
for x in load(e/'levels.csv'):
 i,l,c=x['id'],x['loops'],x['arm']
 group=[boots[f'{j:02}-{c}',i,l] for j in range(1,13)]
 values=[(max if k=='Hmax' else median)(int(t[k]) for t in group) for k in ('H50','H95','H99','Hmax')]
 assert values==[float(x[m]) for m in ('p50','p95','p99','max')]
 assert (i,l,c) not in levels
 levels[i,l,c]=' / '.join(f'{v/1000:.3f}' for v in values)
assert len(gates)==204 and len(effects)==816 and len(levels)==136
assert all((a,b,i,l,m) in effects for a,b,i,l in gates for m in ('p50','p95','p99','max'))
assert len(levels)+len(gates)==340
print('Evidence matches',len(pre),len(boots),len(gates),len(effects),len(levels)+len(gates))
shown={'原生 N':'N','默认 F':'F','服务 L':'L'}
checked=set()
loads=set()
for line in (e/'all.md').read_text().splitlines():
 if line.startswith('## 每名'):l=re.search(r'[\d,]+',line)[0].replace(',','')
 if line.startswith('| ID |'):cols=[x.strip() for x in line.split('|')[2:-1]]
 if re.match(r'^\| \d+ ',line):
  i=line.split('|')[1].strip()
  vals=[v.strip() for v in line.split('|')[2:-1]]
  loads.add(l)
  if '→' in cols[0]:
   assert cols==['默认 F → 服务 L','原生 N → 默认 F','原生 N → 服务 L']
   for c,v in zip(cols,vals,strict=True):
    a,b=[shown[s] for s in c.split(' → ')]
    assert v==' / '.join(f'{effects[a,b,i,l,m]:+.2f}%' for m in ['p50','p99'])+('' if gates[a,b,i,l] else '＊')
    assert (i,l,a+b) not in checked
    checked.add((i,l,a+b))
  else:
   assert cols==['竞争场景',*shown]
   for c,v in zip(cols[1:],vals[1:],strict=True):
    assert v==levels[i,l,shown[c]]
    assert (i,l,shown[c]) not in checked
    checked.add((i,l,shown[c]))
assert loads=={'1600000','4800000'}
assert checked=={(str(i),l,c) for i in ids for l in loads for c in ('N','F','L','FL','NF','NL')}
print('Published cells verified:',len(checked))
for l in ['1600000','4800000']:
 print(l,sum(y for k,y in gates.items() if k[3]==l),sum(1 for k,x in boots.items() if k[2]==l and x['clock_ok']=='0'))
