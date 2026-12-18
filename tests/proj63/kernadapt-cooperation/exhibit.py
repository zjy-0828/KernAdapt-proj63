#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rebuild the offline exhibit and standalone figures from checked CSV tables."""
import argparse
import csv
from collections import defaultdict
from hashlib import sha256
from html import escape
import json
import math
from pathlib import Path
from statistics import median
import re

HERE=Path(__file__).resolve().parent
DATA=HERE.parents[2]/'evidence/proj63/2026-12-18-kernadapt-cooperation'
LABELS={
    'chain':'撤销后的双锁链','quiet':'安静单锁交接','periodic':'周期性高优先级请求','hot':'共享热数据',
    'r8-ext':'rwsem · 普通后台','r9-ext':'线程态 rwlock · 普通后台',
    'r8-fifo':'rwsem · FIFO 后台','r9-fifo':'线程态 rwlock · FIFO 后台',
    'residual':'新负载 · 双锁链','handoff':'新负载 · 仅普通交接','short':'新负载 · 短临界区',
    'clients':'新负载 · 持续客户','long-read':'新负载 · 长读段','fifo-read':'新负载 · FIFO 干扰',
    'idle-read':'新负载 · 安静读者'}
METRICS={
    't.wait.p50':('请求等待 P50','ms',1e6),'t.wait.p95':('请求等待 P95','ms',1e6),
    't.wait.p99':('请求等待 P99','ms',1e6),'t.wait.maximum':('单次启动最慢等待','ms',1e6),
    't.owner.p50':('L 工作段 P50','ms',1e6),'t.M_finish.p50':('M 完成 P50','ms',1e6),
    'm.ordinary_rate':('普通请求完成速率','次/s',1),'m.throughput':('全部请求完成速率','次/s',1),
    'm.same_pct':('同 vCPU 交接率','%',1),
    't.ordinary_wait.p50':('普通等待 P50','ms',1e6),'t.ordinary_wait.p99':('普通等待 P99','ms',1e6),
    't.H_wait.p99':('H 等待 P99','ms',1e6),'m.M_rate':('M 完成速率','份/s',1),
    'm.M_max_gap':('后台最长无进展间隔','ms',1e6),
    't.R0_work_wall.p50':('R0 工作段 P50','ms',1e6),'t.R1_work_wall.p50':('R1 工作段 P50','ms',1e6),
    't.M0_finish.p50':('M0 完成 P50','ms',1e6),'t.M1_finish.p50':('M1 完成 P50','ms',1e6),
    't.tail.p50':('末读段到写者获锁 P50','ms',1e6),
    'm.cpu':('参与线程 CPU 总量','s',1e9),'m.helper_cpu':('辅助线程 CPU','ms',1e6),
    'm.switches':('任务切换','次',1),'m.migrations':('任务迁移','次',1),
    'm.jobs':('实际派工','次',1),'a.write':('持锁者加片写入','次',1),
    'a.nest_dsq':('定向 DSQ 提交','次',1),'a.peer_grants':('附加读者服务','次',1)}
MATRIX={'k':['K1/K2','K1/K3','K5/K4','K0/K1','K2/K4','K3/K4','K0/K4','K0/K2','K0/K3','K1/K5'],
        'r':['O/C','F/L','F/O','F/C','L/C'],'a':['A/C','A/B','B/C']}


def check(v,name):
    if not v:
        raise ValueError(name)


def load_csv(path):
    with path.open(encoding='utf-8',newline='') as f:
        yield from csv.DictReader(f)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def number(s):
    return float(s) if s else None


