"""Decode CPU1 switches within R0's physical read-unlock path."""
from pathlib import Path
import argparse, collections, csv, hashlib, json, math, re

def decode(raw):
    meta=json.loads(raw.with_name(raw.name.replace(".serial.txt",".json")).read_text())
    assert meta["rc"]==0 and hashlib.sha256(raw.read_bytes()).hexdigest()==meta["sha256"]
    args=meta["cmd"]
    assert args[:3]==["taskset","-c","12,14,16,18,20,22"]
    assert args[args.index("-smp")+1]=="6,sockets=1,cores=6,threads=1"
    text = raw.read_text()
    boot_id=args[args.index("-append")+1].split("proj63.boot_id=")[1].split()[0]
    assert text.count("P63AP_BOOT id="+boot_id+" ")==1 and text.count("P63AP_END id="+boot_id+" clock=hpet")==1
    assert text.count("reboot: Power down") == 1 and "P63AP_DONE" in text
    exits, reads, waits, switches = {}, {}, {}, collections.defaultdict(list)
    for line in text.splitlines():
        if match := re.search(r"P63RD EXIT (.*)", line):
            i, *st = map(int,match.group(1).split())
            assert i not in exits
            exits[i] = st
        if match := re.search(r"P63RD SW (.*)", line):
            i, *sw = map(int,match.group(1).split())
            assert sw[0] == len(switches[i])
            switches[i].append(sw)
        if match := re.search(r"P63AP L (.*)", line):
            i, gate, req, got, rel, live, cs, ms, me, msum = map(int,match.group(1).split())
            waits[i] = (req, got)
        if match := re.search(r"P63AP LR (.*)", line):
            i,r,held,beg,pre,post,prio,cs = map(int,match.group(1).split())
            if not r:
                reads[i] = (pre,post,prio)
    assert set(exits)==set(waits)==set(reads)==set(range(1024))
    rows=[]
    for i,(before,after,bdec,adec,n) in sorted(exits.items()):
        req,got = waits[i]
        pre,post,prio = reads[i]
        assert pre<=before<=after<=bdec<=adec<=post and len(switches[i])==n
        outgoing=[sw for sw in switches[i] if sw[2:]==[1,2,89,54] and before<=sw[1]<=bdec and sw[1]<got]
        pairs=[(x[1],y[1]) for x in outgoing for y in switches[i] if x[1]<=y[1]<=bdec and y[1]<got and y[2:]==[2,1,54,89]]
        in_guard=sum(x[0]>=before and x[1]<=after for x in pairs)
        rows.append(dict(boot=raw.name,i=i,wait_ns=got-req,preunlock_prio=prio,guard_start_ns=before,guard_end_ns=after,before_count_ns=bdec,after_count_ns=adec,edges=n,observed_deboost_switch=int(bool(outgoing)),completed_medium_before_count=int(bool(pairs)),completed_medium_inside_guard=int(bool(in_guard)),longest_medium_interval_ns=max((b-a for a,b in pairs),default=0)))
    return rows

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('raw',nargs='+',type=Path);p.add_argument('--csv',type=Path)
    a=p.parse_args(); allrows=[]
    assert len({hashlib.sha256(f.read_bytes()).hexdigest() for f in a.raw})==len(a.raw)
    for raw in a.raw:
        rows=decode(raw);allrows+=rows
        sample=sorted(rows,key=lambda x:(x['wait_ns'],x['i']))[math.ceil(.99*len(rows))-1]
        print(raw.name, len(rows), 'boosted',sum(r['preunlock_prio']==19 for r in rows),'switched',sum(r['observed_deboost_switch'] for r in rows),'M ran before count',sum(r['completed_medium_before_count'] for r in rows),'M ran inside guard',sum(r['completed_medium_inside_guard'] for r in rows),'p99 row',sample)
    if a.csv:
        with a.csv.open('w') as out:
            w=csv.DictWriter(out,fieldnames=allrows[0]);w.writeheader();w.writerows(allrows)
