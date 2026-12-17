"""Build release tables from qualified, independently replayed cold-boot matrices."""
import argparse
import csv
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
from statistics import median
from comparison import CASES
from candidate import LAB, ROOT, SELECTED, compose
from series import order
from verify_images import verify

EVIDENCE=ROOT/'evidence/proj63/2026-12-16-latency'
STUDIES=('brief','final','extra','stress','readerorder','mutexowner','accept')
PRIMARY={1:'stress',2:'stress',6:'accept',9:'accept',14:'accept',17:'accept'}
ASSIST={12:'stress',20:'accept'}
METRICS=('p50','p95','p99','max')
LARGE=4800000

def check(ok,why):
    if not ok:
        raise ValueError(why)

def digest(path):
    h=sha256()
    with path.open('rb') as f:
        while buf:=f.read(1024*1024):
            h.update(buf)
    return h.hexdigest()

def read(file):
    with file.open() as f:
        return list(csv.DictReader(f))

def save(path,rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)

def index(rows,fields):
    result={tuple(r[k] for k in fields):r for r in rows}
    check(len(rows)==len(result),'duplicate keys')
    return result

def change(sample,base,test,k):
    a=[int(t[base][k]) for t in sample]
    b=[int(t[test][k]) for t in sample]
    values=[100*(x-y)/x for x,y in zip(a,b,strict=True)]
    ordered=sorted(values)
    return dict(base_median_ns=median(a),test_median_ns=median(b),
                median_pct=median(values),improved=sum(z>0 for z in values),
                ties=values.count(0),blocks=len(values),
                iqr_pct=median(ordered[6:])-median(ordered[:6]),
                worst_pct=min(values),best_pct=max(values),
                ratio_of_medians_pct=100*(median(a)-median(b))/median(a),
                each_pct=' '.join(map(str,values)))

