"""Read-only by default. Explicitly launch one new KVM normal-release demo; never replay."""
import argparse,fcntl,stat
from pathlib import Path
import hashlib,json,os,re,select,selectors,signal,socket,subprocess,sys,time,uuid
from datetime import datetime,timezone
if not __debug__:
    raise SystemExit("optimized Python would disable required gates")
R=Path(__file__).resolve().parents[3]
parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
mode=parser.add_mutually_exclusive_group()
mode.add_argument('--preflight',action='store_true',help='only read and hash inputs (default)')
mode.add_argument('--live',action='store_true',help='one new guest; no fallback, no retry')
parser.add_argument('--out',metavar='NAME',help='new direct child of .dot-lab/native-parity-LP2-chain-release-01')
parser.add_argument('--lab', type=Path, default=R/'.dot-lab',
                    help='lab directory containing the pinned chain and initrd inputs')
parser.add_argument('--qemu-root', type=Path, default=Path.home()/'proj63-runtime/qemu/usr',
                    help='verified QEMU prefix containing bin, lib and share')
args=parser.parse_args()
if args.live != (args.out is not None):
    parser.error('only --live requires and allows --out NAME')
def require(ok,reason):
    if not ok: raise SystemExit('STOP (no replay): '+reason)
require(sys.platform=='linux','Linux KVM required')
require(not args.live or 'microsoft-standard-wsl2' in os.uname().release.lower(), 'live is scoped to the reviewed WSL2 environment')
F=args.lab.expanduser().absolute()/'native-parity-LP2-chain-release-01'
B=F/'obj'
T=args.qemu_root.expanduser().absolute()
q=T/'bin/qemu-system-x86_64'
bios=T/'share/seabios/bios-256k.bin'
files={'kernel':B/'arch/x86/boot/bzImage','initrd':F.parent/'native-parity-U02/init.cpio','config':B/'.config','fixture':B/'kernel/locking/proj63_fixture.o','qemu':q,'bios':bios}
def sha(path):
    with path.open('rb') as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(2**20),b''):h.update(block)
        return h.hexdigest()
pin=F/'reviewed-inputs.json'
manifest=F/'image.sha256'
checkfile=R/'tests/proj63/mutex-vm/chain_checks.py'
driver=R/'tests/proj63/integration/live-chain-release.py'
PIN='281875e1674b13670324d517a9d0e4c03cdd50d45da4c459a483d9e3ac242de6'
MANIFEST='27e95f3c4b608b418fbf4abbefd0e28862aa909e406a9340215d11b2db432844'
CHECKER='5a7b6cf9d5adf0a047c5e9fe05356a4db716cad2109bfb4f884620de4b0fa728'
def regular(path):
    if path.resolve(strict=True)!=path or not path.is_file():
        raise ValueError('missing or linked input: '+str(path))
    return path
def check_inputs():
    if not os.access('/dev/kvm',os.R_OK|os.W_OK) or not stat.S_ISCHR(os.stat('/dev/kvm').st_mode):
        raise ValueError('non-root KVM access unavailable')
    if not os.access(q,os.X_OK) or not all((T/d).is_dir() for d in ('share/qemu','lib/x86_64-linux-gnu')):
        raise ValueError('local QEMU runtime unavailable')
    if re.search(r'clock skew|modification time.*in the future',regular(F/'link.log').read_text(),re.I):
        raise ValueError('invalid build clock')
    # The hard-pinned JSON binds exactly kernel/initrd/config/fixture/QEMU/BIOS.
    data=regular(pin).read_bytes()
    listing=regular(manifest).read_bytes()
    if hashlib.sha256(data).hexdigest()!=PIN or hashlib.sha256(listing).hexdigest()!=MANIFEST:
        raise ValueError('independent pin or manifest changed')
    if sha(regular(checkfile))!=CHECKER:
        raise ValueError('stock checker changed')
    inputs={k:sha(regular(v)) for k,v in files.items()}
    if json.loads(data)!={'ON':{'inputs':inputs,'manifest':MANIFEST}}:
        raise ValueError('six input identities do not match reviewed pins')
    for line in listing.decode('ascii').splitlines():
        digest,name=line.split('  ',1)
        file=regular(F/name)
        if F not in file.parents or sha(file)!=digest:raise ValueError('manifest mismatch: '+name)
    return inputs
