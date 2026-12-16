"""Independent cost accounting of the two-reader interference cases, long stage.
python3 -B reader_cost.py results/dec16/v512 results/dec16/v512-readers
Only measured rows. Timestamps are guest ns, not CPU times. all=last observed
worker endpoint minus H attempt; span also includes pre-H reader setup from
first held timestamp. No coordinator completion or service completion stamp.
Reader work overlap includes any scheduling gaps in the [start,end] windows.
"""
from pathlib import Path
import csv, json, sys, re, hashlib, itertools, struct, statistics
from collections import defaultdict
from functools import lru_cache
R=struct.Struct('<57Q')
IDS={12:(0,1),20:(0,1),24:(0,),25:(1,),26:(0,),27:(1,)}
def need(ok,what):
 if not ok:raise ValueError(what)
@lru_cache(None)
def burn(n):
 a,b,x=1664525,1013904223,1
 while n:
  if n&1:x=(x*a+b)&0xffffffff
  a,b,n=(a*a)&0xffffffff,(b*(a+1))&0xffffffff,n>>1
 return x
def read(p):return json.loads(p.read_bytes())
def rank(v,p):return sorted(v)[(len(v)*p+99)//100-1]
def export(p,rows):
 with p.open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]))
  w.writeheader()
  w.writerows(rows)
def metrics(x,live):
 a,g=x[3:5]
 l,r=x[8:16],x[16:24]
 end=max(l[2],r[2])
 overlap=max(0,min(l[2],r[2])-max(l[1],r[1]))
 m_end=max(x[31:33])
 last=max(x[37],l[3],r[3],m_end)
 row=dict(h=g-a,tail=g-end,h_finish=x[37]-a,work0=l[2]-l[1],work1=r[2]-r[1],
  overlap=overlap,overlap_pct=100*overlap/min(l[2]-l[1],r[2]-r[1]),
  start_gap=abs(l[1]-r[1]),last_work=end-a,reader_finish=max(l[3],r[3])-a,
  m_finish=m_end-a,m_minus_h=m_end-g,all=last-a,after_h=last-g,span=last-min(l[0],r[0]),
  boost0=int(l[5]==19),boost1=int(r[5]==19),any_overlap=int(overlap>0),
  m_after_h=int(m_end>g),m_last=int(m_end==last))
 for i in (0,1):
  active=i in live
  row[f'm{i}_start']=x[29+i]-a if active else None
  row[f'm{i}_finish']=x[31+i]-a if active else None
  row[f'm{i}_span']=x[31+i]-x[29+i] if active else None
 return row
