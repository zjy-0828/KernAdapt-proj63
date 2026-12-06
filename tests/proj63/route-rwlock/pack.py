"""Substitute the workload PID1 and frozen LockCoop binary in the existing boot filesystem."""
import argparse,hashlib,json,subprocess
from pathlib import Path
here=Path(__file__).resolve().parent
p=argparse.ArgumentParser()
for k in ['base-list','tool','packer','out']:p.add_argument('--'+k,type=Path,required=True)
p.add_argument('--init',type=Path,default=here/'guest-init')
a=p.parse_args()
if a.out.exists():raise SystemExit("new file required")
missing={'/bin/scx_lockcoop','/init'};rows=[];files={}
for row in a.base_list.read_text().splitlines():
    t=row.split()
    if t[0]=='file':
        if t[1] in missing:
            missing.remove(t[1]);t[2]=str(a.tool.resolve() if t[1]=='/bin/scx_lockcoop' else a.init.resolve())
        files[t[1]]=hashlib.sha256(Path(t[2]).read_bytes()).hexdigest()
    rows.append(' '.join(t))
if missing:raise ValueError(missing)
lst=Path(str(a.out)+'.list');lst.write_text('\n'.join(rows)+'\n')
with a.out.open('xb') as f:subprocess.run([str(a.packer.resolve()),'-t','0',str(lst.resolve())],check=True,stdout=f)
Path(str(a.out)+'.files.json').write_text(json.dumps(files,indent=2,sort_keys=True)+'\n')
