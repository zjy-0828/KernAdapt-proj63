"""Audit the explicit task-context API, latent PI and native IRQ controls."""
import gzip,hashlib,json,re
from pathlib import Path
def ck(x,s):
 if not x:raise ValueError(s)
def rows(t,tag):
 out=[]
 for r in t.splitlines():
  m=re.match(r'^(?:\[\s*[\d.]+\]\s*)?'+tag+r' (.+)$',r)
  if not m:continue
  fields={}
  for kv in m[1].split():
   k,v=kv.split('=',1)
   ck(k not in fields,'duplicate field')
   fields[k]=int(v,16) if k in ('lock','backend','sem') else (int(v) if re.fullmatch(r'-?\d+',v) else v)
  out.append(fields)
 return out
def one(rs,what):ck(len(rs)==1,what+' '+str(len(rs)));return rs[0]
def unpack_loader(text):
    """Recover the loader's bytes without losing interleaved kernel messages."""
    begin = 'STAGE4_LOADER_BEGIN'
    end = 'STAGE4_LOADER_END'
    if begin not in text and end not in text:
        return text  # Historical single-stream guests printed the loader directly.
    ck(text.count(begin) == text.count(end) == 1, 'unique loader frame')
    frame = re.search(
        r'^STAGE4_LOADER_BEGIN ([0-9a-f]{64})  /tmp/stage4-loader\n(.*?)'
        r'^STAGE4_LOADER_END$', text, re.M | re.S)
    ck(frame is not None, 'complete loader frame')
    # printk may interrupt a hex byte. Its timestamp cannot be hex data.
    kernel_line = r'\[\s*\d+\.\d+\] [^\n]*\n'
    body = frame.group(2)
    kernel_messages = ''.join(re.findall(kernel_line, body))
    encoded = re.sub(kernel_line, '', body).replace('\n', '')
    loader = gzip.decompress(bytes.fromhex(encoded))
    ck(hashlib.sha256(loader).hexdigest() == frame.group(1), 'loader frame SHA256')
    return text[:frame.start()] + kernel_messages + loader.decode() + text[frame.end():]

