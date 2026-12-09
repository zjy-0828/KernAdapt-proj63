import csv,sys,statistics as s,math
cores=[];jobs={};rows={};checks=set()
for r in csv.reader(open(sys.argv[1])):
 if r[0]=='CORE':cores.append(int(r[4],16))
 if r[0]=='FREQ':hz=int(r[1])
 if r[0]=='JOB':
  b,v,seq,t=map(int,r[1:]);z=jobs.setdefault((b,v),[]);assert seq==len(z);z.append(t)
 if r[0]=='RUN':
  b,pos,v,w,c,h,wall,cpu,check,n1,c1,g1,h1,n2,c2,g2,h2=map(int,r[1:])
  core=lambda i:next(k for k in cores if k&(1<<i))
  assert (core(w)!=core(c))==bool(v) and core(h) not in (core(w),core(c)) and pos==(b+v)%2
  checks.add(check);rows[b,v]=[wall/hz/256*1e6,cpu/256*.1,min(n1,n2)*hz/wall,max(g1,g2)*1e6/hz,(cpu+c1+c2)/256*.1,n1*hz/wall,n2*hz/wall]
assert len(checks)==1 and len(rows)==16
for k,z in jobs.items():
 assert len(z)==256
 rows[k]+=[s.median(z)*1e6/hz,sorted(z)[253]*1e6/hz]
print('metric,sibling_median,separate_median,paired_ratio,separate_lower_pairs')
for i,name in enumerate(('mean_us','service_cpu_us','min_bg_rate','max_bg_gap_us','total_cpu_us','movable_bg_rate','fixed_bg_rate','p50_us','p99_us')):
 a=[rows[b,0][i] for b in range(8)];c=[rows[b,1][i] for b in range(8)]
 print(name,s.median(a),s.median(c),s.median(y/x for x,y in zip(a,c)),sum(y<x for x,y in zip(a,c)),sep=',')
