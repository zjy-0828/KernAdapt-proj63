#!/usr/bin/env python3
"""Freeze images and settings before boot; replay all scheduled boots or fail."""
import argparse,hashlib,importlib.util,itertools,json,os,re,shutil,subprocess,sys
from pathlib import Path
from datetime import datetime, timezone
here=Path(__file__).resolve().parent
repo=here.parents[2]
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
 return h.hexdigest()
def members(cpio):
 raw=cpio.read_bytes();i=0;seen={}
 while i+110<=len(raw):
  check(raw[i:i+6] in (b'070701',b'070702'),'newc magic')
  v=[int(raw[i+6+j*8:i+14+j*8],16) for j in range(13)]
  sz,ns=v[6],v[11];z=i+110+ns;name=raw[i+110:z-1].decode();j=(z+3)&~3
  check(ns>0 and j+sz<=len(raw),'truncated newc input')
  if name=='TRAILER!!!':return seen
  check(name not in seen,'duplicate cpio member');seen[name]=hashlib.sha256(raw[j:j+sz]).hexdigest()
  i=(j+sz+3)&~3
 raise ValueError('missing newc trailer')
def dump(p,x):p.write_text(json.dumps(x,indent=2,sort_keys=True)+'\n')
def check(v,msg):
 if not v:raise ValueError(msg)
def load_module(p,n):
 s=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
arms=['native','off','on']
dirs={'native':'native','off':'writer','on':'reader'}
def plan(suite):
 seq=itertools.permutations(arms) if suite=='latency' else [arms,arms,arms]
 return [dict(stem=f'{b:02d}-{i}-{arm}',arm=arm,block=b,mode='on' if suite=='latency' else ['off','on','trace'][b-1]) for b,order in enumerate(seq,1) for i,arm in enumerate(order,1)]
def freeze(a):
 out=a.out.resolve();out.mkdir(parents=True,exist_ok=False);img=out/'inputs';img.mkdir()
 init=img/'initrd';shutil.copyfile(a.initrd,init)
 tool=img/'scx_lockcoop';shutil.copyfile(a.tool,tool)
 src=a.kernels/'source';cfg=[];images={}
 for arm in arms:
  b=a.kernels/('build-'+dirs[arm]);p=img/arm;p.mkdir()
  for name,source in [('bzImage',b/'arch/x86/boot/bzImage'),('config',b/'.config')]:shutil.copyfile(source,p/name)
  c={k:v for k,v in re.findall(r'^(CONFIG_\w+)=(.+)$',(p/'config').read_text(),re.M)};cfg.append(c)
  check(c.get('CONFIG_NR_CPUS')=='6' and c.get('CONFIG_SCHED_CLASS_EXT')=='y' and c.get('CONFIG_DEBUG_INFO_BTF')=='y' and not c.get('CONFIG_PROVE_LOCKING') and not c.get('CONFIG_LOCK_STAT'),arm+' lean config')
  check((c.get('CONFIG_PROJ63_RWSEM_PI')=='y',c.get('CONFIG_PROJ63_RWSEM_READER_PI')=='y')==(arm!='native',arm=='on'),'feature bits')
  images[arm]=dict(kernel=sha(p/'bzImage'),config=sha(p/'config'),release=(b/'include/config/kernel.release').read_text().strip())
 check(all({k for k in set(cfg[x])|set(cfg[y]) if cfg[x].get(k)!=cfg[y].get(k)}=={v} for x,y,v in [(0,1,'CONFIG_PROJ63_RWSEM_PI'),(1,2,'CONFIG_PROJ63_RWSEM_READER_PI')]),'sole config toggle')
 inputs=sorted([*src.glob('kernel/locking/proj63_rwsem_*.c'),src/'kernel/locking/proj63_reader_perf.c',src/'kernel/locking/rwsem.c',src/'kernel/locking/rwbase_rt.c',src/'include/linux/rwsem.h'])
 inp=img/'source';inp.mkdir()
 for p in inputs:shutil.copyfile(p,inp/p.name)
 bp=repo/'src/lockcoop/src/sched_ext'
 for p in sorted([*bp.glob('scx_lockcoop*.c'),*(bp/'include/scx').glob('lockcoop_*pi*.h')]):shutil.copyfile(p,inp/p.name)
 for p in (here/'guest-init',here/'boot.py',here/'bounded_workers.py',here/'prepare-fixtures.py',here.parent/'auto-reader-perf-vm/stats.py'):shutil.copyfile(p,inp/p.name)
 m=dict(version=1,suite=a.suite,run_id=a.id,plan=plan(a.suite),blocks=6 if a.suite=='latency' else 3,images=images,
  initrd_sha256=sha(init),scheduler_sha256=sha(tool),source_inputs={p.name:sha(p) for p in inp.iterdir()},
  qemu_tools=str(a.qemu_tools.resolve()),qemu_lab=str(a.qemu_lab.resolve()),mask='12,14,16,18,20,22',
  topology=subprocess.check_output(['lscpu','-p=CPU,CORE,SOCKET,NODE']).decode(),
  frozen_utc=datetime.now(timezone.utc).isoformat(),protocol=load_module(here.parent/'auto-reader-perf-vm/stats.py','perf').PROTOCOL,
  scope='ordinary rwsem, three lean 6.18 images, same LockCoop; functional and timing boots separate; each six-permutation arm position appears twice for timed runs')
 f=out/'freeze.json';dump(f,m);(out/'freeze.sha256').write_text(sha(f)+'\n');print('frozen',sha(f),m['frozen_utc'],flush=True)