def add_tables(home,tables,control=False):
    rows=defaultdict(list)
    for v in load_csv(home/'differences.csv'):
        if v['metric'] in METRICS:
            k=v['scene'],v['metric'],v['pair']
            check(int(v['block'])==len(rows[k])+1,'unexpected block '+str(k))
            rows[k].append([number(v[s]) for s in ('benchmark','treatment','change')])
    for v in load_csv(home/'pairs.csv'):
        n,m,p=v['scene'],v['metric'],v['pair']
        if m not in METRICS:
            continue
        kind='a' if control else 'r' if n.startswith('r') else 'k'
        z=tables.setdefault(n,dict(kind=kind,metrics={}))
        a=z['metrics'].setdefault(m,{})
        vals=rows.pop((n,m,p))
        nonzero=[b[2] for b in vals if b[2] is not None]
        check(len(vals)==12 and len(nonzero)==int(v['n']) and p not in a and p in MATRIX[kind],
              'pair count or identity')
        for only,col in (([r[0] for r in vals],'benchmark'),([r[1] for r in vals],'treatment'),
                         (nonzero,'median')):
            check((median(only) if only else None)==number(v[col]),'median mismatch')
        a[p]=dict(rows=vals,unit=v['unit'],gate=v['qualified'],mid=number(v['median']))
    check(not rows,'paired result absent')
    for n,z in tables.items():
        check(n in LABELS and z['metrics'],'unknown scene')
        # Identical zeros still matter for resource use. Leave their relative
        # effect undefined. Absent counters are not made to look like zeros.
        z['metrics']={m:z['metrics'][m] for m in METRICS if m in z['metrics']}


def witnesses(data):
    w=data/'witness'
    def subset(name,boot='chain-K4'):
        return [{k:v for k,v in r.items() if v!=''} for r in load_csv(w/(name+'.csv'))
                if r['boot']==boot]
    rounds=[]
    timeline=subset('timeline')
    samples=subset('mutex')
    for sample in samples:
        seq=[x for x in timeline if x['index']==sample['index']]
        check(int(sample['index'])==len(rounds) and all(sample[s]=='1' for s in
              ('write','dsq','switch','got','x_got_cpu','x_switch_cpu')),'chain record')
        check(seq[0]['label']=='l_held' and seq[-1]['label']=='x_b_drop','episode boundary')
        for key in ('bridge','write','nest_plan','nest_dsq','x_switch','x_got','m_start','m_end'):
            check(sum(t['label']==key for t in seq)==1,'unique marker '+key)
        ordered=['x_block','h_block','h_return','write','nest_dsq','l_drop','m_start',
                 'm_end','x_switch','x_got','x_drop','x_b_drop']
        times=[next(int(r['ns']) for r in seq if r['label']==m) for m in ordered]
        check(times==sorted(times) and sample['after_x']==sample['after_l']=='120' and
              sample['prio_x']==sample['prio_l']=='19','unmatched explanatory sequence')
        rounds.append(dict(record=sample,events=seq))
    check(len(rounds)==8 and sum(len(r['events']) for r in rounds)==len(timeline),'rounds')
    peer=subset('peer','r8-both-C')[0]
    peers=[r for r in load_csv(w/'boots.csv') if re.fullmatch('r[89]-.+-C',r['boot'])]
    check(len(peers)==22 and peer['action']=='2' and peer['primary_prio']=='19' and peer['peer_prio']=='120','reader proof')
    return dict(rounds=rounds,actors=subset('actors'),boot=subset('boots')[0],peer=peer,peers=peers)


def historical(data):
    lines=(data/'freeze/six-replay.txt').read_text().splitlines()
    cases=[]
    for line in lines:
        hit=re.search(r'\s([FL])\s+([\d,.]+)\s+([\d,.]+)\s+\+([\d.]+%)\s+12/12$',line)
        if hit:
            cases.append(hit.groups())
    check(len(cases)==6,'missing historical reference')
    return cases


def artifact_data(data,results,ctl):
    tables={}
    hashes={'witness/'+n+'.csv':digest(data/'witness'/(n+'.csv'))
            for n in ('timeline','peer','actors','mutex','boots')}
    for d in results:
        add_tables(d,tables)
        label='report' if len(results)==1 else d.name
        for f in ('pairs.csv','differences.csv'):
            hashes[label+'/'+f]=digest(d/f)
    chosen=[]
    if ctl:
        add_tables(ctl,tables,True)
        for f in ('pairs.csv','differences.csv','decisions.csv'):
            hashes['control-report/'+f]=digest(ctl/f)
        keys=('scene','block','arm','chosen','verdict','applied_next','service','jobs','reason',
              'reasons','profile_ns','decision_and_guard_ns','confirmation_ns','basis_serial','serial')
        chosen=[{k:r[k] for k in keys} for r in load_csv(ctl/'decisions.csv') if r['phase']=='blocks']
        check(len(chosen)==252 and set(tables)==set(LABELS),'partial control data')
    order=[r for r in load_csv(data/'analyses/chain-order.csv') if r['phase']=='blocks']
    counts={a:sum(int(r['M_between_same_cpu']) for r in order if r['arm']==a) for a in ('K2','K4')}
    check(len(order)==72 and all(int(r['n'])==1024 for r in order),'chain comparison incomplete')
    hashes['analyses/chain-order.csv']=digest(data/'analyses/chain-order.csv')
    hashes['freeze/six-replay.txt']=digest(data/'freeze/six-replay.txt')
    return dict(**witnesses(data),historical=historical(data),order=counts,tables=tables,decisions=chosen,
                labels=LABELS,metrics=METRICS,pairs=MATRIX,hashes=hashes)

