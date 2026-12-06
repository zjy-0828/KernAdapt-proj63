"""Small paired runtime typed-hook ablation; registered primary endpoint is solo read/write."""
import argparse,csv,gzip,hashlib,json,os,re,shutil,subprocess,uuid,sys
from datetime import datetime,timezone
from pathlib import Path
import bench as b
def records():
    # Each image/adapter comparison is adjacent; reverse arm order and every pair in block 2.
    first=[('native','off'),('native','on'),('off','on'),('off','off'),('on','off'),('on','on')]
    return [dict(arm=arm,observer=o,stem=f'{i:02d}-{j:02d}-{arm}-{o}',block=i) for i,seq in enumerate((first,first[::-1]),1) for j,(arm,o) in enumerate(seq,1)]
def new_init():
    s=(b.here/'guest-init').read_text()
    s=s.replace('id= arm=','id= arm= probe=').replace('proj63.rwlock_arm=*)', 'proj63.typed_probe=*) probe=${arg#*=};; proj63.rwlock_arm=*)')
    s=s.replace('LOCKCOOP_REPORT_READY=1 /bin/scx_lockcoop', '''case "$probe" in on) flag=--thread-rwlock-pi;; off) flag=;; *) exit 2;; esac
echo "P63RL_OBSERVER id=$id typed_probe=$probe"
LOCKCOOP_REPORT_READY=1 /bin/scx_lockcoop''').replace('--stats-only --thread-rwlock-pi','--stats-only $flag')
    return s
def freeze(a):
    base=b.manifest(a.base);out=a.out;out.mkdir(parents=True,exist_ok=False);s=out/'inputs';s.mkdir()
    for n,h in base['inputs'].items():
        if n in ('initrd','initrd-files.json'):continue
        p=s/n;p.parent.mkdir(exist_ok=True,parents=True);shutil.copyfile(a.base/'inputs'/n,p)
    guest=s/'source/guest-init-ablation';guest.write_text(new_init())
    subprocess.run([sys.executable,str(b.here/'pack.py'),'--base-list',str(a.base_list),'--tool',str(a.tool),'--packer',str(a.packer),'--out',str(s/'initrd'),'--init',str(guest)],check=True)
    # Paths in .list are local packaging details; every actual member is validated by newc decoding.
    files=b.cpio_files((s/'initrd').read_bytes());original=b.cpio_files((a.base/'inputs/initrd').read_bytes())
    b.need(set(files)==set(original) and {k for k in files if files[k]!=original[k]}=={'/init'} and files['/init']==b.sha(guest),'only PID1 changed in initramfs')
    b.write(s/'initrd-files.json',files);shutil.copyfile(b.here/'ablate.py',s/'source/ablate.py')
    m=dict(id=str(uuid.uuid4()),plan=records(),blocks=2,images=base['images'],base=b.sha(a.base/'freeze.json'),frozen=datetime.now(timezone.utc).isoformat(),mask=base['mask'],qemu_tools=base['qemu_tools'],qemu_lab=base['qemu_lab'],inputs={str(f.relative_to(s)):b.sha(f) for f in s.rglob('*') if f.is_file()},endpoints=['solo read','solo write'],contrast='runtime typed adapter on/off crossed with direct, typed spin, typed sleeping API; LockCoop core always on')
    m['run_id']=m['id'];b.write(out/'freeze.json',m);(out/'freeze.sha256').write_text(b.sha(out/'freeze.json')+'\n')
def manifest(out):
    m=json.loads((out/'freeze.json').read_text());b.need(m['plan']==records() and b.sha(out/'freeze.json')==(out/'freeze.sha256').read_text().strip(),'ablation freeze')
    for n,h in m['inputs'].items():b.need(b.sha(out/'inputs'/n)==h,'ablation input '+n)
    return m
def run(a):
    m=manifest(a.out);sys.path.insert(0,m['qemu_tools']);from run import qemu_command
    for r in m['plan']:
        uid,api,cmd=b.expected(m,r);d=a.out/r['stem'];d.mkdir();q,env,version=qemu_command(Path(m['qemu_lab']),'tcg')
        q[q.index('-smp')+1]='6,sockets=1,cores=6,threads=1';q[q.index('-m')+1]='1536M';k=a.out/'inputs'/m['images'][r['arm']]['image']/'bzImage';ir=a.out/'inputs/initrd'
        q=['taskset','-c',m['mask']]+q+['-kernel',str(k.resolve()),'-initrd',str(ir.resolve()),'-append',cmd+' proj63.typed_probe='+r['observer']]
        raw=d/'serial.txt'
        with raw.open('xb') as f:
            try:rc=subprocess.run(q,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=150).returncode
            except subprocess.TimeoutExpired:rc='watchdog'
        b.write(d/'boot.json',dict(id=uid,arm=r['arm'],observer=r['observer'],qemu=version,command=q,kernel=b.sha(k),initrd=b.sha(ir),serial=b.sha(raw),exit=rc))
        print(r['stem'],rc,flush=True);b.need(rc==0 and 'ok=1 rc=0 state=disabled' in raw.read_text(),'guest shutdown')
