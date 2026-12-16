"""Reconstruct per-owner read grant publication, wake and lease expiry in trace-only boots."""
from argparse import ArgumentParser
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
from struct import Struct

from general_check import replay

ROW=Struct('<57Q')


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def capture(boot):
    report=replay(boot)
    check(report['rows_ok'] and report['stride']==ROW.size, boot)
    raw=(boot/'rows.bin').read_bytes()
    log=(boot/'serial.log').read_text()
    n=len(raw)//ROW.size
    check(re.findall('P63GRDONE rows=([0-9]+)',log)==[str(n)],boot)
    warm=report['config']['warm']
    meta=json.loads((boot/'identity.json').read_text())
    image=Path(meta['command'][-3])
    spec=json.loads((image.parent/'candidate.json').read_text())
    check(spec['grant_probe'] and sha256(image.read_bytes()).hexdigest()==meta['sha256'][str(image)],image)
    rows=[]
    for i,r in enumerate(ROW.iter_unpack(raw)):
        check(r[0] in (10,18) and r[24]<r[3]<r[10]<min(r[25],r[4]),(boot,i))
        rows.append(dict(boot=boot.name,index=i,id=r[0],loops=r[1],seq=r[2],warm=int(r[2]<warm),
                         attempt=r[3],got=r[4],end=r[10],released=r[11],m_end=r[31],
                         xtry=r[24],xgot=r[25],xdrop=r[26],h_done=r[37],
                         h_wait=r[4]-r[3],x_wait=r[25]-r[24],x_first=int(r[25]<r[4]),
                         handoff=r[4]-r[10]))
    records=re.findall(r'P63GR idx=(\d+) role=(\d+) phase=(\d+) n=(\d+) t=(\d+) prio=(\d+) delay=(\d+) niv=(\d+)$',log,re.M)
    check(len(records)==log.count('P63GR '),boot)
    for fields in records:
        i,who,phase,count,t,prio,delay,niv=map(int,fields)
        check(0<=i<n and who in (0,1) and 0<=phase<5 and count>=1,fields)
        role='lh'[who]
        k=f'{role}{phase}'
        row=rows[i]
        check(k not in row, fields)
        row.update({k:t,k+'prio':prio,k+'delay':delay,k+'niv':niv,k+'n':count})
    for row in rows:
        for k in 'lh':
            have=[k+str(j) in row for j in range(3)]
            check(all(have) or not any(have), (row['index'],k))
            if k+'4' in row:
                lo,hi=(row['end'],row['released']) if k=='l' else (row['got'],row['h_done'])
                check(lo<=row[k+'4']<=hi, (row['index'],k,'grant'))
            if all(have):
                check(k+'4' in row and row[k+'4']<=row[k+'0'], (row['index'],k,'wake'))
                a,b,c=[row[k+str(j)] for j in range(3)]
                lo,hi=(row['end'],row['released']) if k=='l' else (row['got'],row['h_done'])
                check(lo<=a<=b<=c<=hi, (row['index'],k,a,b,c))
                row[k+'_to_wake']=b-a
                row[k+'_niv']=row[k+'1niv']-row[k+'0niv']
                row[k+'_delay']=row[k+'1delay']-row[k+'0delay']
        if 'h3' in row:
            check(row['end']<=row['h3']<=row['got'],row['index'])
            if 'l4' in row:
                row['expiry_from_grant']=row['h3']-row['l4']
    return rows


def main(boots,out):
    cases=defaultdict(list)
    rows=[]
    for boot in boots:
        for row in capture(boot):
            rows.append(row)
            if not row['warm']:
                cases[boot.name,row['id'],row['loops']].append(row)
    out.mkdir(exist_ok=True,parents=True)
    def save(name,items):
        names=list(dict.fromkeys(k for r in items for k in r))
        with (out/name).open('w') as f:
            writer=csv.DictWriter(f,fieldnames=names,lineterminator='\n')
            writer.writeheader()
            writer.writerows(items)
    save('trace.csv',rows)
    summaries=[]
    for (label,i,w),v in cases.items():
        info=dict(boot=label,id=i,loops=w,n=len(v),x_first=sum(r['x_first'] for r in v),
                  l_credits=sum(r.get('l4n',0) for r in v),
                  h_credits=sum(r.get('h4n',0) for r in v),
                  h_regrant_no_local_wake=sum('h3' in r and 'h4' in r and 'h0' not in r for r in v),
                  l_batches=sum('l0' in r for r in v), h_batches=sum('h0' in r for r in v),
                  l_off=sum(r.get('l_niv',0)>0 for r in v),
                  h_expire=sum('h3' in r for r in v),
                  expiry_before_l_wake=sum('h3' in r and 'l1' in r and r['h3']<r['l1'] for r in v))
        for k in ('l_to_wake','l_delay','expiry_from_grant','handoff','h_wait','x_wait'):
            values=[r[k] for r in v if k in r]
            info[k]=median(values) if values else None
        print(*info.values())
        summaries.append(info)
    save('summary.csv',summaries)


if __name__=='__main__':
    a=ArgumentParser(description=__doc__)
    a.add_argument('out',type=Path)
    a.add_argument('boots',type=Path,nargs='+')
    args=a.parse_args()
    main(args.boots,args.out)
