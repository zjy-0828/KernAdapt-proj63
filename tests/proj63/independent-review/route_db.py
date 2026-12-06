#!/usr/bin/env python3
"""Independently replay a six-arm database measurement from boot metadata and serial."""
import argparse
from pathlib import Path
from collections import Counter,defaultdict
from datetime import datetime
from hashlib import sha256
from statistics import median,pstdev
import itertools,math,json,re

ARMS={'plain','coop','pi','legacy','sensor','both'}
RUNNING={'coop','legacy','sensor','both'}
OPTS={'plain':'','coop':'','pi':'','legacy':'','sensor':'--mutex-pi --sensor-only','both':'--mutex-pi'}
def require(test,msg):
    if not test:
        raise ValueError(str(msg))
def one(pattern,txt):
    m=re.findall(pattern,txt,re.M)
    require(len(m)==1,(pattern,m))
    return m[0]
def block(text,name):
    return one(r'^P63DB_'+name+r'_BEGIN\s*\n([\s\S]*?)^P63DB_'+name+r'_END\s*$',text)
def after_decimal(s):return 10**(-len(s.partition('.')[2]))/2
def parse(raw,metadata,planned_initrd):
    data=raw.read_bytes()
    require(sha256(data).hexdigest()==metadata['serial_sha256'],raw)
    t=data.decode('utf-8').replace('\r','')
    require('WARNING: CPU:' not in t and 'Kernel panic' not in t and 'BUG:' not in t,raw)
    # The original UART can interrupt an arbitrary byte of a userspace write.
    t=re.sub(r"\[\s*[0-9]+\.[0-9]{6}\] clocksource:[^\n]*\n","",t)
    a,i=metadata['arm'],metadata['id']
    expected='enabled' if a in RUNNING else 'disabled'
    require(metadata['valid'] and metadata['rc']==0 and metadata['initrd_sha256']==planned_initrd,raw)
    require('P63DB_FAIL' not in t and 'Kernel panic' not in t and 'BUG:' not in t and 'WARNING: CPU:' not in t,raw)
    require(one(r'^P63DB_BOOT id=(\S+) arm=(\S+) cpus=(\S+) clock=(\S+) kernel=(\S+)$',t)==(i,a,'0-3','hpet','6.18.0'),raw)
    require(one(r'^P63DB_SCHED arm=(\S+) state=(\S+) opts=(.*)$',t)==(a,expected,OPTS[a]),raw)
    require(one(r'^P63DB_DONE id=(\S+) arm=(\S+) active=(\S+) final=(\S+) clock=(\S+)$',t)==(i,a,expected,'disabled','hpet'),raw)
    require(t.count('reboot: Power down')==1 and 'sysbench 1.0.20' in t and 'Ver 10.6.7-MariaDB' in t,raw)
    argv=metadata['argv']; cmd=argv[argv.index('-append')+1].split()
    require({f'db.id={i}',f'db.arm={a}','clocksource=hpet'}<=set(cmd),raw)
    require('4,sockets=1,cores=4,threads=1' in argv and argv[argv.index('-accel')+1].startswith('tcg'),argv)
    warm=block(t,'WARM');checksum=block(t,'CHECKSUM');abi=block(t,'ABI')
    require(one(r'^\s*transactions:\s+(\d+)\s+',warm)=='32' and one(r'^\s*total number of events:\s*(\d+)\s*$',warm)=='32',raw)
    for k in ('ignored errors','reconnects'):
        require(one(r'^\s*'+k+r':\s+(\d+)\s+',warm)=='0',raw)
    checks=re.findall(r'^sbtest\.sbtest([1-4])\s+(\d+)$',checksum,re.M)
    require([k for k,_ in checks]==list('1234'),checks)
    require('/lib64/ld-linux-x86-64.so.2' in abi and '/lib/x86_64-linux-gnu/libc.so.6' in abi and '10.6.7-MariaDB-2ubuntu1\t1\t50331648' in abi,abi)
    rowvec=r'2000\s+2000\s+2000\s+2000'
    require(re.search(r'^P63DB_COUNTS phase=initial rows='+rowvec+r' dbpid=\d+$',t,re.M) and re.search(r'^P63DB_COUNTS phase=end rows='+rowvec+r'$',t,re.M),raw)
    r=block(t,'RAW')
    require('Number of threads: 8' in r and 'seed (63063)' in r and 'Latency histogram (values are in milliseconds)' in r,raw)
    nstr,tps=one(r'^\s*transactions:\s+(\d+)\s+\(([.\d]+) per sec\.\)\s*$',r)
    n=int(nstr); require(n==int(one(r'^\s*total number of events:\s*(\d+)\s*$',r)) and n>50,raw)
    ignored=int(one(r'^\s*ignored errors:\s+(\d+)\s+',r))
    require(one(r'^\s*reconnects:\s+(\d+)\s+',r)=='0',raw)
    retry=[tuple(map(int,e)) for e in re.findall(r'P63RETRY id=(\d+) errno=(\d+) count=(\d+)(?=\s|P63|\[|$)',r)]
    require(all(0<=tid<8 and count>0 for tid,errno,count in retry) and sum(c for _,_,c in retry)==ignored and len({(x,y) for x,y,z in retry})==len(retry),retry)
    sql={k:int(one(r'^\s*'+k+r':\s*(\d+)\s*$',r)) for k in ('read','write','other','total')}
    require(sum(sql[k] for k in ('read','write','other'))==sql['total'],(sql,raw))
    # A successful prepared DML with zero affected rows is classified OTHER by the MySQL driver.
    for count,ratio in [(sql['read'],14),(sql['write']+sql['other'],6),(sql['total'],20)]:
        require(n*ratio<=count<=(n+ignored)*ratio,(sql,n,ignored))
    require(sql['other']>=2*n and 0<=sql['write']<=4*(n+ignored),sql)
    time_str=one(r'^\s*total time:\s*([\d.]+)s\s*$',r); secs=float(time_str); rate=float(tps)
    qtot,qps=one(r'^\s*queries:\s+(\d+)\s+\(([.\d]+) per sec\.\)\s*$',r)
    require(int(qtot)==sql['total'] and rate>0 and float(qps)>0,(qtot,qps,n))
    # TPS and QPS share the checkpoint interval. The separate total timer is printed at another instant.
    lo=max(n/(rate+after_decimal(tps)),int(qtot)/(float(qps)+after_decimal(qps)))
    hi=min(n/(rate-after_decimal(tps)),int(qtot)/(float(qps)-after_decimal(qps)))
    require(lo<=hi+1e-12,(n,tps,qtot,qps))
    pairs=re.findall(r'P63CLIENT id=(\d+) commits=(\d+)(?=\s|P63|\[|$)',r,re.M)
    require(len(pairs)==8 and {int(k) for k,_ in pairs}==set(range(8)),pairs)
    v=[int(x[1]) for x in sorted(pairs)];require(sum(v)==n,v)
    avg,sd=one(r'events \(avg/stddev\):\s*([.\d]+)/([.\d]+)',r)
    require(abs(sum(v)/8-float(avg))<=after_decimal(avg)+1e-8 and abs(pstdev(v)-float(sd))<=after_decimal(sd)+1e-8,v)
    bins=[(float(x),int(y)) for x,y in re.findall(r'^\s*([.\d]+)\s*\|\**\s+(\d+)\s*$',r,re.M)]
    require(bins and sum(c for _,c in bins)==n and all(x<y for (x,_),(y,_) in zip(bins,bins[1:])),(len(bins),n))
    def rank(p):
        k=(n*p+50)//100
        return next(b for (b,_),total in zip(bins,itertools.accumulate(nc for _,nc in bins)) if total>=k)
    p99=rank(99);p95=rank(95); p99str=one(r'99th percentile:\s*([.\d]+)',r)
    require(abs(float(p99str)-p99)<=after_decimal(p99str)+0.0005001,(p99str,p99))
    min_ms,avg_ms,max_ms=[float(one(r'^\s*'+k+r':\s*([.\d]+)\s*$',r)) for k in ('min','avg','max')]
    require(0<min_ms<=avg_ms<=max_ms and 0<p95<=p99 and p99<=max_ms*math.exp(math.log(1e8)/2046)+0.006,(min_ms,p99,max_ms))
    begin=float(one(r'^P63DB_MARK name=begin uptime=([.\d]+)$',t));end=float(one(r'^P63DB_MARK name=end uptime=([.\d]+)$',t))
    require(0<begin<end and end-begin+0.02>=secs,(begin,end,secs))
    if a in RUNNING:
        scx=block(t,'SCX')
        mode='off' if a=='sensor' else 'on'
        require(f'Sync path profile=futex user_probes=off actions={mode} switch=all' in scx and 'EXIT: unregistered from user space' in scx,raw)
        require(('MUTEX_PI_TOTAL ' in scx)==(a in {'both','sensor'}),a)
    return dict(block=int(metadata['tag'][:2]),arm=a,n=n,ignored=ignored,errors=retry,sql_total=sql["total"],tps=rate,p95=p95,p99=p99,max=max_ms,min_client=min(v),max_client=max(v),jain=n*n/(8*sum(x*x for x in v)),vector=v,check=checks)

