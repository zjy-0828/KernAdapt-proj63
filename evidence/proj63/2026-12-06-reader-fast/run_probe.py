"""Run fixed-order isolated QEMU diagnostic boots against prebuilt images."""
import argparse, hashlib, json, subprocess, sys, time, uuid
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--qemu-lab', type=Path, required=True)
p.add_argument('--initrd', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
p.add_argument('images',nargs='+',help='label=path in prespecified order')
a=p.parse_args()
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/'tests/proj63/mutex-vm'))
from run import qemu_command, sha
a.out.mkdir(parents=True,exist_ok=False)
q,env,version=qemu_command(a.qemu_lab.resolve(),'tcg')
q[q.index('-smp')+1]='6,sockets=1,cores=6,threads=1'
for index,pair in enumerate(a.images):
    label,image=pair.split('=',1); k=Path(image).resolve()
    stem=f'{index:02}-{label}'
    boot_id=uuid.uuid4().hex + '-' + stem
    cmd=['taskset','-c','12,14,16,18,20,22',*q,'-kernel',str(k),'-initrd',str(a.initrd.resolve()),'-append','console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.reader_perf=1 proj63.boot_id='+boot_id]
    raw=a.out/(stem+'.serial.txt')
    meta=dict(label=label,index=index,boot_id=boot_id,kernel_sha=sha(k),initrd_sha=sha(a.initrd),cmd=cmd,qemu=version)
    t=time.monotonic()
    with raw.open('xb') as f:
        done=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=120)
    meta.update(rc=done.returncode,wall_s=time.monotonic()-t,sha256=sha(raw))
    (a.out/(stem+'.json')).write_text(json.dumps(meta,indent=2)+'\n')
    text=raw.read_text(errors='replace')
    if done.returncode or text.count('reboot: Power down')!=1 or 'P63AP_DONE' not in text: raise RuntimeError(stem)
    print(stem,round(meta['wall_s'],2),flush=True)