def manifest(out):
 f=out/'freeze.json';check(sha(f)==(out/'freeze.sha256').read_text().strip(),'freeze changed');m=json.loads(f.read_text());check(m['plan']==plan(m['suite']) and m['blocks']==(6 if m['suite']=='latency' else 3),'incomplete or changed plan')
 for a,j in m['images'].items():
  for name,key in [('bzImage','kernel'),('config','config')]:check(sha(out/'inputs'/a/name)==j[key],name)
 check(sha(out/'inputs/initrd')==m['initrd_sha256'] and sha(out/'inputs/scx_lockcoop')==m['scheduler_sha256'],'common root and tool')
 check(all(sha(out/'inputs/source'/n)==h for n,h in m['source_inputs'].items()),'actual source inputs')
 cp=members(out/'inputs/initrd');check(cp.get('bin/scx_lockcoop')==m['scheduler_sha256'] and cp.get('init')==m['source_inputs']['guest-init'],'actual embedded scheduler and PID1')
 return m
def run(a):
 out=a.out.resolve();m=manifest(out);failures=[]
 for r in m['plan']:
  boot=out/r['stem'];check(not boot.exists(),'boot output exists '+r['stem'])
  q=[sys.executable,str(here/'boot.py'),'--qemu-tools',m['qemu_tools'],'--qemu-lab',m['qemu_lab'],'--mask',m['mask'],'--kernel',str(out/'inputs'/r['arm']/'bzImage'),'--initrd',str(out/'inputs/initrd'),'--mode',r['mode'],'--suite',m['suite'],'--id',m['run_id']+'-'+r['stem'],'--out',str(boot)]
  res=subprocess.run(q);meta=json.loads((boot/'boot.json').read_text()) if (boot/'boot.json').exists() else {};txt=(boot/'serial.txt').read_text(errors='replace') if (boot/'serial.txt').exists() else ''
  uid=m['run_id']+'-'+r['stem']
  ok=res.returncode==0 and meta.get('exit')==0 and f'STAGE3_AFTER id={uid} state=enabled ops=lockcoop' in txt and f'STAGE3_EXIT id={uid} ok=1 rc=0 state=disabled' in txt and 'disabled (runnable task stall)' not in txt
  if not ok:failures.append(r['stem']);print('INVALID',r['stem'],flush=True)
 check(not failures,'failed planned boots '+','.join(failures))
def replay(a):
 out=a.out.resolve();m=manifest(out);data=[];used=set()
 perf=load_module(here.parent/'auto-reader-perf-vm/stats.py','perf')
 if m['suite']=='functional':audit=load_module(here/'audit.py','audit')
 for r in m['plan']:
  p=out/r['stem'];j=json.loads((p/'boot.json').read_text());raw=p/'serial.txt';h=sha(raw);uid=m['run_id']+'-'+r['stem']
  check(j['exit']==0 and j['serial_sha']==h and h not in used and j['id']==uid and j['mode']==r['mode'] and j['suite']==m['suite'] and j['mask']==m['mask'],'boot identity');used.add(h)
  q=j['command'];check(q[:3]==['taskset','-c',m['mask']] and q[q.index('-smp')+1]=='6,sockets=1,cores=6,threads=1' and q[q.index('-accel')+1]=='tcg' and q[q.index('-m')+1]=='1536M' and q[-1].split().count('proj63.boot_id='+uid)==1 and q[-1].split().count('proj63.integration='+r['mode'])==1 and q[-1].split().count('proj63.stage3_suite='+m['suite'])==1,'actual QEMU command')
  check(j['kernel_sha']==m['images'][r['arm']]['kernel'] and j['initrd_sha']==m['initrd_sha256'],'boot input')
  t=raw.read_text(errors='strict')
  for mark in [f"STAGE3_ATTACH id={uid} mode={r['mode']} suite={m['suite']} state=enabled ops=lockcoop",f"STAGE3_AFTER id={uid} state=enabled ops=lockcoop",f"STAGE3_EXIT id={uid} ok=1 rc=0 state=disabled",'STAGE3_POWEROFF','reboot: Power down']:check(t.count(mark)==1,mark)
  check(not re.search(r'Kernel panic|BUG:|Oops:|WARNING:.*at |soft lockup|detected stalls|disabled \(runnable task stall\)',t,re.I),'guest fault')
  trace_on='sched_ext: BPF scheduler "lockcoop" enabled'
  trace_off='sched_ext: BPF scheduler "lockcoop" disabled'
  before=f"STAGE3_ATTACH id={uid}";after=f"STAGE3_AFTER id={uid}"
  check(t.count(trace_on)==1 and t.count(trace_off)==1 and t.index(trace_on)<t.index(before)<t.index(after)<t.index(trace_off) and trace_off+' (unregistered from user space)' in t and t.count('EXIT: unregistered from user space')==1,'single uninterrupted scheduler lifetime')
  if m['suite']=='latency':
   check('RWSEM_PI ns=' not in t and t.count('RWSEM_PI_TOTAL ')==1,'runtime on, ring recording off')
   data.append((r,perf.decode(t,m,r)))
  else:data.append(dict(boot=r['stem'],**audit.inspect(t,r['arm'],r['mode'])))
 if m['suite']=='latency':
  target=out/'parsed';target.mkdir(exist_ok=True);perf.summarize(target,data,m)
 else:dump(out/'functional.json',data)
 print('replayed',len(used),m['suite'])
p=argparse.ArgumentParser();subs=p.add_subparsers(dest='action',required=True)
f=subs.add_parser('freeze');f.add_argument('--suite',choices=['functional','latency'],required=True);f.add_argument('--id',required=True)
for k in ['kernels','initrd','tool','qemu-tools','qemu-lab']:f.add_argument('--'+k,type=Path,required=True)
for sub in (f,subs.add_parser('run'),subs.add_parser('replay')):sub.add_argument('--out',type=Path,required=True)
a=p.parse_args();globals()[a.action](a)
