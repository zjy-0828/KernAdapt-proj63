#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Never infer a slice, a dispatch, or a real run from the other two."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
from raw import load, records, sample_check, single, require

UNUSED = 'urgent vtime kick dispatch helper proof_err missed lost'.split()
EVENTS = ('original bridge no_source bad_edge reset release off deny offer write reject '
          'nest_off nest_stale nest_mask nest_plan nest_dsq nest_default nest_reject rebind cancel restore').split()


def config(folder, raw, cfg):
    ident = json.loads((Path(folder)/'identity.json').read_bytes())
    mode = ident['mode']
    params = {a[3:]: int(b) for a,b in (arg.split('=') for arg in ident['params'])}
    expect = dict(kind=1,n=1,warm=0,work=1000000,bg=1500000,mask=6,pause=0,trylock=0,
                  reuse=0,hot=128,window=0,flag=0)
    for key,default in expect.items():
        require(cfg[key] == params.get(key,default), f'fixture {key}')
    if mode == 'K0':
        require('KA_POLICY ' not in raw and 'KA_ACTION ' not in raw, 'baseline actions')
        return dict(mode='K0', trace=0, fault=0, slice=0, nest=0, bridge=0), Counter()
    p = single(raw,'KA_POLICY',('a','b'))
    require(mode in ('K1','K2','K3','K4','K5') and p['mode']==mode and
            p['slice']==(mode in ('K2','K4','K5')) and p['nest']==(mode in ('K3','K4','K5'))
            and p['bridge']==(mode!='K5') and p['account']=='runtime', 'matrix')
    require(p['trace']==params.get('trace',1) and p['fault']==params.get('fault',0) and
            p['expiry']==params.get('expiry',2000)*1000000 and p['task_pct']==params.get('task_pct',20)
            and p['grant']==params.get('grant',1800)*1000 and p['cap']==4000000 and
            p['window']==100000000 and p['lock_pct']==p['cg_pct']==40 and
            all(p[k]==0 for k in UNUSED[:5]), 'wrong policy')
    require('KA_ATTACHED slow=1 block=1 reset=1' in raw, 'hooks')
    safety = single(raw,'KA_INTEGRITY')
    require(set(safety)==set(('owner_map orig_map switch_buf injected proven_map rebind_buf rebind_map '
                              'write_edge write_rt write_delta place_missing place_prio place_cpu restore_err').split())
            and not any(safety.values()), f'integrity errors {safety}')
    a = single(raw,'KA_ACTION')
    abort = a['cancel']+a['restore']
    require(all(a[k] == 0 for k in UNUSED) and a['charge']>0 and a['nest_dsq']==a['nest_plan']
            and a['offer']==a['deny']+a['write']+a['no_cap']+abort
            and a['debited_ns']==p['grant']*(a['write']+abort)
            and 0 <= a['retry_rt'] <= abort
            and a['restore'] <= a['restored_ns'] <= p['grant']*a['restore']
            and 0 <= a['total_ns']<=p['grant']*a['write']
            and (a['total_ns'] >= a['write']), f'counter mismatch {a}')
    if not p['bridge']:
        require(not a['bridge'], 'K5 bridge')
    if not p['slice']:
        require(not (a['write']+a['deny']+a['offer']), 'disabled boost')
    if not p['nest']:
        require(not a['nest_dsq'], 'disabled nest')
    if p['trace']:
        require('MUTEX_PI_STATUS lost=0 map_failed=0' in raw, 'ring status')
    else:
        require('KA_EVENT ' not in raw and 'MUTEX_PI ns=' not in raw, 'unexpected trace')
    deny = list(map(int,re.findall(r'boost budget deny task/lock/cgroup=(\d+)/(\d+)/(\d+)',raw)[-1]))
    peer=single(raw,'KA_PEER_TOTAL',('sem',)) if 'KA_PEER_TOTAL ' in raw else {}
    if peer:
        require(cfg['kind'] in (8,9), 'unexpected reader programs')
    require(sum(deny)==a['deny']+peer.get('denies',0), f'denials {deny} vs {a["deny"]}')
    a.update(zip(('deny_task','deny_lock','deny_group'),deny))
    return p, Counter(a)