def idle():
    for comm in Path('/proc').glob('[0-9]*/comm'):
        try:name=comm.read_bytes().strip()
        except (FileNotFoundError,ProcessLookupError):continue
        if re.match(rb'^(qemu-system|qemu-kvm|cc1|clang|make$|gmake$|ld$|ld\.bfd$|ld\.lld$|ninja$)',name):
            raise ValueError('another VM or build is running')
require(os.geteuid()==os.getuid()!=0,'unprivileged Linux user required')
require(Path(__file__).absolute()==driver and driver.resolve()==driver,'unexpected driver path')
driver_hash=sha(regular(driver))
DIR=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
try:
    if args.live:
        regular(pin)  # reject a linked lab before opening any output directory
        name=Path(args.out).name
        D=F/name
        require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}',name) and
                name not in ('run-ON','run-OFF','src','obj','frozen-on-plan') and
                args.out==name and not os.path.lexists(D),
                'use one fresh directory directly under '+str(F))
        # Existing shared directory lock; held until exit, including raw evidence writes.
        labfd=os.open(F.parent,DIR)
        fcntl.flock(labfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        rootfd=os.open(F.name,DIR,dir_fd=labfd)
        require(os.path.samestat(os.fstat(rootfd),F.stat()),'artifact root changed')
    inputs=check_inputs()
    if not args.live:
        print('PREFLIGHT ONLY | 6 pins + manifest + stock checker verified | KVM access only; no boot, no replay, no job reservation')
        raise SystemExit(0)
    idle()
    nonce=str(uuid.uuid4())
    require(nonce not in ('474c6fd7-4775-4675-a876-0b8630f3dda1','c51f96f1-c5fd-4dc0-bbbb-0b81891901f9'),'UUID collision')
    os.umask(0o077)
    os.mkdir(name,0o700,dir_fd=rootfd)
    outfd=os.open(name,DIR,dir_fd=rootfd)
    require(os.path.samestat(os.fstat(outfd),D.stat()),'output directory changed')
except (ValueError,OSError) as exc:
    raise SystemExit('STOP (no replay): '+str(exc))
def save(name,blob):
    flags=os.O_WRONLY|os.O_EXCL|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW
    with os.fdopen(os.open(name,flags,0o400,dir_fd=outfd),'wb') as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    digest=hashlib.sha256(blob).hexdigest()
    with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=outfd),'rb') as f:
        if hashlib.sha256(f.read()).hexdigest()!=digest:raise ValueError('write verification: '+name)
    return digest
def record(name,obj):
    return save(name,(json.dumps(obj,indent=2,sort_keys=True)+'\n').encode('ascii'))
plan={'mode':'LIVE ONLY','case':'chain_release','nonce':nonce,'no_retry':True,'arm':'ON',
      'inputs':inputs,'manifest':MANIFEST,'pins':PIN,'checker':CHECKER,'driver':driver_hash,
      'logical_events':20,'ns':'ordinal','formal_timing_eligible':False,'measurements':0}