def replay(root,pilot=False):
    plan=json.loads((root/'plan.json').read_text());rows=plan['rows']
    if not pilot:
        require(len(rows)==6 and all(set(row)==ARMS and len(row)==6 for row in rows),rows)
        require(all({row[k] for row in rows}==ARMS for k in range(6)),rows)
        chk=Counter(p for row in rows for p in zip(row,row[1:]));require(len(chk)==30 and set(chk.values())=={1},chk)
    names=[f'{bi:02d}-{pos:02d}-{a}' for bi,row in enumerate(rows,1) for pos,a in enumerate(row,1)]
    folders={p.name for p in root.iterdir() if p.is_dir() and re.match(r'^\d+-\d+-',p.name)}
    require(folders==set(names),(folders^set(names)))
    data=[]; hashes=set();ids=set(); images=defaultdict(set);last=None
    for tag in names:
        p=root/tag;m=json.loads((p/'boot.json').read_text())
        require(m['tag']==tag and m['arm']==tag.split('-',2)[2] and m['id'].endswith('-'+tag) and m['hostcpus']==plan['cpus'],tag)
        require(m['id'] not in ids and m['serial_sha256'] not in hashes,tag);ids.add(m['id']);hashes.add(m['serial_sha256'])
        images['native' if m['arm'] in {'plain','coop'} else 'pi'].add(m['image_sha256'])
        start=datetime.fromisoformat(m['start']);end=datetime.fromisoformat(m['end']);require(start<end and (last is None or last<=start),tag);last=end
        data.append(parse(p/'serial.txt',m,plan['initrd']))
    require(len({tuple(map(tuple,r['check'])) for r in data})==1,'premeasurement data differ')
    if not pilot:
        require(set(images)=={'native','pi'} and all(len(v)==1 for v in images.values()) and len(set.union(*images.values()))==2,images)
    return data
