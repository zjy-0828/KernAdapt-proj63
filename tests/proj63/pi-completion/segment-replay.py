"""Derive segmented CPU durations from serials and matched diagnostic controls."""
import csv,hashlib,json,re,statistics as st,sys
from pathlib import Path
root=Path(sys.argv[1])
keys=['L_reference','L_prewait','L_donation_check','L_publish','L_completion','L_unlock_verify','L_retire','L_log','H_lock','H_unlock','W_enter','W_checksum','W_notify_prep']
pairs=[(i,i+1) for i in range(8)]+[(9,10),(10,11),(12,13),(13,14),(14,15)]
out=[]
for f in sorted(root.glob('*/*.serial')):
 t=f.read_text(); arm=f.stem[-1];meta=json.loads(f.with_suffix('.json').read_text())
 assert hashlib.sha256(f.read_bytes()).hexdigest()==meta['sha'] and meta['boot'] and 'FIXTURE_DONE' in t
 m=dict(re.findall(r'(\w+)=(\d+)', next(s for s in t.splitlines() if s.startswith('FIXTURE_MODE mode=1 '))))
 row={'batch':f.parent.name,'arm':arm,**{k:round(int(m[k])/128,1) for k in ('l_ns','h_ns','w_ns','bg0_cpu','bg1_cpu','cpu_ns')}}
 raw=[]
 for line in t.splitlines():
  if line.startswith('SEG '):
   vals=list(map(int,line.split()[2:]));assert len(vals)==16
   raw.append([vals[b]-vals[a] for a,b in pairs])
 if 'probe' in f.parent.name:
  assert len(raw)==128 and all(min(r)>=0 for r in raw)
  row.update({k:round(st.mean(x[i] for x in raw),1) for i,k in enumerate(keys)})
 out.append(row)
w=csv.DictWriter(sys.stdout,fieldnames=[*out[0],*keys]);w.writeheader();w.writerows(out)