def trace(raw, a):
    obs = records(raw,'KA_EVENT',('lock','backend'))
    pi = records(raw,'MUTEX_PI',('lock','backend'))
    freq = Counter(e['action'] for e in obs)
    require(set(freq)<=set(EVENTS) and all(a[k]==freq[k] for k in EVENTS), f'event loss {freq}')
    require(all(e['lock']==e['backend'] for e in obs), 'F backend')
    require(sum(e['after']-e['before'] for e in obs if e['action']=='write')==a['total_ns'], 'slice total')
    require(sum(e['kind']==8 for e in pi)==a['write'], 'legacy slice counts')
    undo=[e for e in obs if e['action'] in ('cancel','restore')]
    require(sum(e['detail']==1 for e in undo)==a['retry_rt'], 'inconsistent abort snapshot')
    require(all(e['before']==e['after'] and e['waiter'] and e['owner'] and
                (e['tentative']>e['before'] if e['action']=='restore' else not e['tentative'])
                for e in undo), 'aborted grant persisted')
    require(sum(e['tentative']-e['before'] for e in undo if e['action']=='restore')==
            a['restored_ns'], 'incorrect tentative debit')
    return obs,pi


def witness(cfg, roles, locks, rows, p, a, obs, pi):
    groups = roles if cfg['flag'] else {0:roles}
    t = groups[0]
    birth = {v['tid']:v['birth'] for g in groups.values() for v in g.values()}
    A,B = locks['a'],locks['b']
    require(A==p['a'] and B==p['b'] and a['reset']==2*len(rows)*cfg['reuse'], 'scope and generation')
    k=cfg['kind']
    chain=k in (2,3,4)
    for e in obs:
        require(e['lock'] in (A,B) and all(not e[who] or birth[e[who]]==e[who[0]+'birth']
               for who in ('owner','waiter')), 'task or lock identity')
    for e in pi:
        require(e['lock'] in (A,B) and (e['backend']==e['lock'] or (e['kind'] in (14,15) and
                not e['backend'])) and all(not e[v] or e[v] in birth for v in ('owner','waiter','donor')),
                f'PI scope {e}')
    require(sum(e['kind']==1 for e in pi)==len(rows)*sum(v in t for v in ('X','H','D')), 'PI waits')
    require(a['slow']==len(rows)*int('X' in t), 'typed slow lookup')
    require(a['release']==len(rows)*(1+int('X' in t)+int(chain)+int(k==2)), 'release count')
    joined=[]
    for s in rows:
        i=s['index']
        t = {k:v['tid'] for k,v in groups[i if cfg['flag'] else 0].items()}
        end = rows[i+1]['l_held'] if i+1<len(rows) else (1<<64)
        events = [e for e in obs if s['l_held']<=e['ns']<end and e['action']!='reset']
        legacy = [e for e in pi if s['l_held']<=e['ns']<end]
        def find(kind, **filters):
            candidates = legacy if type(kind) is int else events
            tag = 'kind' if type(kind) is int else 'action'
            hits = [e for e in candidates if e[tag]==kind and all(e[x]==v for x,v in filters.items())]
            require(len(hits)==1, f'{i} expected one {kind} {filters}, found {len(hits)}')
            return hits[0]
        def inrange(e, start, stop):
            require(s[start] <= e['ns'] <= s[stop], f'{i} {e} outside {start} {stop}')
        require(all(all(not e[v] or e[v] in t.values() for v in ('owner','waiter'))
                    for e in events+legacy), 'prior actor reused')
        require(all(e['epoch']==cfg['reuse']*(i+1) for e in events),'object reuse')
        release=find('release',owner=t['L'],lock=A)
        inrange(release,'l_end','l_drop')
        require(release['prio']==s['steady_l'], 'effective release priority')
        if k!=5:
            lock,owner = (B,t['X']) if chain else (A,t['L'])
            inrange(find(1,lock=lock,owner=owner,waiter=t['H'],result=8),'h_try','h_block')
            inrange(find(2,lock=lock,owner=owner,donor=t['H'],before=120,after=19),'h_try','h_block')
            if chain:
                inrange(find(2,lock=A,owner=t['L'],donor=t['X'],before=120,after=19),'h_try','h_block')
            inrange(find(13,lock=lock,waiter=t['H'],result=(0 if k==2 else -4)),'h_block','h_return')
            if k==4:
                inrange(find(1,lock=B,owner=t['X'],waiter=t['D']),'d_try','d_block')
                inrange(find(13,lock=B,waiter=t['D'],result=-4),'d_signal','d_return')
            for role in ('LX' if chain else 'L'):
                who = t[role]
                if k==4:
                    inrange(find(9,owner=who,before=19,after=49),'h_signal','h_return')
                restored = find(3 if k in (2,6) or (chain and role=='X') else 9,
                                owner=who,before=49 if k==4 else 19,after=120)
                if k==2:
                    inrange(restored,'l_end','l_drop') if role=='L' else inrange(restored,'x_drop','x_b_drop')
                else:
                    inrange(restored,'d_signal' if k==4 else 'h_signal','d_return' if k==4 else 'h_return')
        writes = [e for e in events if e['action']=='write']
        moves = [e for e in events if e['action']=='nest_dsq']
        if k==6:
            require(not (writes or moves), 'no dependency')
            continue
        edge = dict(lock=A,owner=t['L'],waiter=t['X'])
        inrange(find(1,result=8,**edge),'x_try','x_block')
        inrange(find(5,result=t['X'],**edge),'x_switch','x_got')
        source = ('bad_edge' if p['fault'] in range(1,5) else ('bridge' if p['bridge'] else 'no_source')
                  if cfg['trylock'] else 'original')
        x = find(source,**edge)
        inrange(x,'x_try','x_block')
        active=source in ('original','bridge')
        require(sum(e['kind']==14 for e in legacy)==int(active), 'pressure without source')
        if active:
            pres = find(14,**edge)
            require(x['anchor']==1 and x['ns']<=pres['before']<=pres['ns'], 'pressure provenance')
        if not active or k==2:
            require(not (writes or moves or any(e['action'] in ('offer','deny','off') for e in events)),
                    'unproven or RT action')
        for u in (e for e in events if e['action'] in ('cancel','restore')):
            inrange(u,'l_allow','l_end')
            require(all(u[key]==val for key,val in edge.items()) and u['ns']<release['ns']
                    and u['tentative']<=u['before']+p['grant'], 'invalid cancellation')
        for w in writes:
            inrange(w,'l_allow','l_end')
            require(all(w[key]==val for key,val in edge.items()) and w['prio']==w['normal']==120
                    and w['cpu']==1 and 0 < w['after']-w['before'] <= p['grant']
                    and w['after']<=20000000+p['cap'] and w['ns']<release['ns'], 'invalid slice')
            require(any(e['kind']==8 and w['ns']<=e['ns']<release['ns'] and
                        all(e[key]==w[key] for key in ('lock','owner','site','before','after')) for e in legacy),
                    'missing slice cross-check')
        move = [e for e in events if e['action'] in ('nest_dsq','nest_off','nest_stale','nest_mask','nest_default')]
        require(len(move)==int(active and k!=2), f'placement count {len(move)}')
        if move:
            n=move[0]
            require(release['ns']<=n['ns']<=s['x_switch'] and all(n[k]==v for k,v in edge.items())
                    and n['mask']==cfg['mask'] and cfg['mask'] & (1<<n['selected']), 'placement mask or order')
            if moves:
                q=find('nest_plan',**edge)
                require(q['ns']<=n['ns'] and n['selected']==q['selected']==n['anchor']==1 and
                        n['prio']==120, 'plan vs DSQ')
            if n['action']=='nest_mask':
                require(not n['mask'] & (1<<n['anchor']), 'mask rejection')
            if n['action']=='nest_stale':
                require(n['ns']-pres['before']>p['expiry'], 'age rejection')
        joined.append(dict(sample=i,source=source,write=len(writes),dsq=len(moves),selected=move[0]['selected']
                           if move else -1,switch=s['x_switch_cpu'],got=s['x_got_cpu']))
    return joined

def analyze(d):
    meta,raw,cfg=load(d)
    roles,locks,rows=sample_check(d,raw,cfg,meta['mode'])
    p,a=config(d,raw,cfg)
    joined=witness(cfg,roles,locks,rows,p,a,*trace(raw,a)) if p['trace'] else []
    return meta,raw,cfg,p,a,rows,joined

if __name__=='__main__':
    for d in sys.argv[1:]:
        m,_,c,p,a,rows,j=analyze(d)
        print(Path(d).name,m['mode'],c['kind'],len(rows),a['original'],a['bridge'],a['deny'],
              a['write'],a['nest_dsq'],sum(x['dsq'] and x['switch']==1 for x in j),
              sum(x['dsq'] and x['got']==1 for x in j))
