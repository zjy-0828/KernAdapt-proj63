import re
from outer import need, ARM, BASE_APPEND
FIXTURES=('typed-action','rwsem-fifo')
POINT={'typed-action':'/sys/module/proj63_typed_action/parameters/run',
       'rwsem-fifo':'/sys/module/proj63_rwsem_fifo/parameters/run'}
MARKERS={'typed-action':{'P63T_ACTION','P63T_WAITER','P63T_ACTION_DONE'},
         'rwsem-fifo':{'P63RW_FIFO','P63RW_FIFO_DONE'}}
def append(ident,arm,fixture):
    need(re.fullmatch(r'[A-Za-z0-9_-]{1,64}',ident) and arm in ARM and len(arm)==1 and fixture in FIXTURES,'unsafe boot identity')
    return BASE_APPEND+' printk.devkmsg=on p63run.id='+ident+' p63run.arm='+arm+' p63run.fixture='+fixture

STAMP=re.compile(r'^\[\s*\d+\.\d{1,9}\]\s+(.*)$')
ENV=re.compile(r'cpus=0-5 controller=0 panic_on_oops=1 console_loglevel=(?:[7-9]|[1-9][0-9]+) '
               r'devkmsg=on scx=disabled enable_seq=0 rt_runtime_us=(-1|0|[1-9][0-9]*) rt_period_us=([1-9][0-9]*)')
FAULT=re.compile(r'\bP63RUN_FAIL\b|\bBUG:|\bkernel BUG at\b|\bWARNING:|\bOops:|\bKernel panic\b|'
                 r'\binvalid wait context\b|\bturning off lock debugging\b|'
                 r'\b(?:printk|console).{0,100}(?:messages? dropped|dropped messages|messages? lost)\b',re.I)

def validate_env(body):
    m=ENV.fullmatch(body)
    need(m is not None,'environment format or qualification')
    runtime,period=map(int,m.groups())
    need(period>0 and (runtime==-1 or 0<=runtime<=period),'RT scalar bounds')
    return {'rt_runtime_us':runtime,'rt_period_us':period}

def verify_outer(raw,ident,arm,fixture):
    need(fixture in FIXTURES and arm in ARM and len(arm)==1,'outer scope')
    lines=raw.decode('utf-8',errors='strict').splitlines()
    rows=[];power=[];cmd=[];witness=[]
    for i,line in enumerate(lines):
        need(not FAULT.search(line),'kernel/wrapper fault at line '+str(i+1))
        m=STAMP.fullmatch(line);body=m[1] if m else ''
        if 'P63RUN_' in line:
            need(m is not None and body.startswith('P63RUN_') and line.count('P63RUN_')==1,
                 'malformed wrapper marker at line '+str(i+1))
            rows.append((i,body))
        elif 'P63' in line:
            kind=body.split(' ',1)[0]
            need(m is not None and kind in MARKERS[fixture] and body.count('P63')==1,
                 'wrong or malformed fixture marker at line '+str(i+1))
            witness.append(i)
        if body=='reboot: Power down':power.append(i)
        if body.startswith('Kernel command line: '):cmd.append((i,body))
    need(len(rows)==8,'wrapper count mismatch')
    expect={0:'P63RUN_BOOT id='+ident+' arm='+arm+' fixture='+fixture+' release=6.18.0',
            2:'P63RUN_LOCKDEP phase=before debug_locks=1',
            3:'P63RUN_TRIGGER_BEGIN fixture='+fixture+' path='+POINT[fixture]+' value=1',
            4:'P63RUN_TRIGGER_END fixture='+fixture+' rc=0',
            5:'P63RUN_LOCKDEP phase=after debug_locks=1',
            7:'P63RUN_SHUTDOWN clean=1'}
    for idx,want in expect.items():need(rows[idx][1]==want,'wrapper sequence/value row '+str(idx))
    before=rows[1][1];after=rows[6][1]
    need(before.startswith('P63RUN_ENV ') and after.startswith('P63RUN_ENV_FINAL '),'environment marker order')
    one=before[len('P63RUN_ENV '):];two=after[len('P63RUN_ENV_FINAL '):]
    rt=validate_env(one);validate_env(two)
    need(one==two,'before/after full environment scalar mismatch')
    need(len(cmd)==1 and cmd[0][0]<rows[0][0] and
         cmd[0][1]=='Kernel command line: '+append(ident,arm,fixture),'actual guest cmdline')
    need(witness and all(rows[3][0]<i<rows[4][0] for i in witness),'fixture outside one trigger')
    need(len(power)==1 and power[0]>rows[-1][0],'missing/duplicate/out-of-order powerdown')
    return {'outer_pass':True,'fixture':fixture,'wrapper_lines':[i+1 for i,_ in rows],
            'actual_guest_cmdline':cmd[0][1],'powerdown_line':power[0]+1,
            'fixture_lines':len(witness),'environment_unchanged':True,**rt}