def table(label,profile,root=LAB,prefix='',archived=True):
    run=root/(prefix+label+'12')
    stats=run.with_name(run.name+'-stats')
    screen=root/(prefix+label+'-check-stats')
    replay=root/('independent-'+prefix+label)
    study=EVIDENCE/label
    q=json.loads((stats/'qualification.json').read_bytes())
    plan=json.loads((run/'plan.json').read_bytes())
    arms=''.join(plan['images'])
    check(q['complete'] and q['run']['blocks']==12 and q['run']['plan']==plan,label)
    check(plan['order']==order(arms,12) and q['screen']['plan']['order']==[arms,arms[::-1]],'design')
    for field in ('sha256','launcher','params','images','protocol'):
        check(q['screen']['plan'][field]==plan[field],field)
    check(q['paired_sha256']==digest(stats/'paired.csv') and
          q['gaps_sha256']==digest(screen/'gaps.csv'),'stats changed')
    images=verify(plan)
    check(images['N']['arm']=='N' and images['P']['arm']=='P','N/P')
    chosen='NPF'+('L' if 'L' in arms else '')
    for arm in chosen:
        opts=images[arm]['fixture']['options']
        check(opts.get('SEPARATE_LINES') and not opts['EVENTS'] and
              opts['SERVICE']==(3 if arm=='L' else 0),'unexpected fixture')
        check(q['run']['signatures'][arm]['pi']==('00000' if arm=='N' else '11111'),'switches')
        if arm in 'FL':
            check(images[arm]['candidate']==profile,label+' substituted core')
    sig=q['run']['signatures']['N']
    check((sig['warm'],sig['n'],sig['u'])==(256,1024,10000),'sampling budget')
    if archived:
        for source in (stats/'levels.csv',stats/'checked.csv',stats/'paired.csv',
                       screen/'gaps.csv',replay/'timing.csv'):
            check(read(source)==read(study/source.name),str(source))
        check(plan==json.loads((study/'run-plan.json').read_bytes()),'plan differs')
    cells=read(stats/'checked.csv')
    check(all(r['valid']=='True' and not r['errors'] for r in cells),'structural failure')
    levels=index(read(stats/'levels.csv'),['id','loops','arm'])
    boots=index(cells,['id','loops','arm','block'])
    pairs=index(read(stats/'paired.csv'),['id','loops','base','test','metric'])
    gates=index(read(replay/'timing.csv'),['id','loops','base','test'])
    qualified={(str(r['id']),str(r['loops']),r['base'],r['test']):r['formal_ready']
               for r in q['comparisons']}
    check(set(gates)==set(qualified) and
          all((r['timing_pass']=='True')==qualified[k] for k,r in gates.items()),'independent gate')
    stages=sorted({(i,l) for i,l,_ in levels},key=lambda a:tuple(map(int,a)))
    time_rows=[]
    contrast=[]
    for i,l in stages:
        case=int(i)
        lock,scene=CASES[case]
        if sig.get('extra_medium') and case in (2,3,10,18):
            scene+='＋M0'
        meta=dict(study=label,id=case,lock=lock,case=scene,loops=int(l),med=sig['med'],
                  idle='poll' if 'idle=poll' in plan['params'] else 'default',
                  primary=int(PRIMARY.get(case)==label and int(l)==LARGE),
                  service_focus=int(ASSIST.get(case)==label and int(l)==LARGE))
        sample=[{a:boots[i,l,a,str(j)] for a in chosen} for j in range(1,13)]
        row=meta.copy()
        for a in 'NPFL':
            level=levels.get((i,l,a))
            for k in METRICS:
                col=a+'_'+k+'_ns'
                row[col]=''
                if a not in chosen:
                    continue
                expected=12*(1024 if int(l) else 10000)
                check(int(level['boots'])==12 and int(level['samples'])==expected,'counts')
                fun=max if k=='max' else median
                value=fun(int(x[a][k]) for x in sample)
                check(value==float(level[k]),'level mismatch')
                row[col]=value
        time_rows.append(row)
        for a,b in combinations(chosen,2):
            g=gates[i,l,a,b]
            for k in METRICS:
                r=pairs[i,l,a,b,k]
                v=change(sample,a,b,k)
                for name,x in v.items():
                    check(x==r[name] if name=='each_pct' else x==float(r[name]),
                          f'{label} {case} {l} {a}{b} {k} {name}')
                contrast.append(dict(**meta,base=a,test=b,metric=k,**v,
                    **{key:g[key] for key in ('timing_pass','bad_gap','bad_pre_clock','bad_run_clock')}))
    info=dict(study=label,arms=arms,measured=sum(int(r['n']) for r in cells),
              stages=len(cells),resolved=sum(r['clock']=='True' for r in cells),
              within_5pct=sum(r['stable']=='True' for r in read(screen/'gaps.csv')),
              repeats=len(read(screen/'gaps.csv')),passed=sum(qualified.values()),comparisons=len(gates),
              toolchain=images['N']['toolchain'].split('LINUX_COMPILER')[-1].strip().strip(chr(34)),params=plan['params'])
    return time_rows,contrast,info,plan

def pct(value):
    f=float(value)
    if f==0:return '0.00%'
    return (f'{f:+.4f}' if abs(f)<.005 else f'{f:+.2f}').replace('-','−')+'%'

def us(ns):
    return f'{float(ns)/1000:.2f}'

def summary(times,changes,service=False):
    target='L' if service else 'F'
    focus='service_focus' if service else 'primary'
    selected=ASSIST if service else PRIMARY
    refs='NFL' if service else 'NPF'
    labels=['原生锁时延','默认版时延','服务版时延','相对原生降幅','启用服务降幅'] if service else [
        '原生锁时延','集成版时延','最终优化版时延','相对原生降幅','本轮新增降幅']
    lines=['| 锁类型 | 测试场景 | '+' | '.join(labels)+' |','|---|---|---:|---:|---:|---:|---:|']
    rows={v['id']:v for v in times if v[focus]}
    values=index([v for v in changes if v[focus]],['id','base','test','metric'])
    for i in selected:
        r=rows[i]
        def shift(a,m):
            v=values[i,a,target,m]
            return pct(v['median_pct'])+('' if v['timing_pass']=='True' else '＊')
        row=[r['lock'],r['case']]
        row+=[' / '.join(us(r[a+'_'+m+'_ns']) for m in ('p50','p99')) for a in refs]
        row+=[' / '.join(shift(a,m) for m in ('p50','p99')) for a in refs[:2]]
        lines.append('| '+' | '.join(row)+' |')
    return '\n'.join(lines)+'\n'

