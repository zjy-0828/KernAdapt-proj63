"""Verify all recorded comparisons and report six native-versus-KernAdapt cases."""
from pathlib import Path
import argparse
from itertools import combinations
import json
import re
from acceptance import (EVIDENCE, LAB, check, read, save, METRICS, pct, change, median)
from verify_images import verify
from study import validate, CASES

# These six illustrative cases were selected after the experiments.
PICKS=(
    ('stress',1,'mutex','优先级反转','M0','F','mutex/inversion'),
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
    save(dest/'showcase.csv',[{k:v for k,v in r.items() if not k.startswith(('P_','NP_','PT_'))}
                             for r in rows])
    (dest/'showcase.md').write_text(page(rows))
    from spotlight_chart import plot
    for r in rows:r['changes']=list(map(float,r['block_pct'].split()))
    plot(dest,rows)
    return rows

def effect(r,pair,m):
    return pct(r[pair+'_'+m+'_pct'])+('' if r[pair+'_pass']=='True' else '＊')

def page(rows):
    out=['# Linux 原生锁与 KernAdapt 的等待时延','',
         '计时从高优先级线程请求锁开始，到它获得锁为止。每组数值依次为 P50 和 P99，单位为 µs。'
         '正值表示等待缩短。降幅根据相同区组内的原生锁和项目锁分别计算，再取 12 组结果的中位数。','',
         '| 锁类型 | 场景 | Linux 6.18 | KernAdapt | 相对原生降幅 |',
         '|---|---|---:|---:|---:|']
    for r in rows:
        times=lambda k:' / '.join(f"{float(r[k+'_'+m+'_ns'])/1000:,.2f}" for m in ('p50','p99'))
        out+=['| '+' | '.join([r['lock'],r['scene'],times('N'),r['target']+' '+times('target'),
                ' / '.join(effect(r,'NT',m) for m in ('p50','p99'))])+' |']
    out+=['','F 为默认配置，L 在相同锁实现上另启 CPU2 的 FIFO50 服务线程。'
          f"读写混合场景中，L 在两档负载下共派发 {rows[-1]['jobs_all_boots_both_loads']} 次，统计包括预检、预热与正式测量。"
          '这项结果反映完整配置的表现。','',
          '## 各场景的等待分布','',
          '各列依次为 P50、P95、P99 和所有正式样本的最大值，单位为 µs。'
          '每次启动每个场景计时 1,024 次，三个分位数分别取 12 次启动的中位数。','',
          '| 场景 | 实验与编号 | 每名持有者的递推次数 | 其他任务 | Linux 6.18 | KernAdapt |','|---|---|---:|---|---:|---:|']
    for r in rows:
        times=lambda k:' / '.join(f"{r[k+'_'+m+'_ns']/1000:,.3f}" for m in METRICS)
        name=r['study']
        out+=['| '+' | '.join([r['lock']+' '+r['scene'],f"[{name}](../{name}/all.md) {r['id']}",
                f"{r['loops']:,}",r['others'],times('N'),r['target']+' '+times('target')])+' |']
    out+=['','M0 和 M1 为与持有者同核的中优先级干扰线程。每名干扰线程在 stress 中执行 1,200 万次递推，在 extra 中执行 400 万次。'
          'X 比高优先级线程先发出请求，执行与持有者等量的工作。未列出 M 的场景无中优先级干扰。'
          'stress 采用 idle=poll，其余采用默认空闲策略。','',
          '## P99 在十二个区组中的变化','',
          '四分位距的单位为百分点。最小降幅对应改善最少的区组。末列先分别汇总两种实现的 P99，再计算降幅，供核对统计顺序。','',
          '| 场景 | 配置 | 配对降幅 | 改善组数 | 四分位距 | 最小降幅 | 中位数直比 |',
          '|---|---|---:|---:|---:|---:|---:|']
    for r in rows:
        out+=['| '+' | '.join([r['lock']+' '+r['scene'],r['target'],effect(r,'NT','p99'),
                str(r['NT_p99_improved'])+'/12',f"{r['NT_p99_iqr_pct']:.2f}",
                pct(r['NT_p99_worst_pct']),pct(r['NT_p99_ratio_of_medians_pct'])])+' |']
    if any(r['NT_pass']!='True' for r in rows):
        out+=['','＊ 表示未通过计时门槛，仅供描述。']
    return '\n'.join(out)+'\n'

def terminal(rows):
    print('KernAdapt  |  Linux 6.18  |  x86_64 QEMU/KVM  |  P99 lock acquisition latency')
    print('12 paired blocks, 1,024 measured waits and 256 warm-ups per case per boot.')
    print()
    names = ('mutex inversion', 'mutex multiple waiters', 'mutex chain with load',
             'rwsem writer with load', 'rwsem 2 readers + load', 'rwlock mixed access')
    fmt = '{:<24} {:<11} {:>6} {:>12} {:>14} {:>11} {:>9}'
    print(fmt.format('Case', 'Study/ID', 'Mode', 'Linux (us)', 'KernAdapt (us)', 'Reduction', 'Improved'))
    print('-'*93)
    for name,r in zip(names,rows,strict=True):
        rate=f"{float(r['NT_p99_pct']):+.2f}%" + ('' if r['NT_pass']=='True' else '*')
        us=lambda k:f"{float(r[k+'_p99_ns'])/1000:,.2f}"
        print(fmt.format(name, r['study']+'/'+str(r['id']), r['target'], us('N'), us('target'),
                         rate, str(r['NT_p99_improved'])+'/12'))
    print()
    print('F: default. L: CPU 2, FIFO 50 service. Mixed rwlock service jobs:',
          rows[-1]['jobs_all_boots_both_loads'])
    print('stress: 4.8M iterations per holder, idle=poll. Other cases: 1.6M, default idle.')
    print('Reductions are medians of paired changes. Positive values mean shorter waits.')
    if any(r['NT_pass']!='True' for r in rows):
        print('* Failed timing checks. Descriptive result only.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('dest',type=Path,nargs='?')
    p.add_argument('--prefix',default='')
    p.add_argument('--display',action='store_true',help='print the saved six rows without regenerating')
    a=p.parse_args()
    check(re.fullmatch('[a-zA-Z0-9-]*',a.prefix),'prefix')
    terminal(read((a.dest or EVIDENCE/'acceptance')/'showcase.csv') if a.display or a.dest is None else materialize(a.dest,a.prefix))
