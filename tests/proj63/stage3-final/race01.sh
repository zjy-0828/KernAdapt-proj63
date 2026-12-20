set -euo pipefail
cd "$F";export PYTHONDONTWRITEBYTECODE=1
while ! test -f "$J/reg.rc";do sleep 10;done
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 120 9
if ps -eo comm= |grep -E '^(qemu-system|make$|cc1)';then exit 75;fi
status(){ echo "{\"status\":\"$1\",\"time\":\"$(date -Is)\"}" > "$A/status.tmp"; mv "$A/status.tmp" "$A/资源状态.json"; }
trap 'echo $? > "$J/race01.rc"; status 空闲' EXIT
status 构建中
date -Is;git rev-parse HEAD
cd "$J/cancel01"
sha256sum --quiet -c files.sha256
for i in $(seq 2 20);do
 if ! test -d race-$i;then python3 -IB "$T/guest.py" "$PWD/bzImage" "$S/busy.cpio" "$PWD/race-$i" 4 ka_cancel=race 'KA_CANCEL END mode=race total=150' 'reacquire=150';fi
done
python3 -IB - <<'PY'
import hashlib,json,re,math
from pathlib import Path
k=hashlib.sha256(Path('bzImage').read_bytes()).hexdigest()
records=[];boots=[]
for name in ['ordered','race']+['race-'+str(i) for i in range(2,21)]:
 d=Path(name); r=json.loads((d/'result.json').read_text())
 assert r['kernel']==k and r['ok'] and r['cpus']==4 and r['exit']==0
 raw=(d/'serial.log').read_bytes()
 assert not re.search(rb'BUG:|WARNING:|Kernel panic|Oops:|FAIL',raw)
 rows=[dict(x.split('=',1) for x in line.split('KA_CANCEL ROW ')[1].split()) for line in raw.decode().splitlines() if 'KA_CANCEL ROW ' in line]
 assert len(rows)==(800 if name=='ordered' else 150)
 for i,x in enumerate(rows,1):
  assert int(x['n'])==i and x['clean']==x['reacquire']=='1' and x['final']==x['base']
  assert (x['rc']=='-4' and x['order']=='0' and int(x['response'])>0) or (x['rc']=='0' and int(x['order'])>0)
 records+=rows;boots.append((name,hashlib.sha256(raw).hexdigest()))
ns=sorted(int(x['response']) for x in records if x['rc']=='-4')
assert len(records)==3800
out=dict(kernel=k,tests=len(records),cancel=len(ns),within100ms=sum(x<=100000000 for x in ns),p99=ns[math.ceil(.99*len(ns))-1],maximum=ns[-1],boots=boots)
print(str(out)[:200])
Path('race-summary.json').write_text(json.dumps(out,indent=2))
PY
date -Is