def distribution(times,changes):
    out=['# 主场景与辅助服务的完整分布','',
        '每个数值都含 12 靴。时延单位为 µs，顺序为 P50 / P95 / P99 / 全局最大值。'
        '前三项是靴内分位数的跨靴中位数。每个单元各含 12,288 条计时。'
        '区组配对百分比为正表示缩短，负表示延长。＊ 表示该对照至少一项计时条件未过。','']
    for kind,flag,arms,comparisons in (
        ('冻结版','primary','NPF',('NP','NF','PF')),
        ('双干扰与可选服务','service_focus','NPFL',('NP','NF','PF','NL','FL'))):
        levels=[r for r in times if r[flag]]
        pairs=index([r for r in changes if r[flag]],['id','base','test','metric'])
        out+=['## '+kind,'','| 场景 · 来源 | '+' | '.join(arms)+' |',
              '|---|'+'---:|'*len(arms)]
        def title(r):
            return f"{r['lock']} {r['case']} · [{r['study']}](../{r['study']}/all.md)"
        for r in levels:
            values=[' / '.join(f"{r[a+'_'+m+'_ns']/1000:.3f}" for m in METRICS) for a in arms]
            out+=['| '+title(r)+' | '+' | '.join(values)+' |']
        out+=['','所有降幅按同一区组先算后汇总。P99 另给出改善组数、四分位距、最坏组及两组中位数直接相除的结果。'
              '最坏值为数值最小的降幅。末列与配对降幅可能异号。','',
              '| 场景 | 对照 | P50 降幅 | P95 降幅 | P99 降幅 | P99 改善 | P99 四分位距（百分点） | P99 最坏 | P99 中位数直比 |',
              '|---|---|---:|---:|---:|---:|---:|---:|---:|']
        for r in levels:
            for a,b in comparisons:
                group=[pairs[r['id'],a,b,m] for m in METRICS[:3]]
                e=group[-1]
                flagmark='' if e['timing_pass']=='True' else '＊'
                out+=['| '+ ' | '.join([r['lock']+' '+r['case'],a+'→'+b+flagmark]+
                    [pct(x['median_pct']) for x in group]+
                    [str(e['improved'])+'/12',f"{e['iqr_pct']:.2f}",pct(e['worst_pct']),
                     pct(e['ratio_of_medians_pct'])])+' |']
        out+=['']
    out+=['[每个区组的变化与极值配对](key-effects.csv) · [原始精度（ns）](key-cases.csv) · [总报告](../README.md)','']
    return '\n'.join(out)

