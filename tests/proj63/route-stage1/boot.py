from pathlib import Path
import argparse,hashlib,json,subprocess,sys
p=argparse.ArgumentParser()
p.add_argument('--qemu-tools',type=Path,required=True)
p.add_argument('--qemu-lab',type=Path,required=True)
p.add_argument('--kernel',type=Path,required=True)
p.add_argument('--initrd',type=Path,required=True)
p.add_argument('--mode',choices=['trace','on','off'],required=True)
p.add_argument('--out',type=Path,required=True)
a=p.parse_args()
sys.path.insert(0,str(a.qemu_tools.resolve()))
from run import qemu_command,sha
a.out.mkdir(parents=True,exist_ok=False)
q,env,version=qemu_command(a.qemu_lab.resolve(),'tcg')
q[q.index('-smp')+1]='4,sockets=1,cores=4,threads=1'
q[q.index('-m')+1]='1536M'
q+=['-kernel',str(a.kernel.resolve()),'-initrd',str(a.initrd.resolve()),'-append',
    'console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.integration='+a.mode]
meta=dict(command=q,mode=a.mode,qemu=version,kernel_sha=sha(a.kernel),initrd_sha=sha(a.initrd))
raw=a.out/'serial.txt'
with raw.open('xb') as f:
    try:meta['exit']=subprocess.run(q,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=100).returncode
    except subprocess.TimeoutExpired:meta['exit']='watchdog'
meta['serial_sha']=sha(raw)
(a.out/'boot.json').write_text(json.dumps(meta,indent=2)+'\n')
print(meta['exit'],a.out)
