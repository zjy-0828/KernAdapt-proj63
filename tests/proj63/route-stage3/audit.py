"""Public fixture timelines and callbacks from the running LockCoop object."""
import importlib.util,re
from pathlib import Path
from collections import Counter
s=importlib.util.spec_from_file_location('reader_audit',Path(__file__).with_name('reader-audit.py'));ref=importlib.util.module_from_spec(s);s.loader.exec_module(ref)
def ck(v,msg):
 if not v:raise ValueError(msg)
def one(rows,msg):ck(len(rows)==1,msg+' count '+str(len(rows)));return rows[0]
def records(text,tag):
 raw=ref.records(text,tag)
 return [{k:(int(v,16) if k in ('sem','backend','lock','addr','g0','g1') else int(v) if re.fullmatch('-?[0-9]+',v) else v) for k,v in r.items()} for r in raw]
def inspect(t,arm,mode):
 pi=arm!='native'; trace=mode=='trace'
 ref.audit(t,arm)
 fifo=records(t,'P63RW_FIFO'); ordinary=records(t,'P63RW_ACTION'); actors=records(t,'P63RW_WAITER'); cancel=one(records(t,'P63RW_CANCEL'),'cancel');cw=records(t,'P63RW_CW')
 ck([x['trial'] for x in fifo]==list(range(8)) and [x['trial'] for x in ordinary]==list(range(4)) and len(actors)==24,'complete fixture')
 ck([w['i'] for w in cw]==list(range(6)) and len({w['tid'] for w in cw})==6,'cancel witness list')
 for w in cw:ck(cancel['held']<=w['req']<=w['blocked']<=w['sig']<=w['returned']<=cancel['last'] and w['rc']==-4,'real blocked and interrupted')
 ck(cancel['ext']==1 and cancel['n']==6 and cancel['last']==max(w['returned'] for w in cw) and cancel['last']<=cancel['ack']<=cancel['end']-32000000<cancel['released']<=cancel['retry_req']<=cancel['retry_acq'],'original owner work after full cancellation plus actual retry')
 if 'busy' in cancel:ck(max(w['blocked'] for w in cw)<=cancel['busy']<=min(w['sig'] for w in cw),'established queue before owner busy')
 totals=records(t,'RWSEM_PI_TOTAL');ck(len(totals)==int(mode!='off'),'runtime switch')
 if totals:
  ck(totals[0]['lost']==totals[0]['failed']==0,'ring or map failed')
  if 'pressure_fault' in totals[0]:ck(totals[0]['generations']>0 and totals[0]['pressure_fault']==0,'atomic hold generations healthy')
 for x in fifo:
  ck(x['mode']==x['trial']%2 and x['pi']==pi and x['before']==x['after']==x['base']==120 and x['class_before']==x['class_after']==2 and x['waiting']==(19 if pi else 120) and x['class_wait']==(3 if pi else 2),'FIFO class/snapshot')
 for x in ordinary:
  ww=[w for w in actors if w['trial']==x['trial']]
  ck(x['pi']==pi and x['class']==x['end_class']==2 and x['prio']==x['end_prio']==120 and x['max_sleep_oncpu']>=1 and x['held']<x['work_end']<=x['released'],'ordinary owner class/hold')
  ck([w['slot'] for w in ww]==list(range(6)) and len({w['tid'] for w in ww})==6,'ordinary workers')
  for w in ww:ck(w['class']==2 and w['prio']==120 and x['held']<=w['req']<=x['work_end']<=w['acq']<=w['rel'] and (not w['first_sleep'] or w['req']<=w['first_sleep']<=x['work_end']),'worker identity and ordering')
 ret=dict(arm=arm,mode=mode,totals=totals,reader_phases=len(records(t,'P63AR')),post_cancel_ns=cancel['end']-cancel['last'])
 lines=[l for l in t.splitlines() if l.startswith('RWSEM_PI ')]
 if not trace:ck(not lines and 'RWSEM_PI_PROG ' not in t,'trace while disabled');return ret
 for l in lines:ck(bool(re.fullmatch(r'RWSEM_PI ns=\d+ kind=\d+ site=\d+ sem=[0-9a-f]+ backend=[0-9a-f]+ role=\d+ mode=\d+ owner=\d+ waiter=\d+ donor=\d+ before=\d+ after=\d+ result=-?\d+',l)),'broken diagnostic record')
 events=records(t,'RWSEM_PI');progs=records(t,'RWSEM_PI_PROG'); names=['lc_rwsem_begin','lc_rwsem_end','lc_rwsem_priority','lc_rwsem_downgrade','lc_rwsem_kill_enter','lc_rwsem_kill_exit','lockcoop_enqueue','lockcoop_dispatch','lockcoop_running','lockcoop_tick']
 ck(len(progs)==10 and {p['name'] for p in progs}==set(names) and len({p['id'] for p in progs})==10 and len({(p['waits_id'],p['pressure_id']) for p in progs})==1,'live BPF object shared maps')
 for p in progs:
  if p['name'].startswith('lockcoop_') or p['name'] in ('lc_rwsem_begin','lc_rwsem_end'):ck(p['uses_waits']==p['uses_pressure']==1,'producer and actual decision maps')
 def subject(own,key):return [e for e in events if e['owner']==own and e['sem']==key]
 timeline=[];actions=[];slots=[]
 for x in fifo:
  key=x['sem'];l,h=x['low'],x['high'];g=[e for e in subject(l,key) if e['waiter']==h];modeid=2 if x['mode'] else 3
  ck(all(e['backend']==key+8*pi and e['role']==1 and e['mode']==modeid for e in g),'FIFO backend/role/mode')
  wait=one([e for e in g if e['kind']==1],'FIFO wait');ck(wait['result']==((10 if x['mode'] else 8) if pi else (2 if x['mode'] else 4)) and x['ns_req']<=wait['ns']<=x['ns_release'],'verified low writer at begin')
  end=one([e for e in g if e['kind']==5],'public completion');ck(end['result']==0 and (end['after']==h if not x['mode'] else end['after']==0) and wait['ns']<end['ns']<=x['ns_acquire'],'actual completion')
  ck(any(e['kind']==4 and e['result']==0 and wait['ns']<=e['ns']<=end['ns'] for e in g),'underlying end')
  row=dict(trial=x['trial'],public_sem=hex(key),backend=hex(wait['backend']),owner=l,waiter=h,read_request=x['mode'],start=wait['ns'],public_return=end['ns'])
  if pi:
   b=one([e for e in g if e['kind']==2 and e['donor']==h and (e['before'],e['after'])==(120,19)],'actual RT donation')
   z=one([e for e in g if e['kind']==3 and e['donor']==0 and (e['before'],e['after'])==(19,120)],'actual restoration')
   u=one([e for e in g if e['kind']==11],'unlock')
   ck(wait['ns']<=b['ns']<=x['ns_release']<=x['ns_unlock']<=u['ns']<=z['ns'],'FIFO causal chain')
   ck(not any(e['kind']==8 and e['owner']==l and b['ns']<=e['ns']<=z['ns'] for e in events),'no additional slice under actual PI')
   row.update(donated=b['ns'],restored=z['ns'])
  else:ck(not any(e['kind'] in (2,3) for e in g),'unexpected native PI')
  timeline.append(row)
 for x in ordinary:
  ww=[w for w in actors if w['trial']==x['trial']];g=subject(x['owner'],x['lock'])
  spans=[]
  for w in ww:
   edge=one([e for e in g if e['kind']==1 and e['waiter']==w['tid']],'ordinary exact wait')
   ck(edge['backend']==x['lock']+8*pi and edge['role']==1 and edge['mode']==3 and w['req']<=edge['ns']<w['acq'],'ordinary wait backend and time')
   spans.append((edge['ns'],w['acq']))
  pos=[e for e in g if e['kind']==8 and x['held']<=e['ns']<=x['work_end']]
  ck(pos,'positive action absent from designated ordinary trial')
  for e in pos:ck(e['backend']==x['lock']+8*pi and e['role']==1 and e['result']==120 and e['after']>e['before'] and any(a<=e['ns']<z for a,z in spans),'same-object actual slice increase')
  actions.append(dict(trial=x['trial'],owner=x['owner'],sem=hex(x['lock']),actual=len(pos),sites=sorted({e['site'] for e in pos}),first=pos[0]['ns'],last=pos[-1]['ns']))
 g=subject(cancel['owner'],cancel['sem'])
 for w in cw:
  edge=one([e for e in g if e['kind']==1 and e['waiter']==w['tid']],'cancel specific wait')
  public=one([e for e in g if e['kind']==5 and e['waiter']==w['tid'] and e['result']==-4],'cancel public negative return')
  ck(edge['backend']==public['backend']==cancel['sem']+8*pi and edge['role']==public['role']==1 and w['req']<=edge['ns']<=w['blocked']<=w['sig']<=public['ns']<=w['returned'],'cancel timeline')
  ck(any(e['kind']==4 and e['result']==-4 and e['waiter']==w['tid'] and w['sig']<=e['ns']<=public['ns'] for e in g),'underlying confirmed interruption')
 cnt=sum(e['kind']==8 and e['after']>e['before'] and cancel['held']<e['ns']<max(w['sig'] for w in cw) for e in g)
 ck(cnt>0 and not any(e['kind']==8 and cancel['last']<=e['ns']<cancel['end'] for e in g),'active opportunity and no later new grant')
 ids=records(t,'P63AR_ID');phases=records(t,'P63AR');ret['reader_phases']=len(phases)
 for r in phases:
  case=r['case'];tab={x['role']:x['tid'] for x in ids if x['case']==case};hi=tab[2];eall=[e for e in events if e['waiter']==hi and e['sem']==r['addr'] and e['kind'] in (2,3,9) and e['ns']<=r['ts_ns']]
  for j in (0,1):
   low=tab[j];live=[e for e in eall if e['owner']==low];latest=max(live,key=lambda e:e['ns']) if live else None
   received=r['e'+str(j)]!=r['b'+str(j)]
   ck(bool(latest and latest['kind']==2)==received,case+'/'+r['phase']+' real donation at sample')
   if received:
    wanted=r['wait_slot'];ck(wanted in (0,1) and latest['role']==2+wanted and latest['backend']==r['g'+str(wanted)] and latest['donor']==hi and latest['after']==19,'actual identified reader guard')
    slots.append(dict(case=case,phase=r['phase'],owner=low,waiter=hi,slot=wanted,guard=hex(latest['backend']),ts=r['ts_ns']))
 ret.update(fifo=timeline,ordinary=actions,reader_donation_snapshots=slots,cancel_positive_before=cnt,cancel_actions_after=0)
 return ret
