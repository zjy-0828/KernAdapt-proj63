set -euo pipefail
cd "$F";export PYTHONDONTWRITEBYTECODE=1
while ! test -f "$J/race01.rc";do sleep 10;done
exec 9>>"$HOME/.cache/kernadapt-proj63/host-heavy.lock"
flock -w 120 9
if ps -eo comm= |grep -E '^(qemu-system|make$|cc1)';then exit 75;fi
status(){ echo "{\"status\":\"$1\",\"time\":\"$(date -Is)\"}" > "$A/status.tmp"; mv "$A/status.tmp" "$A/资源状态.json"; }
trap 'echo $? > "$J/v501.rc"; status 空闲' EXIT
status 构建中
date -Is;git rev-parse HEAD
mkdir -p "$J/qv5"
for spec in B:11110 on:11111; do
 arm=${spec%:*}
 if ! test -e "$J/qv5/$arm/built"; then
  KA_RUN="$J/qv5/$arm" KA_LEGACY=$arm bash "$T/stage.sh" "${spec#*:}" 11
 fi
 (cd "$J/qv5/$arm";sha256sum --quiet -c files.sha256;cmp rwsem.c "$J/joint/rwsem.c")
done
python3 -IB - "$S" "$T" "$J/qv5" <<'PY'
from pathlib import Path
import sys,json
s,t,d=map(Path,sys.argv[1:])
sys.path.insert(0,str(t))
from legacy import verify,sequence,v5
from guest import boot,digest
v5.verify_identity()
rd=s/'legacy01/framed/v5.cpio'
assert digest(rd)=='fb2784805d1201a48a699e78be68460fccb96840862b7ee1b0928e83bd5815ef'
rows=[]
for mode,i,g,n,params,tags in sequence():
 if mode!='v5' or g=='A':continue
 out=d/f'{mode}-{i:02}-{g}'
 bz=d/g/'bzImage'
 if not out.exists():boot(out,bz,rd,n,params,tags,120)
 rows.append(verify(out,bz,rd,n,params,tags,mode,g))
assert len(rows)==4
(d/'result-v5.json').write_text(json.dumps(rows,indent=2))
PY
date -Is
