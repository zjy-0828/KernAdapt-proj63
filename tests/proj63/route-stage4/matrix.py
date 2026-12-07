#!/usr/bin/env python3
"""Create the frozen two-arm functional matrix, or replay entries one by one."""
from pathlib import Path
import argparse,hashlib,json,subprocess,sys
from datetime import datetime,timezone
from audit import inspect,ck,unpack_loader
here=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,v):p.write_text(json.dumps(v,indent=2,sort_keys=True)+'\n')
def plan():return [(a,m) for i,m in enumerate(('off','on','trace','both')) for a in (('off','on') if i%2==0 else ('on','off'))]
p=argparse.ArgumentParser();p.add_argument('op',choices=('freeze','run','replay'));p.add_argument('out',type=Path);p.add_argument('--kernels',type=Path);p.add_argument('--initrd',type=Path);p.add_argument('--tool',type=Path);p.add_argument('--qemu-lab',type=Path);p.add_argument('--qemu-tools',type=Path);p.add_argument('--run-id')
a=p.parse_args();out=a.out.resolve();f=out/'freeze.json'
if a.op=='freeze':
 out.mkdir(parents=True,exist_ok=False);im={}
 for arm in ('off','on'):
  b=a.kernels/('build-'+arm);im[arm]=dict(path=str((b/'arch/x86/boot/bzImage').resolve()),sha=sha(b/'arch/x86/boot/bzImage'),config=sha(b/'.config'))
 c=[dict(line.split('=',1) for line in (a.kernels/('build-'+arm)/'.config').read_text().splitlines() if line.startswith('CONFIG_')) for arm in ('off','on')]
 ck({k for k in set(c[0])|set(c[1]) if c[0].get(k)!=c[1].get(k)}=={'CONFIG_PROJ63_RWLOCK_PI'} and all(q['CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE']=='y' and q['CONFIG_PROJ63_RWSEM_PI']=='y' and q.get('CONFIG_PROJ63_RWSEM_READER_PI')!='y' for q in c),'sole typed toggle')
 dump(f,dict(run_id=a.run_id,images=im,initrd=str(a.initrd.resolve()),initrd_sha=sha(a.initrd),tool_sha=sha(a.tool),qemu_tools=str(a.qemu_tools.resolve()),qemu_lab=str(a.qemu_lab.resolve()),plan=plan(),utc=datetime.now(timezone.utc).isoformat()))
 (out/'freeze.sha256').write_text(sha(f)+'\n')
else:
 m=json.loads(f.read_text());ck(sha(f)==(out/'freeze.sha256').read_text().strip(),'plan SHA');ck(m['plan']==[list(v) for v in plan()],'matrix');seen=set();summary=[]
 for i,(arm,mode) in enumerate(plan()):
  label=f'{i+1:02d}-{arm}-{mode}';boot=out/label;uid=m['run_id']+'-'+label
  if a.op=='run':
   ck(m['images'][arm]['sha']==sha(Path(m['images'][arm]['path'])) and m['initrd_sha']==sha(Path(m['initrd'])),'artifacts')
   subprocess.run([sys.executable,str(here/'boot.py'),'--qemu-tools',m['qemu_tools'],'--qemu-lab',m['qemu_lab'],'--kernel',m['images'][arm]['path'],'--initrd',m['initrd'],'--suite','functional','--mode',mode,'--id',uid,'--out',str(boot)],check=True)
  j=json.loads((boot/'boot.json').read_text());h=sha(boot/'serial.txt');t=unpack_loader((boot/'serial.txt').read_text())
  ck(h==j['serial_sha'] and h not in seen and j['exit']==0 and j['id']==uid and j['mode']==mode and j['kernel_sha']==m['images'][arm]['sha'] and j['initrd_sha']==m['initrd_sha'],'boot identity');seen.add(h)
  for mark in [f'STAGE4_ATTACH id={uid} mode={mode} suite=functional state=enabled ops=lockcoop',f'STAGE4_AFTER id={uid} state=enabled ops=lockcoop',f'STAGE4_EXIT id={uid} ok=1 rc=0 state=disabled']:ck(t.count(mark)==1,mark)
  attached='sched_ext: BPF scheduler "lockcoop" enabled';detached='sched_ext: BPF scheduler "lockcoop" disabled'
  ck(t.count(attached)==1 and t.count(detached)==1 and t.index(attached)<t.index('STAGE4_ATTACH ')<t.index('STAGE4_AFTER ')<t.index(detached) and detached+' (unregistered from user space)' in t and t.count('EXIT: unregistered from user space')==1,'single online scheduler lifetime')
  q=j['command'];ck(q[:3]==['taskset','-c','12,14,16,18,20,22'] and q[q.index('-smp')+1]=='6,sockets=1,cores=6,threads=1' and q[q.index('-accel')+1]=='tcg' and q[q.index('-m')+1]=='1536M' and q[-1].split().count('proj63.boot_id='+uid)==1 and q[-1].split().count('proj63.integration='+mode)==1,'guest command identity')
  summary.append(dict(boot=label,**inspect(t,arm,mode)))
 dump(out/'summary.json',summary);print(len(seen),'boots')
