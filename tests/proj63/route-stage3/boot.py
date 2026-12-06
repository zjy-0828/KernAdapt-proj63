from pathlib import Path
from datetime import datetime,timezone
def utc():return datetime.now(timezone.utc).isoformat()
import argparse,hashlib,json,subprocess,sys
p=argparse.ArgumentParser()
p.add_argument('--qemu-tools',type=Path,required=True)
p.add_argument('--qemu-lab',type=Path,required=True)
p.add_argument('--kernel',type=Path,required=True)
p.add_argument('--initrd',type=Path,required=True)
p.add_argument('--mode',choices=['trace','on','off'],required=True)
p.add_argument('--id',required=True)
p.add_argument('--suite',choices=['functional','latency'],required=True)
p.add_argument('--mask',default='12,14,16,18,20,22')
p.add_argument('--out',type=Path,required=True)
a=p.parse_args()
sys.path.insert(0,str(a.qemu_tools.resolve()))
from run import qemu_command,sha
a.out.mkdir(parents=True,exist_ok=False)
q,env,version=qemu_command(a.qemu_lab.resolve(),'tcg')
q[q.index('-smp')+1]='6,sockets=1,cores=6,threads=1'
q[q.index('-m')+1]='1536M'
q+=['-kernel',str(a.kernel.resolve()),'-initrd',str(a.initrd.resolve()),'-append',
    'console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.integration='+a.mode]
q[-1]+=' proj63.reader_perf=1 proj63.boot_id='+a.id+' proj63.stage3_suite='+a.suite
q=['taskset','-c',a.mask]+q
meta=dict(start_utc=utc(),command=q,mode=a.mode,id=a.id,suite=a.suite,mask=a.mask,qemu=version,kernel_sha=sha(a.kernel),initrd_sha=sha(a.initrd))
raw=a.out/'serial.txt'
with raw.open('xb') as f:
    try:meta['exit']=subprocess.run(q,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=180).returncode
    except subprocess.TimeoutExpired:meta['exit']='watchdog'
meta['end_utc']=utc();meta['serial_sha']=sha(raw)
(a.out/'boot.json').write_text(json.dumps(meta,indent=2)+'\n')
print(meta['exit'],a.out)
