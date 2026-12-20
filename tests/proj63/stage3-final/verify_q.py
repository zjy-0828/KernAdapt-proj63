"""Q independent raw-archive replay. Python 3.9+, standard library."""
import hashlib,json,re,sys,zipfile
from pathlib import Path
from fractions import Fraction as F
from statistics import median as med

def sha(b):
    return hashlib.sha256(b).hexdigest()
def check(x,where):
    if not x:
        raise ValueError(where)
def hashes(b):
    lines=b.decode().splitlines()
    d={k:h for h,k in (x.split(maxsplit=1) for x in lines)}
    check(len(d)==len(lines),'duplicate manifest')
    return d

z=zipfile.ZipFile(sys.argv[1])
files=hashes(z.read('SHA256SUMS'))
check(set(files)|{'SHA256SUMS'}==set(z.namelist()) and len(z.namelist())==len(files)+1,'members')
for k,h in files.items():
    check(sha(z.read(k))==h,k)
check(files['final-q/protocol.md']=='c3e988e5237cbfdcd9a8d479dd3a93104c3e91cc5817edbdcfaf179b07f56aa1','protocol')
check(z.read('final-q/01.rc').strip()==b'0' and z.read('final-q/01.log').strip().endswith(b'PASS'),'status')
kernels={}
for a in 'NWRP':
    path='qbuild/P' if a=='P' else 'press03-'+a
    h=hashes(z.read(path+'/files.sha256'))
    kernels[a]=h['bzImage']
    for f in ['.config','ka3_pressure.c','rwsem.c','rwbase_rt.c','rtmutex.c']:
        check(h[f]==files[path+'/'+f],path+'/'+f)
for f in ['.config','ka3_pressure.c','rwbase_rt.c','rtmutex.c']:
    check(files['press03-R/'+f]==files['qbuild/P/'+f],f)
