"""Reproduce six named presentation cases, including failed comparisons with P."""
from pathlib import Path
import argparse
from itertools import combinations
import json
import re
from acceptance import (EVIDENCE, LAB, check, read, save, METRICS, pct, change, median)
from verify_images import verify
from study import validate, CASES

# Selection is explicit and post-experiment. It is independent of the numerical outcomes.
PICKS=(
    ('stress',1,'mutex','优先级翻转','M0','F','mutex/inversion'),
    ('stress',2,'mutex','多等待者','X','F','mutex/multi'),
    ('extra',3,'mutex','链式传递加干扰','X + M0','F','mutex/chain + M0'),
    ('stress',11,'rwsem','写等写加干扰','M0','F','rwsem/writer + M0'),
    ('stress',12,'rwsem','双读者双干扰','M0 + M1','F','rwsem/2R + 2M'),
    ('backend',18,'rwlock','线程态读写混合','X','L','rwlock/mixed'),
)

def materialize(dest,prefix):
    sources={}
    rows=[]
    service=0
    frozen=json.loads((EVIDENCE/'checks/selected-core.json').read_bytes())
    for name,i,lock,scene,others,target,_ in PICKS:
        full,mask,short,long,med=CASES[name]
        run=LAB/(prefix+name+'12')
        stats=LAB/(run.name+'-stats')
        if name not in sources:
            plan=json.loads((run/'plan.json').read_bytes())
            profiles=verify(plan)
            validate(plan,profiles,full,name)
            check(profiles[target]['candidate']==frozen,'candidate')
            expected=(('idle=poll ' if name=='stress' else '')+
                      f'p63.n=1024 p63.u=10000 p63.warm=256 p63.mask={mask} '+
                      f'p63.short={short} p63.long={long} p63.med={med}')
            q=json.loads((stats/'qualification.json').read_bytes())
            check(q['complete'] and plan['params']==expected and q['run']['plan']==plan,'workload/plan')
            data={k:read(stats/(k+'.csv')) for k in ('checked','paired','levels')}
            data['timing']=read(LAB/('independent-'+prefix+name)/'timing.csv')
            if not prefix:
                for key,actual in data.items():
                    check(read(EVIDENCE/name/(key+'.csv'))==actual,'archived '+key)
            sources[name]=(data,q)
            if target=='L':
                for mode in ('-check','12'):
                    for j in range(1,(3 if mode=='-check' else 13)):
                        log=(LAB/(prefix+name+mode)/f'{j:02}-L'/'serial.log').read_text()
                        counts=re.findall(r'^.*P63JOBS id=18 cpu=2 fifo=50 stopped=1 jobs=(\d+)$',log,re.M)
                        check(len(counts)==1,'unexpected assistance status')
                        service+=int(counts[0])
        data,q=sources[name]
        def matches(r):return int(r['id'])==i and int(r['loops'])==long
        arms='NP'+target
        rec=dict(study=name,id=i,lock=lock,scene=scene,target=target,others=others,
                 loops=long,idle='poll' if name=='stress' else 'default',
                 each_medium=med if 'M' in others else 0,
                 service_cpu=2 if target=='L' else '',jobs_all_boots_both_loads=service if target=='L' else '')
        samples=[{} for j in range(12)]
        for r in data['checked']:
            if matches(r) and r['arm'] in arms:
                s=samples[int(r['block'])-1]
                check(r['arm'] not in s and r['valid']=='True' and int(r['n'])==1024,'invalid run')
                s[r['arm']]=r
        check(all(len(s)==3 for s in samples),'missing blocks')
        for a in arms:
            level,=[r for r in data['levels'] if matches(r) and r['arm']==a]
            for m in METRICS:
                v=(max if m=='max' else median)(int(s[a][m]) for s in samples)
                check(v==float(level[m]),'level mismatch')
                rec[('target' if a==target else a)+'_'+m+'_ns']=v
        for a,b in combinations(arms,2):
            def pair(r):return matches(r) and r['base']==a and r['test']==b
            g,=[r for r in data['timing'] if pair(r)]
            qual,=[r for r in q['comparisons'] if pair(r)]
            check(qual['formal_ready']==(g['timing_pass']=='True'),'timing disagreement')
            k=a+('T' if b==target else b)
            rec[k+'_pass']=g['timing_pass']
            for m in METRICS:
                x,=[r for r in data['paired'] if pair(r) and r['metric']==m]
                v=change(samples,a,b,m)
                for f,value in v.items():
                    check(value==(x[f] if f=='each_pct' else float(x[f])),'pair mismatch')
                rec[k+'_'+m+'_pct']=v['median_pct']
                if m=='p99':
                    if k=='NT':rec['block_pct']=v['each_pct']
                    for key in ('improved','iqr_pct','worst_pct','ratio_of_medians_pct'):
                        rec[k+'_p99_'+key]=v[key]
        rows.append(rec)
    if not prefix:
        check(all(r['NT_pass']=='True' for r in rows) and service==0,'presentation qualification or jobs changed')
    dest.mkdir(exist_ok=True,parents=True)
    save(dest/'showcase.csv',rows)
    (dest/'showcase.md').write_text(page(rows))
    from spotlight_chart import plot
    for r in rows:r['changes']=list(map(float,r['block_pct'].split()))
    plot(dest,rows)
    return rows

