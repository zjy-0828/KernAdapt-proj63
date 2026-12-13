import re
ARM = 'ABC'
BASE_APPEND = 'console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet'
POINT = '/sys/module/proj63_typed_reader_fixture/parameters/run'
def need(ok, why):
    if not ok:
        raise ValueError(why)

def append(ident,arm):
    need(re.fullmatch(r'[A-Za-z0-9_-]{1,64}',ident) and arm in ARM and len(arm)==1,'unsafe boot identity')
    return BASE_APPEND+' printk.devkmsg=on p63run.id='+ident+' p63run.arm='+arm

STAMP=re.compile(r'^\[\s*\d+\.\d{1,9}\]\s+(.*)$')
ENV=r'cpus=0-5 controller=0 panic_on_oops=1 console_loglevel=(?:[7-9]|[1-9][0-9]+) devkmsg=on scx=disabled enable_seq=0'
FAULT=re.compile(r'\bP63RUN_FAIL\b|\b(?:printk|console).{0,100}(?:messages? dropped|dropped messages|messages? lost)\b',re.I)

def verify_outer(raw,ident,arm):
    lines=raw.decode('utf-8',errors='strict').splitlines()
    rows=[]; power=[]; cmd=[]; fixture=[]
    for i,l in enumerate(lines):
        need(not FAULT.search(l),'wrapper failure or dropped console record at line '+str(i+1))
        m=STAMP.fullmatch(l)
        body=m[1] if m else ''
        if 'P63RUN_' in l:
            need(m is not None and body.startswith('P63RUN_') and l.count('P63RUN_')==1,
                 'malformed wrapper marker at line '+str(i+1))
            rows.append((i,body))
        if body=='reboot: Power down': power.append(i)
        if body.startswith('Kernel command line: '): cmd.append((i,body))
        if 'P63TR_' in l: fixture.append(i)
    patterns=[
        re.escape('P63RUN_BOOT id='+ident+' arm='+arm+' release=6.18.0'),
        'P63RUN_ENV '+ENV,
        'P63RUN_LOCKDEP phase=before debug_locks=1',
        re.escape('P63RUN_TRIGGER_BEGIN path='+POINT+' value=1'),
        'P63RUN_TRIGGER_END rc=0',
        'P63RUN_LOCKDEP phase=after debug_locks=1',
        'P63RUN_ENV_FINAL '+ENV,
        'P63RUN_SHUTDOWN clean=1',
    ]
    need(len(rows)==len(patterns),'wrapper count mismatch')
    for (i,body),pat in zip(rows,patterns):
        need(bool(re.fullmatch(pat,body)),'wrapper order or value at line '+str(i+1))
    need(len(cmd)==1 and cmd[0][0]<rows[0][0] and
         cmd[0][1]=='Kernel command line: '+append(ident,arm),'actual guest cmdline mismatch')
    need(fixture and all(rows[3][0]<i<rows[4][0] for i in fixture),'fixture marker outside sysfs trigger')
    need(len(power)==1 and power[0]>rows[-1][0],'missing/duplicate/out-of-order powerdown')
    return {'outer_pass':True,'wrapper_lines':[i+1 for i,_ in rows],
            'actual_guest_cmdline':cmd[0][1],'powerdown_line':power[0]+1,'fixture_lines':len(fixture)}