def qualified_table(changes,matrix):
    out=['# 冻结版与原生的计时资格','',
         '每个批次的资格按同一场景、同一工作量、同一对实现计算。资格适用于 P50、P95、P99 和最大值。'
         '下表的 N→F 和 P→F 仅统计三种目标锁。全批另计同批其他对照与 rt_mutex。','',
         '| 批次 | 同版 P50 通过 | 正式分辨率通过 | 全批通过 | N→F 通过 | P→F 通过 |',
         '|---|---:|---:|---:|---:|---:|']
    data=[r for r in changes if r['metric']=='p99' and r['test']=='F' and r['lock']!='rt_mutex']
    def count(rows):
        return str(sum(r['timing_pass']=='True' for r in rows))+'/'+str(len(rows))
    for x in matrix:
        name=x['study']
        row=[f'[{name}](../{name}/all.md)',f"{x['within_5pct']}/{x['repeats']}",
             f"{x['resolved']}/{x['stages']}",f"{x['passed']}/{x['comparisons']}"]
        row+=[count([r for r in data if r['base']==a and r['study']==name]) for a in 'NP']
        out+=['| '+' | '.join(row)+' |']
    out+=['','## 所有达到门槛的三类锁 N→F 结果','',
          '一行对应一个通过的原生对照，保留加速和退化。不同批次的中优任务次数、空闲策略和工具链见[批次表](quality.csv)。'
          'P→F 的资格独立判定。＊ 仅供描述。没有共同通过的配对不能将两列相减。','',
          '| 批次 | 编号与场景 | 每名持有者递推 | N→F P50 | N→F P99 | P99 改善组 | P→F P99 |',
          '|---|---|---:|---:|---:|---:|---:|']
    ix=index(changes,['study','id','loops','base','test','metric'])
    for r in data:
        if r['base']!='N' or r['timing_pass']!='True':
            continue
        key=(r['study'],r['id'],r['loops'])
        p=ix[key+('P','F','p99')]
        out+=['| '+' | '.join([r['study'],str(r['id'])+' '+r['lock']+' '+r['case'],f"{r['loops']:,}",
               pct(ix[key+('N','F','p50')]['median_pct']),pct(r['median_pct']),str(r['improved'])+'/12',
               pct(p['median_pct'])+('' if p['timing_pass']=='True' else '＊')])+' |']
    out+=['','[含所有未通过项的完整对照](effects.csv)中，bad_gap 为重复性不合格的臂，bad_pre_clock 为预检分辨率不合格的臂，'
          'bad_run_clock 为正式分辨率不合格的区组号。对应批次的 checked.csv 与 gaps.csv 可定位原始启动。'
          '完整分布见 [latency.csv](latency.csv)。[返回总报告](../README.md)','']
    return '\n'.join(out)

def generate(dest,studies,prefix='',archived=True):
    dest.mkdir(exist_ok=True,parents=True)
    profile=compose(SELECTED,32,True)
    check(profile==json.loads((EVIDENCE/'checks/selected-core.json').read_bytes()),'frozen release')
    levels=[];effects=[];matrix=[];plans={}
    for name in studies:
        t,p,m,plan=table(name,profile,prefix=prefix,archived=archived)
        levels.extend(t);effects.extend(p);matrix.append(m);plans[name]=plan
        print(name,m['measured'],m['passed'],'/',m['comparisons'])
    save(dest/'latency.csv',levels)
    save(dest/'effects.csv',effects)
    save(dest/'quality.csv',matrix)
    (dest/'qualified.md').write_text(qualified_table(effects,matrix))
    if {'stress','accept'}<=set(studies):
        check(plans['stress']['sha256']==plans['accept']['sha256'],'unmatched primary binaries')
        check(plans['stress']['params'].replace('0xf1e5e4e','0x124240')==plans['accept']['params'],
              'unmatched primary workload')
        picks=[r for r in levels if r['primary'] or r['service_focus']]
        check(len(picks)==8,'incomplete primary results')
        save(dest/'key-cases.csv',picks)
        (dest/'distribution.md').write_text(distribution(levels,effects))
        save(dest/'key-effects.csv',[r for r in effects if r['primary'] or r['service_focus']])
        (dest/'primary.md').write_text(summary(levels,effects)+
            '\n单位 µs，每格为 P50 / P99。正值是配对等待降幅，负值表示更慢。＊ 表示计时资格未通过。'
            '两项 mutex 来自 stress，四项读写锁来自 accept。详情见 [验收报告](../README.md)。\n')
        (dest/'service.md').write_text(summary(levels,effects,True)+
            '\n单位 µs，每格为 P50 / P99。服务使用额外的 FIFO50 任务。＊ 表示计时资格未通过。'
            'rwsem 来自 stress，线程锁来自 accept。两项都是双干扰。\n')

if __name__=='__main__':
    app=argparse.ArgumentParser(description=__doc__)
    app.add_argument('dest',type=Path)
    app.add_argument('--studies',nargs='+',choices=STUDIES,default=STUDIES)
    app.add_argument('--prefix',default='',help='an independent replay, with its own results')
    args=app.parse_args()
    check(not args.prefix or re.fullmatch('[a-zA-Z0-9-]+',args.prefix),'prefix')
    generate(args.dest,args.studies,args.prefix,not args.prefix)