def replay(a):
    m=manifest(a.out);used=set();perf=b.mod(a.out/'inputs/source/stats.py','frozen_stats');results=[];data={}
    b.need({d.name for d in a.out.iterdir() if d.is_dir() and re.match(r'^\d',d.name)}=={r['stem'] for r in m['plan']},'ablation directory set')
    for r in m['plan']:
        uid,api,cmd=b.expected(m,r);arm=r['arm'];probe=r['observer'];d=a.out/r['stem'];j=json.loads((d/'boot.json').read_text());raw=(d/'serial.txt').read_bytes() if (d/'serial.txt').exists() else gzip.decompress((d/'serial.txt.gz').read_bytes());h=hashlib.sha256(raw).hexdigest();t=raw.decode();q=j['command']
        b.need(j['exit']==0 and j['id']==uid and j['arm']==arm and j['observer']==probe and h not in used and j['serial']==h and j['kernel']==m['images'][arm]['kernel'] and j['initrd']==m['inputs']['initrd'],'identity '+uid);used.add(h)
        b.need(q[:3]==['taskset','-c',m['mask']] and q[q.index('-accel')+1]=='tcg' and q[q.index('-smp')+1]=='6,sockets=1,cores=6,threads=1' and q[q.index('-m')+1]=='1536M' and q[-1]==cmd+' proj63.typed_probe='+probe,'command')
        for marker in (f'P63RL_OBSERVER id={uid} typed_probe={probe}',f'P63RL_ATTACH id={uid} arm={arm} state=enabled ops=lockcoop',f'P63RL_FEATURES api={api} rwlock_pi={int(arm=="on")} rwsem_pi=1 reader_pi=0',f'P63RL_AFTER id={uid} state=enabled ops=lockcoop',f'P63RL_EXIT id={uid} ok=1 rc=0 state=disabled','LOCKCOOP_READY attached=1','reboot: Power down'):b.need(t.count(marker)==1,'marker '+marker)
        b.need(re.findall(r'sched_ext: BPF scheduler "lockcoop" (enabled|disabled \([^\r\n]+\))',t)==['enabled','disabled (unregistered from user space)'] and t.index('P63RL_AFTER ')<t.index('disabled (unregistered from user space)') and not re.search(r'Kernel panic|BUG:|Oops:|WARNING:.*at |soft lockup|detected stalls',t,re.I),'continuous observer lifetime')
        report=re.findall(r'^THREAD_RWLOCK_PI_TOTAL (.+)$',t,re.M);b.need(len(report)==int(probe=='on'),'typed probes on/off')
        if report:
            counters=dict(re.findall(r'(\w+)=([0-9]+)',report[0]));b.need(counters.get('lost')=='0' and counters.get('failed')=='0' and (arm!='native' or all(int(v)==0 for v in counters.values())),'typed probe stats')
        p=perf.decode(t,m,r);b.need(all(x['effective_prio']==(89,84)[x['reader']] for x in p['latency_readers']),'active reader priority')
        for s in ('read','write'):
            rows=[x for x in p['solo_raw'] if x['case']==s];ops=sum(x['operations'] for x in rows);ns=sum(x['end_ns']-x['start_ns'] for x in rows)
            b.need(len(rows)==16 and ops==32768,'fixed solo work')
            v=ops*1e9/ns;data[r['block'],arm,probe,s]=v
            results.append(dict(block=r['block'],boot=r['stem'],arm=arm,observer=probe,access=s,operations=ops,ns=ns,pairs_per_second=v))
    out=a.dest or a.out/'parsed';out.mkdir(parents=True,exist_ok=True);perf.save_csv(out/'solo.csv',results)
    changes=[]
    for block in (1,2):
        for access in ('read','write'):
            for arm0,p0,arm1,p1 in [('native','off','off','off'),('off','off','on','off'),('native','off','native','on'),('off','off','off','on'),('on','off','on','on')]:
                x=data[block,arm0,p0,access];y=data[block,arm1,p1,access];changes.append(dict(block=block,access=access,from_arm=arm0,from_probe=p0,to_arm=arm1,to_probe=p1,from_pairs_s=x,to_pairs_s=y,delta_pct=100*(y/x-1)))
    perf.save_csv(out/'paired.csv',changes);print('validated',len(used),'runtime ablation boots; primary endpoint fixed solo pairs/s')
if __name__=='__main__':
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='action',required=True);f=s.add_parser('freeze')
    for n in ('base','base-list','tool','packer'):f.add_argument('--'+n,type=Path,required=True)
    r=s.add_parser('replay');r.add_argument('--dest',type=Path)
    for sub in (f,r,s.add_parser('run')):sub.add_argument('--out',type=Path,required=True)
    a=p.parse_args();globals()[a.action](a)