def report(rows):
    med={};compare={}
    for a in sorted({r['arm'] for r in rows}):
        rs=[r for r in rows if r['arm']==a]
        med[a]={k:median(x[k] for x in rs) for k in ('n','tps','p95','p99','max','jain','min_client','max_client')}
    index={(r['block'],r['arm']):r for r in rows}
    for a,b in [('both','plain'),('both','coop'),('both','pi'),('both','legacy'),('both','sensor'),('legacy','pi'),('coop','plain')]:
        diffs={}
        blocks=sorted({r['block'] for r in rows if (r['block'],a) in index and (r['block'],b) in index})
        if not blocks:continue
        for k in ('tps','p95','p99','max','jain'):
            v=[(index[i,a][k]/index[i,b][k]-1)*100 for i in blocks]
            diffs[k]=[round(median(v),4),sum(x>0 for x in v),len(v),[round(x,3) for x in v]]
        compare[f'{a}/{b}']=diffs
    return dict(boots=len(rows),min_client=min(r['min_client'] for r in rows),max_client=max(r['max_client'] for r in rows),events=sum(r['n'] for r in rows),ignored_by_arm={a:sum(r["ignored"] for r in rows if r["arm"]==a) for a in med},sql_total=sum(r["sql_total"] for r in rows),medians=med,paired=compare)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('root',type=Path);ap.add_argument('--pilot',action='store_true');a=ap.parse_args()
    print(json.dumps(report(replay(a.root,a.pilot)),indent=2))
