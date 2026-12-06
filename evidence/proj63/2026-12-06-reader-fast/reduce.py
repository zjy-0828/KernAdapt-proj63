"""Validate private calibration and uninstrumented two-arm cold boots."""
import argparse, csv, hashlib, json, re, statistics, sys
from pathlib import Path
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/'tests/proj63/auto-reader-perf-vm'))
from stats import checksum,decode
median=statistics.median

def records(path):
    seen=set()
    for raw in sorted(path.glob('*.serial.txt')):
        stem=raw.name.removesuffix('.serial.txt')
        m=json.loads((path/(stem+'.json')).read_text())
        digest=hashlib.sha256(raw.read_bytes()).hexdigest()
        assert m['rc']==0 and m['sha256']==digest and digest not in seen
        seen.add(digest); s=raw.read_text()
        assert s.count('reboot: Power down')==1 and s.count('P63AP_DONE')==1
        assert m['boot_id']+' clock=hpet' in s and 'online=0-5 clock=hpet rt=-1 period=1000000' in s
        yield stem,m,s

def calibration(path):
    boots=[]
    for stem,m,txt in records(path):
        rows={}
        for block,pos,mode,start,end,n,total in re.findall(r'P63CAL (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)',txt):
            b,p,k,a,z,ops,cs=map(int,(block,pos,mode,start,end,n,total))
            assert k==((0,1,3,2),(1,2,0,3),(2,3,1,0),(3,0,2,1))[b%4][p]
            assert ops==2048 and cs==checksum(0,16,ops) and a<z and (b,k) not in rows
            rows[b,k]=(z-a)/ops
        assert len(rows)==48*4
        vals=[median(rows[b,k] for b in range(48)) for k in range(4)]
        deltas=[median(rows[b,k]-rows[b,k-1] for b in range(48)) for k in (1,2,3)]
        total=median(rows[b,2]-rows[b,0] for b in range(48))
        print(stem,'absolute ns/pair A B C D',*(round(v,2) for v in vals),'paired B-A C-B D-C C-A ns/pair',*(round(v,2) for v in [*deltas,total]),'C-B / C-A',round(100*deltas[1]/total,1))
        boots.append((vals,deltas,total))
    assert len(boots)==3

def uninstrumented(path):
    boots=[]
    for stem,meta,txt in records(path):
        v=decode(txt,{'run_id':meta['boot_id'].split('-')[0],'images':{'on':{'release':'6.18.0'}}},{'arm':'on','stem':stem})
        dd={(r['case'],r['scope'],r['metric']):r['value'] for r in v['metrics']}
        row=[dd[k] for k in [('solo','read','operations_per_second'),('solo','write','operations_per_second'),('latency','writer','p99_wait_ns')]]
        print(stem,*(round(v,2) for v in row))
        boots.append((meta['label'],row))
    assert [r for r,v in boots]==['old','reader-fast','reader-fast','old','old','reader-fast']
    pairs=[]
    for n in (0,2,4):
        z=dict(boots[n:n+2])
        ratio=[100*(a/b-1) for a,b in zip(z['reader-fast'],z['old'])]
        print('block',n//2+1,'delta %',*(round(v,2) for v in ratio))
        pairs.append(ratio)
    print('paired median %',*(round(median(x[i] for x in pairs),2) for i in range(3)))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['cost','ablation']);p.add_argument('path',type=Path)
    a=p.parse_args();(calibration if a.mode=='cost' else uninstrumented)(a.path)
