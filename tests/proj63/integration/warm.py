"""Historical warm256 only: recompute each paired ratio from 12 raw serials."""
import hashlib, json, re
from statistics import median
from fractions import Fraction as F
from pathlib import Path

HASH = '06e1c0c8ead4621dee017fc385a2c56feba9f4271496fecfa2eb902c35111f72'
BASE = 'log/performance/warm256/raw/'
ORDERS = ['eu', 'ue'] * 3
def need(cond, reason):
    if not cond:
        raise ValueError(reason)
def sha(b): return hashlib.sha256(b).hexdigest()
def keys(b):
    need(sha(b)==HASH, 'wrong log manifest')
    out={}
    for l in b.decode().splitlines():
        h,p=l.split('  ',1)
        if p.startswith(BASE) and (p.endswith('.serial') or p[len(BASE):] in ('plan.json','summary.json')):
            need(p not in out,'ambiguous warm path')
            out[p]=h
    need(set(out)=={BASE+x for x in ('plan.json','summary.json')} | {
        BASE+f'{i:02}-{n}-{a}-a1.serial' for i,order in enumerate(ORDERS,1) for n,a in enumerate(order,1)},'warm paths')
    return out

def parse(path, raw, h):
    need(sha(raw)==h, 'warm digest '+path)
    ref={'path':path,'sha256':h}
    if path==BASE+'plan.json':
        p=json.loads(raw)
        need(p['admitted_groups']==ORDERS and p['admitted_sizes_bytes']==[262144],'historical plan')
        return dict(ref,orders=ORDERS,size=262144)
    if path==BASE+'summary.json':
        s=json.loads(raw)
        need(s['p99_evaluated'] is False and s['product_qualified'] is False,'historical evaluation scope')
        return dict(ref,p99_evaluated=False,product_qualified=False)
    tag=Path(path).stem
    arm=tag.split('-')[2]
    ls=raw.decode().splitlines()
    def one(prefix):
        matches=[x for x in ls if x.startswith(prefix)]
        need(len(matches)==1, 'missing or duplicate '+prefix)
        return matches[0]
    def kv(s):
        fields=[k.split('=',1) for k in s.split() if '=' in k]
        need(len(fields)==len(dict(fields)), 'duplicate field')
        return {k:int(v) for k,v in fields if re.fullmatch(r'-?\d+',v)}
    need(one('PC_START ').endswith('-'+tag+' '+arm) and one('PC_DONE ').endswith('-'+tag+' '+arm+' disabled'),'arm/boot')
    need(one('FIXTURE_DONE')=='FIXTURE_DONE' and one('SETUP_GATE_DECISION ').startswith('SETUP_GATE_DECISION status=pass '),'completion')
    need(one('FILE_TOTAL ')=='FILE_TOTAL n=136 request_bytes=262144 verified_read_bytes=35651584','file size')
    need(not any(re.search(r'unstable|Oops:|Kernel panic|BUG:|WARNING: CPU:',x,re.I) for x in ls),'health')
    for phase in ('before','after'):
        need(one('GUEST_CLOCK '+phase+' ').endswith(' tsc'),'clock')
        need(one('PC_'+phase.upper()+' ').split()[-1]==('enabled' if arm=='u' else 'disabled'),'SCX')
        need(one('AFFINITY_VERIFY stage='+phase+' ').split()[2:8]==['preset=A','H=0','L=1','W=2','BG0=2','BG1=2'],'affinity')
    fixture,=[x.split()[0] for x in ls if x.endswith('  /fixture')]
    rr=[(i,kv(x)) for i,x in enumerate(ls,1) if x.startswith('FIXTURE_ROW ')]
    need([(x['mode'],x['seq']) for i,x in rr]==[(m,k) for m,n in enumerate((8,128)) for k in range(n)],'request sequence')
    need(all(x['wait_ns']>0 and x['restored']==20 and x['donate']==(-81 if x['mode'] else 20)
             and x['helped']==int(x['mode'] and arm=='u') for _,x in rr),'request identity')
    cs=sha(','.join(str(x['checksum']) for _,x in rr).encode())
    wait=sorted(x['wait_ns'] for _,x in rr[8:])
    windows=[one('FIXTURE_MODE mode='+m+' ') for m in ('0','1')]
    neg,pos=map(kv,windows)
    need((neg['n'],pos['n'])==(8,128) and all(x['wall_ns']>0 and x['cpu_ns']>0 for x in (neg,pos)),'mode denominator')
    m={'p99_ns':wait[126],'cpu_ns_pos':pos['cpu_ns'],'cpu_ns_both':pos['cpu_ns']+neg['cpu_ns'],
       'bg_work_neg':min(neg['bg0_work'],neg['bg1_work']),'wall_ns_neg':neg['wall_ns'],'bg1_gap_ns_neg':neg['bg1_maxgap']}
    need(min(m.values())>0,'metric positivity')
    out=dict(ref,fixture=fixture,checksum_vector=cs,requests=[rr[0][0],rr[-1][0]],
             windows=[ls.index(x)+1 for x in windows],metrics=m)
    if arm=='u':
        rows=[one(p) for p in ('ORDINARY_FAIR_TOTAL ','ORDINARY_DEFERRED_TOTAL ','ORDINARY_PENDING_CLOCK_TOTAL ')]
        out['accounting_lines']=[ls.index(x)+1 for x in rows]
        out['accounting']=[kv(rows[0])['requested'],kv(rows[1])['acted'],kv(rows[2])['valid'],kv(rows[2])['rejected']]
    return out

def aggregate(entries):
    tab={x['path']:x for x in entries}
    need(len(tab)==len(entries)==14,'warm total')
    need(tab[BASE+'plan.json']['orders']==ORDERS and tab[BASE+'plan.json']['size']==262144,'plan scope')
    need(tab[BASE+'summary.json']['product_qualified'] is False and tab[BASE+'summary.json']['p99_evaluated'] is False,'no promotion')
    pairs=[]; ids=set(); discrep=[]
    for i,order in enumerate(ORDERS,1):
        x={a:tab[BASE+f'{i:02}-{n}-{a}-a1.serial'] for n,a in enumerate(order,1)}
        for a,t in x.items(): ids.add((t['fixture'],t['checksum_vector']))
        e,u=x['e']['metrics'],x['u']['metrics']
        need(u['bg1_gap_ns_neg']>u['wall_ns_neg'],'raw gap cannot be a clipped in-window measure')
        if x['u']['accounting'][0]!=x['u']['accounting'][2]: discrep.append(i)
        pairs.append(dict(p99=F(u['p99_ns'],e['p99_ns']),cpu_per_request=F(u['cpu_ns_pos'],e['cpu_ns_pos']),
                     combined_cpu=F(u['cpu_ns_both'],e['cpu_ns_both']),slow_bg_rate_neg=F(u['bg_work_neg']*e['wall_ns_neg'],e['bg_work_neg']*u['wall_ns_neg']),
                     raw_bg1_gap_neg=F(u['bg1_gap_ns_neg'],e['bg1_gap_ns_neg'])))
    need(len(ids)==1 and discrep==[3,4,5],'identity/observed counter mismatch')
    answer={k:[f'{float(median([p[k] for p in pairs])):.6f}',sum(p[k]<1 for p in pairs)] for k in pairs[0]}
    need(answer=={'p99':['0.169203',6],'cpu_per_request':['0.942873',5],'combined_cpu':['0.946135',6],
                  'slow_bg_rate_neg':['0.755412',6],'raw_bg1_gap_neg':['7.141513',0]},str(answer))
    return answer