INK='#102c3d'
TEAL='#006963'
NAVY='#244a76'
RUST='#a33d1e'
SUB='#496473'
HAIR='#cbd7d7'
MINT='#e0f3ee'
PAPER='#f7f8f4'


def label(x,y,text='. ',size=20,color=INK,weight=400,anchor='start',extra=''):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
            f'font-weight="{weight}" text-anchor="{anchor}" {extra}>{escape(str(text))}</text>')


def box(x,y,w,h,color,radius=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"/>'


def line(x1,y1,x2,y2,color=HAIR,width=1,dash=''):
    more=f' stroke-dasharray="{dash}"' if dash else ''
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="{color}" stroke-width="{width}"{more}/>')


def svg(title,desc,items,w=1600,h=900):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-labelledby="title desc" lang="zh-CN" xml:lang="zh-CN">\n'
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(desc)}</desc>\n'
            '<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif" '
            'style="font-variant-numeric:tabular-nums">\n'+'\n'.join(items)+'\n</g></svg>\n')


def chain_figure(data):
    tab=data['tables']['chain']['metrics']
    left,right=[tab[m]['K1/K2'] for m in ('t.wait.p50','t.M_finish.p50')]
    check(all(t['gate']=='1' for t in (left,right)),'unqualified primary')
    head='单开 LockBoost，普通等待者更早获锁，后台任务更晚完成'
    summary=(f"双锁链 12 对中，X 等待 P50 的配对中位降幅为 {left['mid']:.2f}%，"
             f"M 完成 P50 的配对中位增幅为 {-right['mid']:.2f}%。")
    cover=[box(0,0,1600,900,PAPER),box(64,53,7,25,TEAL),
           label(86,74,'KernAdapt    /    机制消融                         同一条双锁链   ·   K1 → K2',21,TEAL,650),
           label(1536,74,'Linux 6.18    ·    6 vCPU KVM',21,SUB,500,'end'),
           label(64,145,head,46,INK,700),
           label(66,194,'每行一对独立冷启动。横轴是各次启动内 1,024 个正式请求或工作单元的中位数，单位 ms。',23,SUB)]
    largest=max(v for t in (left,right) for pair in t['rows'] for v in pair[:2])/1e6
    bound=math.ceil(largest/5)*5
    for i,(series,title,badge,color) in enumerate([
         (left,'X 从请求 A 到取得 A',f"等待缩短 {left['mid']:.2f}%",TEAL),
         (right,'M 从收到任务到计算完成',f"完成推迟 {-right['mid']:.2f}%",RUST)]):
        x=64+746*i
        cover.extend([box(x,230,726,543,'white',16),label(x+27,280,title,27,INK,650),
                      label(x+698,280,badge,25,color,700,'end')])
        axis=x+87
        wide=413
        def point(v):
            return round(axis+v*wide/bound,3)
        for tick in range(0,bound+1,5):
            px=point(tick)
            cover.extend([line(px,338,px,748,HAIR,1),label(px,324,tick,17,SUB,500,'middle')])
        cover.extend([label(x+26,324,'组',17,SUB),label(x+593,324,'K1 ○',18,NAVY,650,'end'),
                      label(x+692,324,'K2 ◆',18,color,650,'end')])
        for j,(a,b,_) in enumerate(series['rows']):
            y=360+33.5*j
            A,B=a/1e6,b/1e6
            ax,bx=point(A),point(B)
            cover.extend([label(x+27,y+6,f'{j+1:02}',17,SUB),
                          line(ax,y,bx,y,color,3),
                          f'<circle cx="{ax}" cy="{y}" r="6" fill="white" stroke="{NAVY}" stroke-width="3"/>',
                          f'<path d="M{bx} {y-8}l8 8-8 8-8-8z" fill="{color}"/>',
                          label(x+593,y+6,f'{A:.3f}',18,NAVY,500,'end'),
                          label(x+692,y+6,f'{B:.3f}',18,color,550,'end')])
    cover.extend([label(64,821,'K1 为仅观测，K2 只增加有界时间片。变化先在各区组内用 K1 作分母，再取 12 个百分比的中位数。',22,INK,500),
                  label(64,862,'来源   report/differences.csv    ·    chain    ·    t.wait.p50    /    t.M_finish.p50                     固定工作量，不能推断持续后台公平性。',18,SUB)])
    return svg(head,summary,cover)


