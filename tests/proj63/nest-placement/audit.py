"""Join private lock identity, select_cpu and the first independent sched_switch."""
import csv
import hashlib
import json
import re
import sys
from pathlib import Path


def require(test, reason):
    if not test:
        raise ValueError(reason)


def one(rows, reason):
    require(len(rows) == 1, reason)
    return rows[0]


def inspect(text, *, idle_prev=False):
    require(text.count("ROUTE_DONE id=module arm=coop active=enabled final=disabled")==1 and "reboot: Power down" in text, "clean shutdown")
    trace = text.split("# entries-in-buffer/entries-written: ")
    require(len(trace)==2, "one trace")
    counts=re.match(r'(\d+)/(\d+)',trace[1])
    require(counts and counts[1]==counts[2], "complete trace")
    lines = trace[1].splitlines()
    actors = re.findall(r'^PLACEMENT i=(\d+) tid=(\d+) pid=(\d+) addr=([0-9a-f]+) fallback=(\d+)\s*$', text, re.M)
    require([a[0] for a in actors]==list(map(str,range(1,9))), "ordered attempts")
    require(len({a[1:3] for a in actors})==1 and len({a[3] for a in actors})==2, "one waiter two locks")
    scopes=set()
    outcomes=[]
    past=-1
    for n,tid,pid,addr,fallback in actors:
        i=int(n)
        require(addr==actors[(i-1)%2][3] and int(fallback)==((i-1)//2)%2, "fixture lock and mask")
        start=one([j for j,s in enumerate(lines) if f'NREQ i={i} tid={tid} addr={addr}' in s], "request identity")
        stop=one([j for j,s in enumerate(lines) if f'NACQ i={i} cpu=' in s], "acquisition")
        require(past<start<stop, "ordered lifetime")
        past=stop
        select=one([j for j in range(start+1,stop) if 'NEST tid=' in lines[j]], "one decision per request")
        parse=re.search(r'NEST tid=(\d+) addr=([0-9a-f]+) scope=([0-9a-f]+) anchor=(\d+) selected=(\d+) reason=(\d+)',lines[select])
        require(parse and parse[1]==tid and parse[2]==addr,"decision lock/actor")
        scope,anchor,selected,reason=parse[3],int(parse[4]),int(parse[5]),int(parse[6])
        scopes.add(scope)
        require(any(f'prev_comm=P63nest prev_pid={tid} prev_prio=120 prev_state=S' in s for s in lines[start+1:select]), "blocked witness")
        switches=[s for s in lines[select+1:stop] if f'next_comm=P63nest next_pid={tid} next_prio=120' in s]
        require(switches,"first actual run")
        cpu=int(re.search(r'\[(\d+)\]',switches[0])[1])
        if int(fallback):
            valid = reason == 1 and selected in (2, 3) and cpu in (2, 3)
        else:
            valid = (reason == 0 and selected == cpu == 1 or
                     idle_prev and reason == 5 and selected == cpu == 2)
        require(anchor == 1 and valid, "anchor/mask/actual")
        outcomes.append([i,tid,addr,scope,reason,anchor,selected,cpu])
    require(len(scopes)==1 and '0' not in scopes,"address space")
    return outcomes


if __name__ == '__main__':
    root=Path(sys.argv[1])
    writer=csv.writer(sys.stdout)
    writer.writerow("boot request tid addr scope reason anchor selected first_cpu".split())
    for boot in sorted(root.iterdir()):
        meta=json.loads((boot/'boot.json').read_text())
        raw=(boot/'serial.txt').read_bytes()
        require(meta['exit']==0 and hashlib.sha256(raw).hexdigest()==meta['serial_sha'],"serial digest")
        for row in inspect(raw.decode()):
            writer.writerow([boot.name,*row])
