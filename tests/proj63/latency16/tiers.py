"""Independently check the guest serial progress windows, including drain."""
import argparse
import csv
import json
from pathlib import Path
import re

from general_check import replay
from series import order, sha


def check(ok, why):
    if not ok:
        raise ValueError(why)


def parse(s, tag):
    for f in re.findall(r'P63TIERS '+tag+' (.*)',s):
        yield {k:v if k in ('lock','op') else int(v) for k,v in (a.split('=') for a in f.split())}


def inspect(root, required=()):
    plan=json.loads((root/'plan.json').read_text())
    arms=''.join(plan['images'])
    check(set(required) <= set(arms),'required arm missing')
    order_list=order(arms,len(plan['order']))
    check(order_list==plan['order'] and 'p63.tiers=1' in plan['params'].split(), 'plan')
    expected=[f'{j:02}-{a}' for j,w in enumerate(order_list,1) for a in w]
    done=[json.loads(z) for z in (root/'outcomes.jsonl').read_text().splitlines()]
    check([(x['name'],x['rc']) for x in done]==[(k,0) for k in expected],'missing or failed boot')
    fixtures=set()
    rows=[]
    cases=[]
    for name in expected:
        arm=name[-1]
        image=Path(plan['images'][arm])
        p=root/name
        meta=json.loads((p/'identity.json').read_text())
        check(meta['command'][-3]==str(image) and meta['command'][-1].endswith(' '+plan['params'])
              and meta['sha256'][str(image)]==plan['sha256'][arm]==sha(image),'binary')
        fixtures.add(sha(image.with_name('fair.c')))
        audit=replay(p,True)
        check(audit['rows_ok'] and audit['config']['pi']==('00000' if arm=='N' else '11111'),p)
        s=(p/'serial.log').read_text()
        configured=int(arm!='N')
        check(s.count('P63TIERS BEGIN half_ns=1000000000 lead_ns=20000000 hold_us=8 '
                      f'sem_pi={configured} typed_pi={configured} cutoff=acquire offsets=end')==1
              and s.count('P63TIERS DONE')==1,p)
        records=list(parse(s,'row'))
        summary=list(parse(s,'case'))
        check(len(records)==20 and len(summary)==4 and 'P63TIERS partial' not in s,p)
        for j,(k,n) in enumerate((('rwsem',0),('rwsem',2),('typed',0),('typed',2))):
            group=records[j*5:j*5+5]
            for cpu,v in enumerate(group,1):
                fifo=(10,50,50,50,25)[cpu-1]
                check((v['lock'],v['readers'],v['cpu'],v['fifo'],v['op']) ==
                      (k,n,cpu,fifo,'R' if 1<cpu<=1+n else 'W'),v)
                check(v['base']==v['final']==99-fifo and not v['bad_prio'] and v['post']<=1
                      and v['max_ns']==max(v['max1_ns'],v['max2_ns']) and
                      v['all_max_ns']>=max(v['max_ns'],v['post_max_ns']),v)
                check(v['last_drop_ns']>=v['last_got_ns'] and
                      (v['last_got_ns']>=0)==bool(v['post']) and
                      (v['post_max_ns']>0)==bool(v['post']) and
                      (v['max1_ns']>0)==bool(v['first']) and
                      (v['max2_ns']>0)==bool(v['second']),v)
                if cpu in (1,5):
                    check(v['lead']==v['cross_start']==0 and
                          v['all_max_ns']==max(v['max_ns'],v['post_max_ns']),v)
                rows.append(dict(boot=name,arm=arm,**v))
            c=summary[j]
            low,mid=group[0],group[-1]
            both=all(v['first'] and v['second'] for v in (low,mid))
            loaded=all(v['first'] and v['second'] and v['lag_ns']<20000000 for v in group[1:4])
            check((c['lock'],c['readers'],c['both'],c['loaded'],c['restored'],c['exclusive'],
                   c['timeout'])==(k,n,both,loaded,1,1,0),c)
            check(all(c[label+'_'+period]==v[period] for label,v in (('low',low),('mid',mid))
                      for period in ('first','second','post')),c)
            # Both low workers must start within the length of the lead
            # period. Late and empty windows stay in the results.
            timely=max(v['lag_ns'] for v in (low,mid)) < 20000000
            passed=bool(loaded and timely and both)
            cases.append(dict(boot=name,arm=arm,**c,timely=int(timely),passed=int(passed),
                         low_max_ns=low['all_max_ns'],
                         mid_max_ns=mid['all_max_ns'],high_max_ns=max(x['all_max_ns'] for x in group[1:4])))
    check(len(fixtures)==1,'changed fair.c')
    for k,table in [('cases',cases),('rows',rows)]:
        with (root/('tiers-'+k+'.csv')).open('w') as f:
            w=csv.DictWriter(f,fieldnames=list(table[0]),lineterminator='\n')
            w.writeheader()
            w.writerows(table)
    for a in arms:
        v=[c for c in cases if c['arm']==a]
        print(a, 'both',sum(c['both'] for c in v),'of',len(v),'loaded',sum(c['loaded'] for c in v),
              'timely',sum(c['timely'] for c in v),'pass',sum(c['passed'] for c in v),
              'worst ms including drain (10/25/50)',
              *[round(max(c[k+'_max_ns'] for c in v)/1e6,3) for k in ('low','mid','high')])

    failed=[(c['boot'],c['lock'],c['readers']) for c in cases
            if c['arm'] in required and not c['passed']]
    check(not failed, f'unmet progress in {failed}')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--require',nargs='+',default=[],help='require simultaneous progress on these arms')
    args=p.parse_args()
    inspect(args.root,args.require)