def boot(p,plan,q,seen):
 meta=read(p/'identity.json')
 res=read(p/'result.json')
 arm=p.name[-1]
 img=plan['images'][arm]
 need(meta['command'][-3]==img and meta['command'][-1].endswith(' '+plan['params']) and meta['sha256'][img]==plan['sha256'][arm],p)
 buf=(p/'rows.bin').read_bytes()
 digest=hashlib.sha256(buf).hexdigest()
 need(res['ok'] and digest==res['sha256'] and digest not in seen and res['stride']==456 and res['rows']*456==len(buf)==res['bytes'],p)
 seen.add(digest)
 log=(p/'serial.log').read_text()
 begin=('P63BEGIN n={n} u={u} warm={warm} mask={mask:x} short={short} long={long} med={med} pi=').format(**q)
 pi=re.findall(re.escape(begin)+r'([01]{5})$',log,re.M)
 need(len(pi)==1 and pi[0]=={'N':'00000','O':'00000','B':'11110'}.get(arm,'11111'),p)
 actors=[tuple(map(int,t)) for t in re.findall(r'P63ACT role=(\d+) pid=(\d+) cpu=(\d+) fifo=(\d+)',log)]
 need([(i,c,f) for i,t,c,f in actors]==[(0,1,10),(1,2,10),(2,4,20),(3,1,40),(4,2,40),(5,3,80)],p)
 need(len({v[1] for v in actors})==6,p)
 jobs={int(i):int(v) for i,v in re.findall(r'P63JOBS id=(\d+) cpu=2 fifo=50 stopped=1 jobs=(\d+)',log)}
 need(len(jobs)==log.count('P63JOBS') and 'P63XM' not in log,p)
 stages=[tuple(map(int,t)) for t in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=(\d+)',log)]
 target=[i for i in IDS if q['mask'] & 1<<i]
 need(target and all((i,q['long']) in [(j,l) for j,l,n in stages] for i in target),p)
 offset=0
 objects={}
 rows=[]
 for i,l,n in stages:
  need(n-offset==q['warm']+q['n' if l else 'u'],(p,i,n))
  if i in target and l==q['long']:
   fam='sem' if i in (12,24,25) else 'typed'
   active=IDS[i]
   for seq in range(q['warm']+q['n']):
    x=R.unpack_from(buf,(offset+seq)*R.size)
    loc=(p,i,l,seq)
    a,g=x[3:5]
    need(x[:3]==(i,l,seq) and x[5]==actors[5][1] and x[6]==x[38]==3 and x[53]==19 and x[7]==x[42]==x[43]==objects.setdefault(fam,x[7])!=0 and len(set(objects.values()))==len(objects),loc)
    need(x[8]<x[16]<a<g<x[37] and not any(x[24:29]+x[50:53]) and not x[39],loc)
    for j in range(2):
     h,s,e,r,c,b,f,v=x[8+j*8:16+j*8]
     need(x[40+j]==actors[j][1] and h<a<=s<e<g and e<r and c==j+1 and f==89 and v==burn(l),loc)
     ms,me,v,c=x[29+j:37:2]
     need((a<=ms<me and v==burn(q['med']) and c==j+1) if j in active else not (ms or me or v or c),loc)
    if seq>=q['warm']:
     rows.append(dict(boot=p.name,arm=arm,id=i,seq=seq,**metrics(x,active)))
  offset=n
 need(offset==res['rows'] and len(rows)==len(target)*q['n'],p)
 return rows,jobs

def main(root,dest):
 plan=read(root/'plan.json')
 q={k:int(v,0) for k,v in re.findall(r'p63\.(\w+)=(\S+)',plan['params'])}
 names=[f'{b:02}-{a}' for b,arms in enumerate(plan['order'],1) for a in arms]
 out=[json.loads(z) for z in (root/'outcomes.jsonl').read_text().splitlines()]
 need([(x['name'],x['rc']) for x in out]==[(v,0) for v in names],root)
 allrows=[];summary=[];seen=set()
 for name in names:
  rows,jobs=boot(root/name,plan,q,seen)
  allrows.extend(rows)
  for i,g in itertools.groupby(rows,key=lambda r:r['id']):
   items=list(g)
   r=dict(boot=name,arm=name[-1],id=i,loops=q['long'],n=len(items),jobs_both_stages=jobs.get(i))
   for k in list(items[0])[4:]:
    v=[x[k] for x in items if x[k] is not None]
    if k in ('boost0','boost1','any_overlap','m_after_h','m_last'):
     r[k]=sum(v)
    else:
     for pct in (50,95,99,100):
      r[k+'_'+str(pct)]=rank(v,pct) if v else None
   summary.append(r)
 dest.mkdir(exist_ok=True)
 export(dest/'trials.csv',allrows)
 export(dest/'boots.csv',summary)
 groups=defaultdict(list)
 for r in summary:groups[r['id'],r['arm']].append(r)
 levels=[]
 for (i,arm),g in sorted(groups.items()):
  dst=dict(id=i,arm=arm)
  for k in list(g[0])[5:]:
   v=[r[k] for r in g if r[k]!=None]
   dst[k]=(sum(v) if '_' not in k or k in ('any_overlap','jobs_both_stages','m_after_h','m_last') else statistics.median(v)) if v else None
  levels.append(dst)
  print(i,arm,dst['any_overlap'],*(round(dst[k]/1000,1) for k in ('overlap_50','h_50','tail_50','m_finish_50','all_50','all_99','span_50')),dst['jobs_both_stages'])
 export(dest/'levels.csv',levels)
 pairs=[]
 for i in sorted({r['id'] for r in levels}):
  for a,b in itertools.combinations(plan['images'],2):
   for k in ['h_50','h_99','tail_50','m_finish_50','m_finish_99','all_50','all_99','span_50']:
    ps=[100*(x[k]-y[k])/x[k] for x,y in zip(groups[i,a],groups[i,b]) if x[k]]
    if ps:pairs.append(dict(id=i,base=a,test=b,metric=k,median_reduction=statistics.median(ps),better=sum(t>0 for t in ps),each=' '.join(map(str,ps))))
 export(dest/'pairs.csv',pairs)
if __name__=='__main__':main(Path(sys.argv[1]),Path(sys.argv[2]))