check(kernels['P']=='46ee01b4bf92c2ed543b1189031646d426c3d4d529d51ccf1d2939bae7e91647','Q')
orders='NWPR WRNP RPWN PNRW PNRW RPWN WRNP NWPR RP PR PR RP'.split()
rows={}
env=set()
seen=set()
last=0
wall=[]
for i,order in enumerate(orders,1):
    mode=3 if i<=8 else 2
    for a in order:
        name=f'{i:02}-{a}'
        base=f'final-q/boots/{name}/'
        read=lambda f:z.read(base+f)
        js=lambda f:json.loads(read(f+'.json'))
        run,ident,mono=map(js,['result','identity','monotonic'])
        check(run['ok'] and not run['exit'] and all(run[k]==v for k,v in ident.items() if k!='ok') and
              not read('stderr.log') and run['cpus']==6 and run['kernel']==kernels[a],name)
        check(mono['boot']==run['boot'] and mono['clock']=='CLOCK_MONOTONIC' and last<mono['start']<mono['end'],name)
        last=mono['end']
        cmd=run['cmd'].copy()
        check(cmd[cmd.index('-append')+1].endswith(f'ka_pressure={mode}') and 'pc,accel=kvm' in cmd,name)
        check(cmd[cmd.index('-kernel')+1].endswith(('/qbuild/P' if a=='P' else '/press03-'+a)+'/bzImage'),name)
        cmd[cmd.index('-kernel')+1]=''
        cmd[cmd.index('-append')+1]=cmd[cmd.index('-append')+1][:-1]
        env.add(tuple(run[k] for k in ('boot','bios','initrd','qemu'))+tuple(cmd))
        qmp=[json.loads(x) for x in read('qmp.jsonl').splitlines()]
        replies={x['id']:x['return'] for x in qmp if 'return' in x}
        events=[x for x in qmp if 'event' in x]
        check([x['event'] for x in events]==['RESUME','SHUTDOWN'] and replies[3]['enabled'],name)
        start,end=[x['timestamp']['seconds']*10**9+x['timestamp']['microseconds']*1000 for x in events]
        if not run['start']<=start<end<=run['end']:
            wall.append(name)
        pins={str(x['thread-id']):2+2*x['cpu-index'] for x in replies[4]}
        before,after=map(js,['schedstat.before','schedstat.after'])
        check(sorted(pins.values())==[2,4,6,8,10,12] and set(pins)<set(before)==set(after) and len(before)==7,name)
        cpu=0
        for tid,b in before.items():
            c=after[tid]
            check(b['affinity']==c['affinity']==[pins.get(tid,0)],name)
            cpu+=int(c['schedstat'].split()[0])-int(b['schedstat'].split()[0])
        s=read('serial.log')
        seen.add(sha(s))
        check(s.count(b'KA_PRESSURE END')==s.count(b'KA_GUEST_DONE')==1 and b'Switched to clocksource kvm-clock' in s and
              not re.search(rb'WARNING:|BUG:|unstable|RT throttling activated|Oops:|Kernel panic|Call Trace:',s),name)
        get=lambda tag:[list(map(int,x.split())) for x in re.findall(b'KA_PRESSURE '+tag+b' ([^\r\n]+)',s)]
        check(f'KA_PRESSURE BEGIN {mode} {int(a!="N")} {int(a in "RP")} 950000 1000000 '.encode() in s,name)
        out={'cpu':cpu}
        solo=get(b'SOLO')
        check(len(solo)==(32 if i<=8 else 0),name)
        if i<=8:
            for op,k in enumerate(('read','write')):
                batch=[x for x in solo if x[0]==op]
                check([x[1] for x in batch]==list(range(16)),name)
                out[k]=F(32768*10**9,sum(x[2] for x in batch))
        hh=get(b'H')
        check(len(hh)==1024*(5 if mode==3 else 4),name)
        for j in range(0 if mode==3 else 1,5):
            h=[x for x in hh if x[0]==j]
            check([x[1] for x in h]==list(range(1024)),name)
            vals=sorted(x[4]-x[3] for x in h)
            check(min(vals)>=0,name)
            for pct in (50,95,99):
                out[f'H{j}.{pct}']=vals[(pct*1024-1)//100]
            out[f'H{j}.end']=sorted(max(x[5],x[13],x[15]) for x in h)[1013]
            for m in range([1,0,2,2,2][j]):
                out[f'H{j}.M{m}']=sorted(x[13+2*m] for x in h)[1013]
        roles=get(b'ROW')
        windows=get(b'WINDOW')
        check([x[0] for x in windows]==list(range(0 if mode==3 else 4,12)),name)
        check(len(roles)==sum(x[1]+3 for x in windows),name)
        for j,n,mix,pace,slow,t,cut,drain in windows:
            rr=[x for x in roles if x[0]==j]
            check(n==[2,2,2,2,2,1,2,2,3,3,8,8][j] and cut-t==(250000000 if j<4 else 2000000000),name)
            check([x[1] for x in rr]==list(range(n+3)),name)
            check(all(x[8]==int(x[11]>=cut) and t<=x[10]<cut and x[10]<=x[11]<=x[12]<=drain for x in rr),name)
            c=[x[6]+x[7] for x in rr]
            w=rr[-1]
            for key,val in dict(W0=c[-3],W1=c[-2],W2=c[-1],read=sum(c[:-3]),write=sum(c[-3:]),
                                zero=c[:-3].count(0),tail=rr[-3][16],peak=w[14]-w[13],pending=w[8],
                                lag=max(w[11]-cut,0),first=w[6],second=w[7]).items():
                out[f'w{j}.{key}']=val
        rows[i,a]=out
check(len(seen)==40 and len(env)==1,'environment')
print('manifest entries',len(files),'images',kernels,'wall exceptions',wall)
def col(a,k,idx=range(1,13)):
    return [rows[i,a][k] for i in idx if (i,a) in rows and k in rows[i,a]]
def ratios(a,b,k,idx=range(1,13)):
    return [F(rows[i,a][k],rows[i,b][k]) for i in idx if (i,b) in rows and k in rows[i,a]]
def pct(x):
    return f'{float(x-1):+.4%}'
for a in 'NWRP':
    blocks=[i for i in range(1,13) if (i,a) in rows and any(k.endswith('.W2') and v==0 for k,v in rows[i,a].items())]
    flatten=lambda f:[v for (i,k),r in rows.items() if k==a for key,v in r.items() if key.endswith('.'+f)]
    print(a,'zero blocks',blocks,'n/zero/min/first/second/peak/pending/lag/readerzero',len(flatten('W2')),flatten('W2').count(0),min(flatten('W2')),min(flatten('first')),min(flatten('second')),max(flatten('peak')),sum(flatten('pending')),max(flatten('lag')),sum(flatten('zero')))
    if a=='P':
        check(min(flatten('W2'))>0 and max(flatten('peak'))<=60000000 and not sum(flatten('zero')),'Q service')
    if a=='R':
        check(len(blocks)>=2,'R repeat')
for b,ks in [('N',['H0.99']),('W',['H0.99']),('R',['H0.M0','H0.end','w1.tail','w4.tail','w1.W0','w4.W0','read','write'])]:
    for k in ks:
        v=ratios('P',b,k)
        check(len(v)==(12 if k.startswith('w4.') else 8),k)
        m=med(v)
        print('Q/'+b,k,len(v),pct(m),pct(min(v)),pct(max(v)), 'leave-one-out',pct(sorted(v)[len(v)//2-1]),pct(sorted(v)[len(v)//2]))
        check(m<=F(7,10) if b!='R' else m>=F(4,5) if k in ['w1.W0','w4.W0','read','write'] else m<=F(6,5),k)
for j in range(12):
    key=f'w{j}.'
    for a in 'RP':
        vals=lambda f:col(a,key+f)
        print(j,a,'W2 n zero min med peak pending lag W0 W1 reader tail',len(vals('W2')),vals('W2').count(0),min(vals('W2')),med(vals('W2')),max(vals('peak')),sum(vals('pending')),max(vals('lag')),med(vals('W0')),med(vals('W1')),med(vals('read')),med(vals('tail')))
    print('Q/R',j,*[pct(med(ratios('P','R',key+f))) for f in ['W0','W1','read','write','tail']])
for k in ['H0.50','H0.95','H0.99','H0.M0','H0.end','H1.99','H2.99','H3.99','H4.99','read','write','cpu']:
    ids=range(1,9)
    print(k,*[round(float(med(col(a,k,ids))),2) for a in 'NWRP'],*[pct(med(ratios('P',a,k,ids))) for a in 'NWR'])
for j in [1,4]:
    key=f'w{j}.'
    for i in range(1,9 if j==1 else 13):
        print(j,i,*[rows[i,a][key+k] for k in ('W2','tail') for a in 'RP'])
    for positive in [False,True]:
        ids=[i for i in range(1,9 if j==1 else 13) if bool(rows[i,'R'][key+'W2'])==positive]
        print('window',j,'R served',positive,ids,'Q W2 counts',col('P',key+'W2',ids),
              'W0 tail',pct(med(ratios('P','R',key+'tail',ids))),
              'W2 vs R',pct(med(ratios('P','R',key+'W2',ids))) if positive else 'undefined')
for ids in [range(1,9),range(9,13)]:
    print('w4 W0 tail',ids,pct(med(ratios('P','R','w4.tail',ids))))
print('PASS engineering only')