def inspect(t,arm,mode):
 pi=arm=='on';trace=mode in ('trace','both'); ck(arm in ('off','on') and mode in ('off','on','trace','both'),'settings')
 t=unpack_loader(t)
 for mark in ['P63T_DONE trials=6','P63T_ACTION_DONE trials=4','STAGE4_POWEROFF','reboot: Power down']:ck(t.count(mark)==1,mark)
 ck(not re.search(r'Kernel panic|BUG:|Oops:|WARNING:.*at |soft lockup|disabled \(runnable task stall\)',t),'kernel fault')
 tr=rows(t,'P63T_FIFO');ck([x['trial'] for x in tr]==list(range(6)),'six trials')
 sh=one(rows(t,'P63T_SHARED'),'double reader phase');irq=one(rows(t,'P63T_IRQ'),'native IRQ')
 ck((irq['hard'],irq['disabled'],irq['hard_try'],irq['soft'],irq['soft_try'],irq['value'])==(1,1,0,1,0,68),'real hard IRQ and serving softirq')
 ck(sh['pi']==pi and sh['R0']!=sh['R1'] and sh['H'] not in [sh['R0'],sh['R1']] and sh['req']<=sh['both']<sh['one'] and sh['entered']==1 and sh['e0']==sh['e1']==120,'two anonymous reader holders and exclusive progress')
 for x in tr:
  ck(x['read']==x['trial']%2 and x['pi']==pi and x['base']==x['before']==x['after']==120 and x['eff']==(19 if pi else 120) and x['class']==(3 if pi else 2),'base/effective class')
  ck(x['held']<=x['req']<=x['witness']<=x['unlock']<=x['rel'] and x['unlock']<=x['acq'],'real typed timeline')
 acts=rows(t,'P63T_ACTION');workers=rows(t,'P63T_WAITER');ck([x['trial'] for x in acts]==list(range(4)) and len(workers)==24,'positive ordinary fixture')
 for x in acts:
  ww=[w for w in workers if w['trial']==x['trial']];ck([w['slot'] for w in ww]==list(range(6)) and len({w['tid'] for w in ww})==6 and x['pi']==pi and x['class']==x['end_class']==2 and x['prio']==x['end_prio']==120,'ordinary roles')
  for w in ww:ck(w['class']==2 and w['prio']==120 and w['req']<=w['acq']<=w['rel'] and x['work_end']<=w['acq'],'ordinary typed acquisition')
 ts=rows(t,'THREAD_RWLOCK_PI_TOTAL');ck(len(ts)==int(mode!='off'),'active switch')
 if ts:ck(ts[0]['lost']==ts[0]['failed']==0,'lost typed state')
 ev=rows(t,'THREAD_RWLOCK_PI');progs=rows(t,'THREAD_RWLOCK_PI_PROG');ret=dict(arm=arm,mode=mode,fifo_trials=6,shared=sh,irq=irq,total=ts)
 if not trace:ck(not ev and not progs,'ring when disabled');return ret
 ck(all(set(e)==set('ns kind site lock backend role mode owner waiter donor before after result'.split()) for e in ev),'record keys')
 ck(not any(e['lock']==irq['lock'] for e in ev),'unscoped hardirq/bh object')
 ck(sum(x['name']=='lockcoop_tick' and (not pi or x['uses_holds']==1) for x in progs)==1 and len({(x['waits_id'],x['holds_id']) for x in progs})==1,'same kernel map')
 timeline=[];positive=[]
 for x in tr:
  group=[e for e in ev if e['waiter']==x['H'] and e['owner']==x['L'] and e['lock']==x['lock']]
  before=one([e for e in group if e['kind']==(1 if pi else 13)],'verified typed wait/slow entry')
  ck(before['mode']==(2 if x['read'] else 3) and before['role']==1 and before['backend']==x['backend'] and before['result']==((10 if x['read'] else 8) if pi else (3 if x['read'] else 5)),'typed layout and actual flags')
  got=one([e for e in group if e['kind']==5],'typed return');ck(got['result']==0 and got['backend']==x['backend'] and got['after']==(0 if x['read'] else x['H']) and x['req']<=before['ns']<=x['witness']<=got['ns']<=x['acq'],'real completion')
  ck(any(e['kind']==4 and e['result']==0 and e['backend']==x['backend'] and before['ns']<=e['ns']<=got['ns'] for e in group),'underlying end')
  row=dict(trial=x['trial'],lock=hex(x['lock']),backend=hex(x['backend']),owner=x['L'],waiter=x['H'],wait=before['ns'],got=got['ns'],read=x['read'],waiter_oncpu=x['oncpu'],waiter_state=x['hs'],waiter_onrq=x['onrq'])
  ds=[e for e in group if e['kind']==2];zs=[e for e in group if e['kind']==3]
  if pi:
   b=one(ds,'typed donated');z=one(zs,'typed restored')
   ck(b['backend']==z['backend']==x['backend'] and b['donor']==x['H'] and z['donor']==0 and (b['before'],b['after'],z['before'],z['after'])==(120,19,19,120),'real/effective donor and restoration')
   ck(before['ns']<=b['ns']<=x['witness']<=x['unlock']<=z['ns'],'donation lifecycle')
   ck(not any(e['kind']==8 and e['owner']==x['L'] and b['ns']<=e['ns']<=z['ns'] for e in ev),'duplicate actual slice')
   row.update(boost=b['ns'],restore=z['ns'])
  else:ck(not ds and not zs,'native spin promoted')
  timeline.append(row)
 for x in acts:
  g=[e for e in ev if e['owner']==x['owner'] and e['lock']==x['lock']];ss=[e for e in g if e['kind']==8 and x['held']<=e['ns']<=x['work_end']]
  spans=[]
  for w in [w for w in workers if w['trial']==x['trial']]:
   reg=[e for e in g if e['kind']==(1 if pi else 13) and e['waiter']==w['tid']]
   for e in reg:
    ck(e['role']==1 and e['backend']==x['backend'] and w['req']<=e['ns']<w['acq'],'ordinary typed wait')
    ends=[v['ns'] for v in g if v['kind']==4 and v['waiter']==w['tid'] and v['backend']==x['backend'] and v['result']==0 and e['ns']<=v['ns']<=w['acq']]
    ck(ends,'end of observed genuine slowpath');spans.append((e['ns'],max(ends)))
  ck(spans,'real contended ordinary owner');ck(bool(ss)==pi,'positive EXT slice or no native spin action')
  for e in ss:ck(e['result']==120 and e['backend']==x['backend'] and e['site']==4 and e['after']-e['before']==500000 and any(a<=e['ns']<z for a,z in spans),'same typed object while waiting')
  positive.append(dict(trial=x['trial'],count=len(ss),sites=sorted({e['site'] for e in ss}),spans=len(spans),with_four_intervals=sum(sum(a<=e['ns']<z for a,z in spans)>=4 for e in ss)))
 ck(not any(e['kind'] in (2,8) and e['owner'] in (sh['R0'],sh['R1']) for e in ev),'no donation invented for anonymous readers')
 if pi:ck(any(e['kind']==12 and e['waiter']==sh['H'] and e['owner']==0 and e['lock']==sh['lock'] and e['backend']==sh['backend'] and e['result']==12 for e in ev),'anonymous drain witnessed')
 if mode=='both':
  ordinary=rows(t,'RWSEM_PI');reg=[e for e in ordinary if e['kind'] in (1,2,5,8)]
  keys={x['lock'] for x in tr+acts}|{sh['lock']}
  ck(not any(e['sem'] in keys for e in reg),'double-counted public inner rwsem')
  ck(len(rows(t,'P63RW_FIFO'))==8 and sum(e['kind']==2 for e in ordinary)>=8,'independent ordinary rwsem remains enabled')
 ret.update(typed_timeline=timeline,ordinary=positive);return ret
