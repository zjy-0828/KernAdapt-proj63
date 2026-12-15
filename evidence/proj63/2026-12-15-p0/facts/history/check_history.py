#!/usr/bin/env python3
"""复核锁竞赛历史表中的全部有效计数、分位数、时间戳与两份 Mixed 11 串口，仅读。"""
import csv, hashlib, itertools, json, re, statistics, sys
from pathlib import Path
from fractions import Fraction
from io import StringIO

def check(ok, what):
    if not ok:
        raise ValueError(what)
def verify_case(samples, summaries, batch):
    cases=['uncontended','inversion','multiple','cancel','fatal']
    if batch=='mutex-chain':
        cases+=['chain_release','chain_cancel']
    keys=set(itertools.product(('off','on'),cases))
    rawkeys={(r['group'],r['case'],int(r['pair'])) for r in samples}
    check(rawkeys=={(a,b,n) for a,b in keys for n in range(1,21)} and len(samples)==len(rawkeys),'pair/group/case missing, duplicate or out of range')
    check({(r['group'],r['case']) for r in summaries}==keys and len(summaries)==len(keys),'duplicate or incomplete summary')
    for r in samples:
        case=r['case']
        check(r['valid']=='1' and not r['errors'] and r['variant']==r['group'] and r['mode']=='native','unqualified sample')
        check(bool(r['wait_ns'])==(case in cases[:3]),'wait_ns presence differs')
        check(bool(r['gate_to_H_ns'])==(case=='inversion'),'gate_to_H_ns presence differs')
        if case in ('multiple','inversion'):
            check(int(r['wait_ns'])==int(r['H_acquire_ns'])-int(r['H_attempt_ns'])>0,'request timestamp mismatch')
        if case=='inversion':
            check(int(r['gate_to_H_ns'])==int(r['H_acquire_ns'])-int(r['gate_ns'])>0,'gate timestamp mismatch')
    lines=[]
    for r in summaries:
        group,case=r['group'],r['case']
        rows=[x for x in samples if (x['group'],x['case'])==(group,case)]
        check([int(r[x]) for x in ('attempted','valid','failed')]==[20,20,0],'denominator mismatch')
        for col in ('wait_ns','gate_to_H_ns'):
            values=sorted(int(x[col]) for x in rows if x[col])
            pub=[r[col+'_'+x] for x in ('median','p95','max')]
            if not values:
                check(not any(pub),'unexpected time')
                continue
            med=Fraction(values[9]+values[10],2)
            actual=[med,values[18],values[19]]
            check([Fraction(x) for x in pub]==actual,'quantile mismatch')
            lines.append([batch,group,case,col,len(values),float(med),actual[1],actual[2]])
    return lines
def verify_log(b):
    s=b.decode()
    cases=re.findall(r'P63M_END case=(\w+) violations=(\d+)',s)
    check(cases==[(x,'0') for x in ('mutex_rwsem','rwsem_mutex','cancel')],'missing or failed Mixed 11 case')
    values=re.findall(r'P63M case=cancel phase=(\w+) .*? e2=(\d+) .*? bl1=([0-9a-f]+) blh=([0-9a-f]+)',s)
    states=[(k,int(v),bool(int(l,16)),bool(int(h,16))) for k,v,l,h in values if k in ('base','middle','chain','cancelled','transfer')]
    check(states==[('base',89,False,False),('middle',59,True,False),('chain',19,True,True),('cancelled',59,True,False),('transfer',89,False,False)],'wrong remaining wait or e2')
    return [v[1] for v in states]
def run(root):
    source=json.loads(Path(__file__).with_name('sources.json').read_text(encoding='utf8'))
    for row in source['files']:
        b=(root/row['path']).read_bytes()
        check(hashlib.sha256(b).hexdigest()==row['sha256'],'hash mismatch: '+row['path'])
    print('Pinned file hashes OK:',len(source['files']))
    for batch in ('mutex-chain','stage2'):
        d=root/'evidence/proj63'/('2026-12-06-'+batch)
        rows,stats=[list(csv.DictReader(StringIO((d/k).read_text(encoding='utf8')))) for k in ['samples.csv','summary.csv']]
        lines=verify_case(rows,stats,batch)
        print(batch,len(rows),'rows;',len(stats),'summary groups;',len(lines)*3,'quantile/max values OK')
        for line in lines: print(*line)
        bad=[rows[:-1],rows[:-1]+rows[:1],[dict(r,wait_ns='1') if i==1 else r for i,r in enumerate(rows)]]
        for x in bad:
            try: verify_case(x,stats,batch)
            except ValueError: continue
            raise ValueError('accepted damaged sample')
        print(batch,'rejected missing/duplicate/timestamp mutations: 3/3')
    for case in ('container-boot','measurement'):
        b=(root/'log/mixed/docker-11'/case/'01-11.serial.txt').read_bytes()
        print('Mixed11',case,verify_log(b))
        try: verify_log(b.replace(b'e2=59 ',b'e2=89 '))
        except ValueError: print('rejected e2 mutation')
        else: raise ValueError('accepted damaged serial')
if __name__=='__main__':
    if len(sys.argv)!=2: raise SystemExit('Usage: python3 check_history.py /path/to/contest')
    run(Path(sys.argv[1]))
