#!/usr/bin/env python3
"""Independent narrow recheck of archived group traces. Not a boot, not V5."""
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

PIN='1df63325f90df1fdc0f81a6f34bf80762096716a87c8a1542b8936cf5d6ac384'
CASES=['sequence','cancel_first','cancel_second']

def require(cond, info):
    if not cond:
        raise ValueError(info)

def parse(serial,arm):
    require('P63_GUEST release=6.18.0 online=0-1' in serial and serial.count('P63_POWEROFF')==1,'guest boundary')
    require(not re.search(r'BUG:|WARNING:|Kernel panic|Oops:|Invalid wait context|inconsistent lock state|sleeping function called from invalid context|possible circular locking dependency',serial),'kernel diagnostic')
    events={k:[] for k in CASES}
    order=[]
    for line in serial.splitlines():
        if 'P63G' not in line:
            continue
        tag,*items=line[line.index('P63G'):].split()
        require(tag in ['P63G_BEGIN','P63G_END','P63G','P63G_AUDIT','P63G_ACT'],'bad tag')
        row={'tag':tag}
        for item in items:
            k,v=item.split('=',1)
            require(k not in row and v,'duplicate/empty field')
            row[k]=v
        case=row['case']
        if not order or order[-1]!=case:
            order.append(case)
        events[case].append(row)
    require(order==CASES,'out-of-order or missing case')
    counts=Counter()
    for case,rows in events.items():
        def one(tag,**props):
            found=[(i,r) for i,r in enumerate(rows) if r['tag']==tag and all(r.get(k)==v for k,v in props.items())]
            require(len(found)==1,(case,tag,props,len(found)))
            return found[0]
        i,h=one('P63G_BEGIN')
        j,end=one('P63G_END')
        require(i==0 and j==len(rows)-1 and end['violations']=='0','case boundaries')
        require((h['m'],h['r'],h['pi'])==('1','1','1' if arm=='on' else '0'),'toggle')
        actors=dict(zip(['R1','R2','W','L'],[h['t1'],h['t2'],h['tw'],h['tl']]))
        ids=set(actors.values())|{h['ctrl']}
        require(len(ids)==5 and min(map(int,ids))>0,'actor identities')
        addr={int(h[k],16) for k in ('a0','a1','a2','sem','ad')}
        require(len(addr)==5 and min(addr)>0,'lock identities')
        phases=['both','first','late_wait']
        if case!='cancel_first':
            phases+=['second']
        phases+=['exclusive','late_only'] if case=='sequence' else ['reopened','drained','retry_exclusive']
        phases+=['idle']
        require([r['phase'] for r in rows if r['tag']=='P63G']==phases,'incomplete phases')
        for p in phases:
            idx,r=one('P63G',phase=p)
            first=p in ('first','late_wait')
            second=p=='second'
            require((r['e1'],r['e2'])==('19' if first and arm=='on' else '89','19' if second and arm=='on' else '79'),'priority or restore')
            require([r[k] for k in ('s0','s1','s2')]==[r[k] for k in ('g0','g1','g2')],'slot ownership')
            require(sum(r[k]!='0' for k in ('s0','s1','s2'))==int(r['read_cs']),'slot count')
            if first or second:
                if arm=='on':
                    require(r['wb']==h['a1' if second else 'a0'],'wrong blocker')
                require(r['adm']==h['tw'],'admission')
            if p=='late_wait':
                require(r['lb']==h['ad'],'late bypass')
            if p in ('exclusive','retry_exclusive'):
                require((r['write_cs'],r['read_cs'],r['exclusive'])==('1','0',h['tw']),'exclusion')
            if p in ('idle','drained'):
                require(all(r[k]=='0' for k in ('write_cs','read_cs','s0','s1','s2','g0','g1','g2','adm','exclusive')),'leaked lock')
            if p=='reopened' and case=='cancel_first':
                require([r[k] for k in ('s0','s1','s2')]==[h['t1'],h['t2'],h['tl']] and r['read_cs']=='3','third-slot entry')
        for r in rows:
            if r['tag']=='P63G_ACT':
                require(r['tid']==actors[r['role']],'actor mismatch')
        leaves=[]
        for role in ('R1','R2','L'):
            i,r=one('P63G_ACT',role=role,event='recursive')
            _,dup=one('P63G_ACT',role=role,event='double_release')
            require(r['rc']=='-35' and dup['rc']=='-1','recursion/duplicate release')
            counts['EDEADLK']+=1
            leaves.append(one('P63G_ACT',role=role,event='leave')[0])
        require(leaves==sorted(leaves),'exit order')
        full=[i for i,r in enumerate(rows) if r.get('check')=='full']
        require(len(full)==int(case=='cancel_first'),'capacity phase')
        if full:
            i,r=one('P63G_AUDIT',check='full')
            require(one('P63G',phase='reopened')[0]<i<min(leaves) and r['rc']=='-28' and r['tid']==h['ctrl'],'ENOSPC')
            counts['ENOSPC']+=1
        if case!='sequence':
            i,r=one('P63G_ACT',role='W',event='cancel')
            j,_=one('P63G_ACT',role='W',event='retry')
            require(i<one('P63G',phase='reopened')[0]<one('P63G',phase='drained')[0]<j and r['rc']=='-4','EINTR/retry')
            counts['EINTR']+=1
        counts[arm+':'+case]+=1
    return counts

def replay(data):
    require(hashlib.sha256(data).hexdigest()==PIN,'archive hash')
    counts=Counter()
    hashes=set()
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as t:
        names=[f'measurement/{i:02d}-{arm}.serial.txt' for i in range(1,11) for arm in ('on','off')]
        require(sorted(m.name for m in t if m.name.endswith('.serial.txt'))==sorted(names),'file inventory')
        for name in names:
            raw=t.extractfile(name).read()
            hashes.add(hashlib.sha256(raw).digest())
            serial=raw.decode()
            counts.update(parse(serial,name.split('-')[-1].split('.')[0]))
        require(len(hashes)==20,'duplicate serial')
        for before,after in [('rc=-35','rc=0'),('rc=-28','rc=0'),('rc=-4','rc=0'),('violations=0','violations=1'),('phase=idle','phase=garbled')]:
            require(before in serial,'missing mutation seed')
            try:
                parse(serial.replace(before,after,1),'off')
            except ValueError:
                continue
            raise ValueError('mutation accepted: '+before)
    print(json.dumps(dict(archive=PIN,distinct_archived_serials=20,scope='archival replay only',counts=counts,negative_mutations_rejected=5),indent=2))

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('archive',type=Path)
    replay(cli.parse_args().archive.read_bytes())

