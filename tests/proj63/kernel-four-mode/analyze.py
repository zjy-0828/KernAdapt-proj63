"""Replay the original eight semantic checks before extracting per-actor wait times."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mutex-vm'))
from analyze import decode, check_case, check_chain, CASES, CHAIN_CASES

ORDERS=[['plain','coop','both','pi'],['coop','pi','plain','both'],
        ['pi','both','coop','plain'],['both','plain','pi','coop']]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def table(path, rows):
    with path.open('x', newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(run,out):
    manifest=json.loads((run/'manifest.json').read_text())
    require(manifest['rows']==ORDERS and not manifest['pilot'], 'fixed 16 cold boots')
    rows=[]; loads=[]; seen=set();cases=list(CASES)+list(CHAIN_CASES)+['chain_retry']
    for block,arms in enumerate(ORDERS,1):
        for arm in arms:
            stem=f'{block:02d}-{arm}'
            raw=(run/(stem+'.serial.txt')).read_bytes()
            meta=json.loads((run/(stem+'.json')).read_text())
            digest=sha256(raw).hexdigest()
            scx=arm in ('both','coop'); pi=arm in ('both','pi')
            require(meta['arm']==arm and meta['block']==block and meta['boot_id']==manifest['id']+'-'+stem and
                    meta['exit']==0 and not meta['errors'] and meta['complete'] and meta['attached']==scx and
                    digest==meta['sha256'] and digest not in seen and
                    meta['cmd'][:3]==['taskset','-c',manifest['host_cores']], 'identity/status '+stem)
            seen.add(digest)
            s=raw.decode().replace('\r','')
            require(s.count('reboot: Power down')==1 and
                    f"ROUTE_DONE id={meta['boot_id']} arm={arm} active={'enabled' if scx else 'disabled'} final=disabled" in s,
                    'graceful shutdown')
            rec,errors=decode(s)
            require(not errors and len(rec['start'])==len(rec['complete'])==1,'fixture records')
            start=rec['start'][0]
            require(start['mode']=='native' and start['pi_config']==str(int(pi)) and start['critical_iters']=='250000'
                    and start['medium_iters']=='12000000' and start['cpus']=='4','workload')
            require([r['case'] for r in rec['begin']]==[r['case'] for r in rec['end']]==cases and
                    all(r['in_lock']==r['violations']=='0' for r in rec['end']), 'all eight complete')
            for case in cases:
                evs=[e for e in rec['event'] if e['case']==case]
                rule=check_chain if case.startswith('chain_') else check_case
                require(not rule(case, evs, pi, {'mode':'native'}),'original semantic oracle '+case)
                index={(e['role'],e['name']):e for e in evs}
                waits=[]
                if case=='inversion': waits=[('H','attempt','acquired')]
                elif case=='multiple': waits=[('H','attempt','acquired'),('W','attempt','acquired')]
                elif case=='chain_release': waits=[('H','attempt_A','acquired_A'),('L1','attempt_B','acquired_B')]
                else: continue
                for role,first,last in waits:
                    a=index[role,first]; z=index[role,last]
                    require(a['tid']==z['tid'] and a['lock_id']==z['lock_id'] and a['ns']<z['ns'],'wait identity/time')
                    rows.append(dict(block=block,arm=arm,case=case,role=role,tid=a['tid'],lock_id=a['lock_id'],
                                     request_ns=a['ns'],acquire_ns=z['ns'],wait_us=(z['ns']-a['ns'])/1000))
            before,after=[list(map(int,re.search(r'^CPU_'+label+r' cpu +(.*)$',s,re.M)[1].split()))
                          for label in ('BEGIN','END')]
            diff=[b-a for a,b in zip(before[:8],after[:8])]
            require(min(diff)>=0 and sum(diff)>0,'guest jiffies monotonic')
            busy=sum(diff)-diff[3]-diff[4]
            loads.append(dict(block=block,arm=arm,busy_ticks=busy,total_ticks=sum(diff),
                              guest_busy_pct=100*busy/sum(diff)))
    summaries=[]
    for arm in ORDERS[0]:
        for case in ('inversion','multiple','chain_release'):
            sub=[r for r in rows if r['case']==case and r['arm']==arm]
            worst=max(sub,key=lambda r:r['wait_us'])
            maxima=[max(r['wait_us'] for r in sub if r['block']==b) for b in range(1,5)]
            summaries.append(dict(arm=arm,case=case,cold_boots=4,wait_intervals=len(sub),
                                  median_boot_worst_us=median(maxima),observed_worst_us=worst['wait_us'],
                                  worst_block=worst['block'],worst_role=worst['role'],worst_tid=worst['tid']))
    out.mkdir(parents=True,exist_ok=False)
    table(out/'waits.csv',rows);table(out/'summary.csv',summaries);table(out/'cpu.csv',loads)
    print('16/16 boots; 128/128 fixture cases; 80 named waits; guests on '+manifest['host_cores'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('matrix',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();main(a.matrix,a.out)