plan_hash=record('frozen-live-plan.json',plan)
cmdline=f'console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic clocksource=kvm-clock proj63.chain_release=1 -- p63lease={nonce}'
assert cmdline.count('clocksource=kvm-clock proj63.chain_release=1')==1 and 'proj63.rpf_profile=' not in cmdline
ser,child=socket.socketpair()
argv=[str(q),'-L',str(T/'share/qemu'),'-bios',str(bios),'-machine','q35,accel=kvm','-cpu','host','-S','-smp','2,sockets=1,cores=2,threads=1','-m','512','-nodefaults','-no-user-config','-nic','none','-display','none','-monitor','none','-parallel','none','-qmp','stdio','-chardev',f'socket,id=serial,fd={child.fileno()}','-serial','chardev:serial','-no-reboot','-uuid',nonce,'-kernel',str(files['kernel']),'-initrd',str(files['initrd']),'-append',cmdline]
env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C','TZ':'UTC','LD_LIBRARY_PATH':str(T/'lib/x86_64-linux-gnu')}
initial={'scope':'ordinary mutex two-lock PI normal release only; logical sequence, no timing or LP2 hit inference','nonce':nonce,'argv':argv,'inputs':inputs,'manifest':sha(manifest),'utc':datetime.now(timezone.utc).isoformat()}
initial.update(mode='LIVE ONLY',plan_sha256=plan_hash)
launch_hash=record('launch.json',initial)
os.fsync(outfd)
os.fsync(rootfd)
print('LIVE ONLY | one ordinary mutex chain_release |',nonce,'|',D,flush=True)
start=time.monotonic()
deadline=start+10
p=None
sel=selectors.DefaultSelector()
caps={'qmp':65536,'serial':262144,'stderr':65536}
raw={k:bytearray() for k in caps}; pending=bytearray(); tx=bytearray(); qmp_events=[]; chain_events=[]; replies={}; outstanding=None; cont_sent=False
def unique(rows):
    m={}
    for k,v in rows:
        if k in m:raise ValueError('duplicate QMP key')
        m[k]=v
    return m
def check_stop():
    if stop_signal:
        raise InterruptedError('local stop requested, signal '+str(stop_signal))

def pump():
    check_stop()
    t=deadline-time.monotonic()
    if t<=0: raise TimeoutError('outer deadline')
    for key,_ in sel.select(t):
        check_stop()
        data=os.read(key.fd,4096)
        side=key.data
        if not data:sel.unregister(key.fileobj);continue
        raw[side].extend(data)
        if len(raw[side])>caps[side]:raise ValueError('capture cap '+side)
        if side=='qmp':
            pending.extend(data)
            while b'\n' in pending:
                i=pending.index(10)
                if i>8192:raise ValueError('QMP frame cap')
                row=json.loads(bytes(pending[:i]).decode('ascii'),object_pairs_hook=unique);del pending[:i+1]
                if 'event' in row:
                    expected_event='RESUME' if not qmp_events else 'SHUTDOWN'
                    if not cont_sent or len(qmp_events)>=2 or row.get('event')!=expected_event:
                        raise ValueError('unexpected QMP lifecycle')
                    qmp_events.append(row)
                elif set(row)=={'QMP'} and 'greeting' not in replies:
                    g=row['QMP']
                    if set(g)!={'version','capabilities'} or not isinstance(g['capabilities'],list):
                        raise ValueError('QMP greeting shape')
                    v=g['version']['qemu']
                    if set(v)!={'major','minor','micro'} or not all(type(x) is int for x in v.values()):
                        raise ValueError('QMP version shape')
                    replies['greeting']=row
                elif outstanding is not None and row.get('id')==outstanding and outstanding not in replies and set(row)=={'id','return'}:replies[outstanding]=row
                else:raise ValueError('unexpected QMP record')
def req(cmd):
    global outstanding,cont_sent
    check_stop()
    assert outstanding is None
    ident=nonce+":"+cmd
    outstanding=ident
    data=json.dumps({'execute':cmd,'id':ident}).encode('ascii')+b'\n'
    fd=p.stdin.fileno(); os.set_blocking(fd,False)
    off=0
    while off<len(data):
        remaining=deadline-time.monotonic()
        if remaining<=0 or not select.select([],[fd],[],remaining)[1]:
            raise TimeoutError('QMP write deadline')
        try:
            n=os.write(fd,data[off:])
        except BlockingIOError:
            continue
        if n<=0:raise ValueError('QMP write incomplete')
        tx.extend(data[off:off+n]); off+=n
    if cmd=='cont':cont_sent=True
    while ident not in replies:
        if not sel.get_map():raise ValueError('QMP EOF')
        pump()
    outstanding=None
    value=replies[ident]['return']
    if cmd in ('qmp_capabilities','cont') and value!={}:
        raise ValueError('QMP empty expected: '+cmd)
    return value