def human_table(head,rows):
    return ('<div class="scroll"><table><thead><tr>'+''.join(
        '<th scope="col">'+escape(x)+'</th>' for x in head)+'</tr></thead><tbody>'+
        ''.join('<tr>'+''.join('<td>'+escape(str(t))+'</td>' for t in row)+'</tr>' for row in rows)+
        '</tbody></table></div>')


def static_content(data):
    cases=['mutex · 优先级反转','mutex · 多等待者','mutex · 双锁链','rwsem · 写者',
           'rwsem · 双读者','线程态 rwlock · 混合竞争']
    parts={'history':human_table(['场景','配置','原生 P99（µs）','本项目 P99（µs）','配对降幅'],
               [[label,*r] for label,r in zip(cases,data['historical'])])}
    parts['peer_table']=human_table(['场景','rwsem 写片 / 轮','线程态 rwlock 写片 / 轮'],
        [[label,*['{peer} / {n}'.format(**next(r for r in data['peers'] if r['boot']==f'r{j}-{code}-C'))
                  for j in (8,9)]] for code,label in (
           ('quiet','无干扰'),('left','只干扰第一侧'),('right','只干扰第二侧'),('both','普通双侧'),
           ('fifo','FIFO 双侧'),('short','短读段'),('early','早退'),('signal','信号到达'),
           ('third','匿名第三人'),('fifo_short','短读段加 FIFO'),('budget','任务预算 1%'))])
    parts['ledger']=human_table(['数据文件','SHA-256'],sorted(data['hashes'].items()))
    parts['first']=human_table(['相对 µs','来源','事件','owner','waiter','前值','后值'],
            [[f"{int(v['relative_ns'])/1000:.3f}",v['origin'],v['label'],
             *[v.get(k,'—') for k in ('owner','waiter','before','after')]]
             for v in data['rounds'][0]['events']])
    parts['actors']=human_table(['任务','TID','出生时间 ns','基础优先级','初始 vCPU'],
                        [[r[k] for k in ('role','tid','birth','normal','cpu')] for r in data['actors']])
    parts['paired']=chain_figure(data)
    parts['order']=f"{data['order']['K4']:,}"
    parts['cost']=str(data['order']['K2'])
    return parts


def generate(path,d):
    template=(HERE/'exhibit.html').read_text(encoding='utf-8')
    content=static_content(d)
    for name in ('css','js'):
        content[name]=(HERE/('exhibit.'+name)).read_text(encoding='utf-8')
    content['json']=json.dumps(d,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    for key,inset in content.items():
        marker='@@'+key+'@@'
        check(template.count(marker)==1,'missing field '+key)
        template=template.replace(marker,inset)
    check('@@' not in template,'incomplete exhibit')
    path.mkdir(exist_ok=False,parents=True)
    (path/'index.html').write_text(template,encoding='utf-8')
    (path/'lockboost.svg').write_text(content['paired'],encoding='utf-8')
    print('Exhibit',len(d['tables']),'workloads,',len(d['decisions']),'formal decisions',
          digest(path/'index.html'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--data',type=Path,default=DATA)
    p.add_argument('--preview',type=Path,nargs='+',help='partial local rehearsal only')
    a=p.parse_args()
    generate(a.out,artifact_data(a.data,a.preview or [a.data/'report'],
                                  None if a.preview else a.data/'control-report'))