def effect(r,pair,m):
    return pct(r[pair+'_'+m+'_pct'])+('' if r[pair+'_pass']=='True' else '＊')

def page(rows):
    out=['| 锁类型 | 代表场景 | 原生 N | 接手 P | 交付版本 | 相对原生降幅 | 相对接手版降幅 |',
         '|---|---|---:|---:|---:|---:|---:|']
    for r in rows:
        times=lambda k:' / '.join(f"{float(r[k+'_'+m+'_ns'])/1000:.2f}" for m in ('p50','p99'))
        out+=['| '+' | '.join([r['lock'],r['scene'],times('N'),times('P'),r['target']+' '+times('target')]+
                [' / '.join(effect(r,k,m) for m in ('p50','p99')) for k in ('NT','PT')])+' |']
    out+=['','单位 µs，每格为 P50 / P99。正值表示等待缩短，＊ 表示该配对未通过计时门槛。'
          'T 表示该行实际交付配置。F 默认不启用服务，L 在同一核心上启用 CPU2 FIFO50 线程。'
          f"本批混合场景的 L 在预检、正式、预热和两档负载总计派发 {rows[-1]['jobs_all_boots_both_loads']} 次。",'',
          '## 每个实现的分布','',
          '各格依次为 P50 / P95 / P99 / 全局最大值，单位 µs。每靴每格有 1,024 条正式样本。','',
          '| 场景 | 来源与编号 | 持有者递推 | 干扰与早到角色 | 原生 N | 接手 P | 交付 T |','|---|---|---:|---|---:|---:|---:|']
    for r in rows:
        times=lambda k:' / '.join(f"{r[k+'_'+m+'_ns']/1000:.3f}" for m in METRICS)
        name=r['study']
        out+=['| '+' | '.join([r['lock']+' '+r['scene'],f"[{name}](../{name}/all.md) {r['id']}",
                f"{r['loops']:,}",r['others'],times('N'),times('P'),r['target']+' '+times('target')])+' |']
    out+=['','M0、M1 与对应持有者同核，每人在 stress 执行 1,200 万次、在 extra 执行 400 万次。'
          'X 比 H 先请求并执行与持有者相等的工作。没有 M 的场景不执行干扰工作。'
          'stress 使用 idle=poll，另两批使用默认空闲策略。','',
          '## 区组内 P99 配对降幅','',
          'N→P 为接手时已有的差异，P→T 为交付配置相对接手版本的差异。'
          'IQR 为 12 个降幅的四分位距，单位为百分点。直比以两臂 P99 的跨靴中位数计算。','',
          '| 场景 | 比较 | 配对降幅 | 改善组 | IQR | 最坏区组降幅 | 中位数直比 |',
          '|---|---|---:|---:|---:|---:|---:|']
    for r in rows:
        for k in ('NP','NT','PT'):
            out+=['| '+' | '.join([r['lock']+' '+r['scene'],k[0]+'→'+k[1].replace('T',r['target']),
                    effect(r,k,'p99'),str(r[k+'_p99_improved'])+'/12',f"{r[k+'_p99_iqr_pct']:.2f}",
                    pct(r[k+'_p99_worst_pct']),pct(r[k+'_p99_ratio_of_medians_pct'])])+' |']
    return '\n'.join(out)+'\n'

def terminal(rows):
    print('KernAdapt proj63   /   Linux 6.18   /   x86_64 QEMU-KVM   /   acquisition wait P99 (us)')
    print('12 paired cold-boot blocks   |   1024 measured waits per boot per case   |   256 warm-ups')
    print('N native    P integration 1ffef4f    F default (24 patches)    L same core + FIFO50 CPU2')
    print()
    print('case                 source:id        N          P       target     N->T     P->T     N->T wins')
    print('-'*99)
    for spec,r in zip(PICKS,rows,strict=True):
        mark=lambda k:('' if r[k+'_pass']=='True' else '*')
        val=lambda k:f"{float(r[k+'_p99_pct']):+.2f}%"+mark(k)
        us=lambda k:f"{float(r[k+'_p99_ns'])/1000:.2f}"
        print(f"{spec[-1]:<21}{r['study']+':'+str(r['id']):<10}{us('N'):>9}{us('P'):>11}  "+
              f"{r['target']} {us('target'):>8}{val('NT'):>10}{val('PT'):>10}{r['NT_p99_improved']:>10}/12")
    print()
    print('Positive = shorter wait. Changes use the median of 12 within-block ratios.')
    print('* Timing gate failed for that pair. Retained for description only.')
    print('stress: 4.8M iterations per holder, idle=poll. extra and backend: 1.6M, default idle.')
    print('Mixed rwlock uses a sleepable API. L service jobs for id 18 across both loads:',
          rows[-1]['jobs_all_boots_both_loads'])
    print('Full distributions, eligibility and adverse results are in the acceptance report.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('dest',type=Path,nargs='?')
    p.add_argument('--prefix',default='')
    p.add_argument('--display',action='store_true',help='print the saved six rows without regenerating')
    a=p.parse_args()
    check(re.fullmatch('[a-zA-Z0-9-]*',a.prefix),'prefix')
    terminal(read((a.dest or EVIDENCE/'acceptance')/'showcase.csv') if a.display or a.dest is None else materialize(a.dest,a.prefix))