error=None; closure='not_started'; admitted=False; mask_receipt={}
stop_signal=0
def note_stop(signum,_frame):
    # Do not throw inside Popen: first retain the process-group handle.
    global stop_signal
    stop_signal=signum
for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,note_stop)
try:
    check_stop()
    idle()
    p=subprocess.Popen(argv,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(child.fileno(),),start_new_session=True)
    check_stop()
    child.close()
    sel.register(p.stdout,selectors.EVENT_READ,'qmp');sel.register(p.stderr,selectors.EVENT_READ,'stderr');sel.register(ser,selectors.EVENT_READ,'serial')
    while 'greeting' not in replies:
        if not sel.get_map():raise ValueError('empty QMP')
        pump()
    req('qmp_capabilities'); k=req('query-kvm'); gs=req('query-status'); cp=req('query-cpus-fast')
    assert set(k)=={'enabled','present'} and k['enabled'] is True and k['present'] is True
    assert gs['running'] is False and gs['status'] in ('prelaunch','paused')
    assert len(cp)==2 and {c['cpu-index'] for c in cp}=={0,1} and len({c['thread-id'] for c in cp})==2
    for c in cp:
        tid=c['thread-id']; status=Path(f'/proc/{p.pid}/task/{tid}/status').read_text()
        mask_receipt[str(tid)]=[x for x in status.splitlines() if x.startswith(('Cpus_allowed_list:','Mems_allowed_list:','Tgid:'))]
    deadline=start+55
    req('cont')
    while sel.get_map():pump()
    check_stop()
    left=deadline-time.monotonic()
    assert left>0 and not pending and p.wait(timeout=left)==0
    closure='natural_rc0_all_eof'
    assert [e.get('event') for e in qmp_events]==['RESUME','SHUTDOWN']
    ends=[e for e in qmp_events if e.get('event')=='SHUTDOWN']
    assert len(ends)==1 and ends[0].get('data')=={'guest':True,'reason':'guest-shutdown'}
    assert not raw['stderr']
    serial=raw['serial'].decode('ascii')
    if re.search(r'P63RW|P63TYPED|P63TOV|P63R2 |P63WP |P63XP |P63P REJECT|Oops:|Kernel panic|WARNING:|BUG:|(?:messages? dropped|output lost)|soft lockup|RCU stall|Unknown kernel command line parameters',serial,re.I):
        raise ValueError('unexpected fixture or diagnostic')
    profile=[]
    for line in serial.splitlines():
        m=re.search(r'P63(?:C|P)? ',line)
        if m and not line[m.start():].startswith('P63P '):
            profile.append(line[m.start():].rstrip())
    if (len(profile)!=24 or profile[:2]!=['P63C BEGIN cpus=2 pi=1 lp=1 ns=ordinal','P63 begin case=chain_release lock_id=3'] or
            profile[-2:]!=['P63 end case=chain_release violations=0 in_lock=0','P63C END rc=0 joined=3 clean=1 edges=4']):
        raise ValueError('missing canonical single normal chain result')
    er=re.compile(r'P63 event case=chain_release lock_id=([34]) role=(L2|L1|H) tid=([1-9][0-9]{0,8}) cpu=([01]) name=([a-zA-Z_]+) ns=([1-9][0-9]?) base=([0-9]{1,3}) eff=([0-9]{1,3}) value=(-?[0-9]{1,9})')
    for i,line in enumerate(profile[2:-2],1):
        m=er.fullmatch(line)
        if not m: raise ValueError('malformed or unexpected logical chain event')
        lock_id,role,tid,cpu,name,ordinal,base,eff,value=m.groups()
        if int(ordinal)!=i: raise ValueError('noncanonical event ordinal')
        chain_events.append(dict(lock_id=int(lock_id),role=role,tid=int(tid),cpu=int(cpu),name=name,ns=i,base=int(base),eff=int(eff),value=int(value)))
    assert len(chain_events)==20
    ref=checkfile.read_bytes()
    if hashlib.sha256(ref).hexdigest()!=CHECKER:
        raise ValueError('chain semantic checker source changed')
    scope={}
    exec(compile(ref,str(checkfile),'exec'),scope)
    errors=scope['check_chain']('chain_release',chain_events,True,{})
    if errors: raise ValueError('chain functional checks failed: '+repr(errors))
    records=[s[s.index('P63P '):].rstrip() for s in serial.splitlines() if 'P63P ' in s]
    if records!=[f'P63P INIT nonce={nonce} pid=1 clock=kvm-clock event0=lapic-deadline event1=lapic-deadline online=0-1','P63P POWEROFF']:
        raise ValueError('unexpected PID1 protocol or stale fixture')
    if len(re.findall(r'(?m)^.*Kernel command line: '+re.escape(cmdline)+r'\r?$',serial))!=1:
        raise ValueError('wrong kernel command line')
    if serial.count('Run /init as init process')!=1 or not (
            serial.index(profile[-1]) < serial.index('Run /init as init process') < serial.index(records[0])):
        raise ValueError('wrong PID1 phase order')
    if not serial.strip().endswith('reboot: Power down'):
        raise ValueError('missing guest poweroff')
    assert check_inputs()==inputs and sha(regular(driver))==driver_hash
    assert os.path.samestat(os.fstat(outfd),D.stat()) and D.resolve()==D
    assert sha(regular(D/'frozen-live-plan.json'))==plan_hash and sha(regular(D/'launch.json'))==launch_hash
    admitted=True
