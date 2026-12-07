import hashlib,json,subprocess,sys
from pathlib import Path
sys.path.insert(0,'tests/proj63/mutex-vm')
from run import qemu_command,sha
from analyze import decode,CASES,CHAIN_CASES,check_case,check_chain
lab=Path.home()/'proj63-vm-stage1'
out=Path(sys.argv[1]).resolve()
ref=out.parent/'kernels/build-pi/arch/x86/boot/bzImage'
root=out.parent/'build-baseline/initramfs.cpio'
out.mkdir(exist_ok=False)
q,env,version=qemu_command(lab,'tcg')
q+=['-kernel',str(ref),'-initrd',str(root),'-append','console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr proj63.lock=native proj63.chain=1']
with (out/'serial.txt').open('xb') as f:
 r=subprocess.run(q,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=65)
t=(out/'serial.txt').read_text();rec,errs=decode(t)
assert r.returncode==0 and not errs and len(rec['start'])==1 and rec['start'][0]['chain_protocol']=='1' and rec['start'][0]['pi_config']=='1' and t.count('P63IC_ADDR')==1 and t.index('P63 complete')<t.index('P63_GUEST') and 'P63_POWEROFF' in t and 'reboot: Power down' in t
counts={}
for c in (*CASES,*CHAIN_CASES):
 ev=[e for e in rec['event'] if e['case']==c]
 diffs=(check_chain if c in CHAIN_CASES else check_case)(c,ev,True,{'mode':'native'})
 assert not diffs,diffs
 counts[c]=len(ev)
meta=dict(command=q,qemu=version,kernel_sha256=sha(ref),initrd_sha256=sha(root),serial_sha256=sha(out/'serial.txt'),exit=r.returncode,early_before_pid1=True,original_checks=counts)
(out/'boot.json').write_text(json.dumps(meta,indent=2)+'\n');print(counts)