except (Exception,KeyboardInterrupt) as e:
    error=f'{type(e).__name__}: {e}'
finally:
    if p and p.poll() is None:
        def owned_signal(sig):
            try:os.killpg(p.pid,sig)
            except ProcessLookupError:pass
        try:
            owned_signal(signal.SIGTERM)
            p.wait(timeout=2);closure='own_term_reaped'
        except subprocess.TimeoutExpired:
            owned_signal(signal.SIGKILL)
            try:p.wait(timeout=2);closure='own_kill_reaped'
            except (OSError,subprocess.TimeoutExpired):closure='cleanup_unverified'
        except OSError:
            closure='cleanup_unverified'
    if p is not None and closure=='not_started':
        closure='child_exited_before_verified_closure'
    child.close();ser.close();sel.close()
    raw['qmp-tx']=tx
    raw_hash={k:save(k+'.raw',bytes(b)) for k,b in raw.items()}
    result={'status':'MUTEX_CHAIN_RELEASE_FUNCTIONAL_ONLY' if admitted else 'HOLD','error':error,'closure':closure,'child_returncode':None if p is None else p.poll(),'qmp_events':qmp_events,'chain_events':chain_events,'nonce':nonce,'mode':'LIVE ONLY','plan_sha256':plan_hash,'launch_sha256':launch_hash,'ns':'ordinal','replies':replies,'thread_masks':mask_receipt,'raw_sha256':raw_hash,'elapsed_s':round(time.monotonic()-start,3),'measurements':0,'formal_timing_eligible':False}
    record('terminal.json',result)
    os.fsync(outfd)
    if admitted:
        points={(e['role'],e['name']):e['eff'] for e in chain_events}
        def trace(role,*names):
            return role+' '+' -> '.join(str(points[role,n]) for n in names)
        print('LIVE VERIFIED',len(chain_events),'logical events |',
              trace('L2','held_B','first_donation','full_chain','post_B_release'),'|',
              trace('L1','held_A','full_chain','post_B_release','after_A_unlock'),
              '| no timing or LP2-hit inference')
    print(json.dumps({k:v for k,v in result.items() if k not in ('qmp_events','chain_events','replies','thread_masks')},sort_keys=True))
raise SystemExit(0 if admitted else 4)
