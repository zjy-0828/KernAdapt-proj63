"""Create the local report tables from a complete, separately checked trial."""
import argparse
import contextlib
import csv
from hashlib import sha256
import io
import json
from pathlib import Path

from candidate import LAB, ROOT
from comparison import CASES
from independent import compare
from stats import pairs, METRICS


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def export(dest, rows):
    with dest.open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def require(value, label):
    if not value:
        raise ValueError(label)


def times(r):
    return ' / '.join(f"{float(r[m])/1000:.3f}" for m in METRICS)


def run(name):
    run = LAB/(name+'12')
    stat = LAB/(name+'12-stats')
    pre = LAB/(name+'-check-stats')
    ind = LAB/('independent-'+name)
    dst = ROOT/'evidence/proj63/2026-12-16-latency'/name
    dst.mkdir(exist_ok=True,parents=True)
    q=json.loads((stat/'qualification.json').read_text())
    require(q['complete'] and q['run']['blocks']==12,'incomplete')
    require(sha256((stat/'paired.csv').read_bytes()).hexdigest()==q['paired_sha256'],'changed pairs')
    audit=io.StringIO()
    with contextlib.redirect_stdout(audit):
        compare(ind,stat)
    (dst/'review.txt').write_text(audit.getvalue())
    print(audit.getvalue(),end='')
    hashes=[]
    for phase,src in [('run',stat),('screen',pre)]:
        info=json.loads((src/'audit.json').read_text())
        require(info['plan']==q[phase]['plan'] and not info['failures'],phase)
        for boot in info['boots']:
            base=Path(boot['path']).name
            for f,h in boot['sha256'].items():
                hashes.append(f"{h}  {name}{'12' if phase=='run' else '-check'}/{base}/{f}")
        for f in ('plan.json','outcomes.jsonl'):
            source=LAB/(name+('12' if phase=='run' else '-check'))/f
            hashes.append(f'{sha256(source.read_bytes()).hexdigest()}  {source.relative_to(LAB)}')
            (dst/(phase+'-'+f)).write_bytes(source.read_bytes())
    (dst/'raw.sha256').write_text('\n'.join(hashes)+'\n')
    for src in (stat/'levels.csv',stat/'paired.csv',stat/'boots.csv',stat/'checked.csv',
                pre/'gaps.csv',ind/'timing.csv',stat/'images.json'):
        (dst/src.name).write_text(src.read_text())
    levels=read(stat/'levels.csv')
    bykey={(int(x['id']),int(x['loops']),x['arm']):x for x in levels}
    gate={(x['id'],x['loops'],x['base'],x['test']):x for x in q['comparisons']}
    blocks=read(stat/'checked.csv')
    arms=list(q['run']['plan']['images'])
    # Report kernel alternatives against Linux. The complete set of experimental
    # controls and their timing flags remains in the per-study CSV files.
    shown=[arm for arm in arms if arm!='P' or name=='backend']
    captions={'N':'原生 N','B':'可睡眠后端 B','P':'读者继承','F':'默认 F','L':'服务 L','O':'关闭 PI'}
    def title(a):
        return captions.get(a,a)
    fmt=['# 各场景等待时延与配对降幅','',
         '各项依次为 P50、P95、P99 和全部请求最大值，单位为 µs。每次冷启动独立取最近秩，再对 12 次结果取中位数。最后一项取所有观测的最大值。每种配置每档计时 12,288 次，无竞争 120,000 次。预热均保留在原始记录中。','',
         '同区组内以基准为分母，降幅为正表示等待缩短。每个箭头对应一项独立对照。＊表示至少一项门槛未通过，按全量描述，不筛选区组。','',
         '[各次启动汇总](boots.csv) · [逐项复核](checked.csv) · [预检差异](gaps.csv) · [计时检验与未通过的区组](timing.csv) · [配对变化、四分位距、改善次数和最坏值](paired.csv) · [独立复核](review.txt)','',
         '完整配置及全部配对结果保存在 CSV 中。以下路径指向原实验工作区。','',
         ' · '.join('%s `results/dec16/%s`'%(k,v) for k,v in
             [('预检',name+'-check/'),('冷启动原件',run.name+'/'),('原始时戳 CSV.gz',stat.name+'/timestamps.csv.gz'),
              ('资格明细',stat.name+'/qualification.json'),('独立复算',ind.name+'/')]),'']
    if not any(int(row['loops']) == 0 for row in levels):
        fmt[2]=fmt[2].replace('，无竞争 120,000 次','，本批不含无竞争场景')
    if name in ('v2main','v2brief','v2long','v2multi','v2aged','v2plain'):
        from study import v2
        fmt+=['N 为 Linux 6.18 原生锁，P 启用五个基础补丁的优先级继承，C 采用[试验补丁组合](../../../../kernel/patches/latency16/series-v2)。C 不启用服务。新增片号为 '+
              '、'.join(v2()['patches'][24:])+'。四臂使用同一 11.4.0 Ubuntu 22.04.5 工具链。','']
        if name in ('v2aged','v2plain'):
            extra='M0 与持有者 L 同核，每次执行 1,000 万次递推。' if name=='v2aged' else '没有中优先级干扰。'
            fmt+=['本批独立考察混合竞争，X 是早到的低优先级读者，H 是随后请求的高优先级写者。'+extra+
                  'A 和 C 锁层完全相同。A 仅在初始化时显式允许已经等待 2 ms 的唯一未获授读者向严格更高优先级的实时写者让行一次。'
                  '对照 C→A 检查顺序和两名等待者的代价。两组均不启用协助线程。','']
        elif name=='v2multi':
            fmt+=['F 采用原先的 24 片。四臂均使用扩展夹具，2、3、10、18、30、31 中加入 M0，28 和 29 为没有 M0 的两个写者等写。','']
        else:
            fmt+=['L 在与 C 相同的锁层上，显式启用 CPU2 的 FIFO50 读者服务。线程态 rwlock 只用于允许睡眠的任务。非 RT 原生 rwlock_t 持锁期间保持禁抢占。','']
            if name=='v2long':
                fmt+=['本批在客体使用 idle=poll。每名持有者的两档工作量为 320 万和 480 万次递推，每名干扰者执行 1,200 万次。','']
    if name in ('readerorder','readerlate','readereager','readerselect','readerjoin','readersplit'):
        fmt+=['批次固定为两名读者和一名高优先级写者。9、17 无干扰，12、20 为双干扰，24、26 仅第一名读者受扰，25、27 仅第二名读者受扰。客体 idle=poll。N 为 Linux 6.18 原生锁。','']
        if name=='readerorder':
            fmt+=['实验不启用服务。F 为默认配置，G 仅在 F 上增加补丁 48，允许用第二名读者的切出迹象调整等待次序。','']
        elif name in ('readerjoin','readersplit'):
            fmt+=['T、候选均显式启用 CPU2 服务和 39、40。T 在汇合后继承链成立时有界观察远端读者。' + (
                  'J 新增 48、45、55，区分直接等待与协助派发。' if name=='readerjoin' else
                  'K 新增 48、45、52，第二名读者与服务同核时允许提前派单。'),'']
        else:
            fmt+=['L 使用 F 的锁层并启用 CPU2 的 FIFO50 服务。' + (
                  'Y 在相同服务条件下应用 39、45、46、51，实际排队后复查第二名读者。' if name=='readerlate' else
                  'C 在相同服务条件下应用 48、39、45、55，先识别第二名读者是否适合直接等待，必要时复核服务派发。' if name=='readerselect' else
                  'Z 在相同服务条件下应用 39、45、52，满足条件时提前并行等待两名读者。'),'']
    if name in ('joinrepeat','joinpoll'):
        fmt+=['N 为原生，D 为启用 CPU2 协助的 56 方案，Q 在 D 上仅加 63，Y 在 Q 上仅加 64。'
              '各组均使用两名读者、两名同核干扰者，检验有界观察的迭代和时间上限。'
              '本批在入选前独立复测已有候选，与[四区组先导](../pilots/budget/README.md)分开。','']
    if name=='readerexit':
        fmt+=['N 是 Linux 6.18 原生锁。J 在默认配置 F 的基础上增加补丁 48、39、45、55、40，D 仅在 J 基础上增加 56。两者都启用 CPU2 的 FIFO50 服务。9、17 无干扰，12、20 有 M0 和 M1，26、27 各只有 M0 或 M1。每个 M 执行 1,200 万次递推，客体使用 idle=poll。','']
    if name=='mutexowner':
        fmt+=['N 是 Linux 6.18 原生锁。C 仅在默认配置 F 上增加补丁 58。四组的多等待者和链式传递都在 X 提出真实请求后唤醒同核 M0。两档为 32,000 和 1,600,000 次，每个 M0 执行 400 万次递推。','']
    if name=='chainassist':
        fmt+=['本批两名持有者均为读者。Q 和 T 均在 CPU2 启用服务及补丁 39。T 额外使用 40，在远端读者实际继承优先级并运行时等待其推进。N 和 P 保持原样。','']
    if name=='idleassist':
        fmt+=['本批两名持有者均为读者。L 和 Q 都显式启用 CPU2 服务，Q 仅增量应用 39，在服务空闲时尝试合并交接。N 和 P 保持原样。','']
    if name=='agedplain':
        fmt+=['本批只测两种锁的混合竞争，X 是早到的低优先级读者，H 是后到的高优先级写者。无中优先级干扰。A 显式启用 37、38，其他三臂使用与长负载对照相同的未插桩镜像。','']
    if name=='aged':
        fmt+=['本批在两种锁的混合竞争中加入 M0。A 组额外选择 37 和 38，显式允许一名等待已久且未获得配额的低优先级读者向严格更高的写者让行一次。正常 F 组不启用。','']
    if name=='accept':
        fmt+=['本批独立核验长负载中受 10-N 读钟异常影响的四个主场景和双干扰服务对照。'
              'N 为 Linux 6.18 原生锁，F 为默认配置，L 在相同实现上启用 CPU2 的辅助服务。'
              '与[原批次](../stress/README.md)使用相同镜像。两个批次的样本分开统计。','']
    if name=='extra':
        fmt+=['本批使用扩展夹具。编号 2、3、10、18、30、31 加入与 L0 同核的 FIFO40 任务 M0。编号 28、29 有两名写请求者且无 M0。各项均包含 X 的实际工作。','']
    for l in sorted({int(row['loops']) for row in levels}):
        fmt+=['## '+('每名持有者执行 {:,} 次递推'.format(l) if l else '无竞争'), '']
        ids=sorted({i for (i,w,a) in bykey if w==l})
        fmt+=['| ID | 竞争场景 | '+' | '.join(title(a) for a in shown)+' |','|---:|---|'+'---:|'*len(shown)]
        for i in ids:
            fmt+=['| '+str(i)+' | '+' '.join(CASES[i])+' | '+' | '.join(times(bykey[i,l,a]) for a in shown)+' |']
        fmt+=['','### 配对降幅 P50 / P99','']
        cs=list(dict.fromkeys((a,b) for i,w,a,b in gate if w==l and a in shown and b in shown))
        fmt+=['| ID | '+' | '.join(title(a)+' → '+title(b) for a,b in cs)+' |','|---:|'+'---:|'*len(cs)]
        for i in ids:
            cells=[]
            for a,b in cs:
                g=gate[i,l,a,b]
                val=[g['metrics'][m]['all_planned']['median_pct'] for m in ('p50','p99')]
                cells.append(' / '.join(f'{x:+.2f}%' for x in val)+('' if g['formal_ready'] else '＊'))
            fmt+=['| '+str(i)+' | '+' | '.join(cells)+' |']
        fmt+=['']
    (dst/'all.md').write_text('\n'.join(fmt))
    # RT in the N kernel, matched across cold blocks. Distinct case positions.
    rt=[]
    lookup={(int(x['id']),int(x['loops']),x['arm'],int(x['block'])):x for x in blocks}
    for i,j in ((0,21),(1,22),(4,23)):
        for l in sorted({w for k,w,a in bykey if k==i and (j,w,'N') in bykey}):
            for a in arms:
                group=[{label:{m:int(lookup[case,l,arm,b][m]) for m in METRICS}
                       for label,case,arm in [('rt',j,'N'),('mu',i,a)]} for b in range(1,13)]
                for m in METRICS:
                    rt.append(dict(id=i,rt_id=j,loops=l,base='N.rt_mutex',test=a+'.mutex',
                                   metric=m,**pairs(group,'rt','mu',m)))
    if rt:
        export(dst/'rt_reference.csv',rt)
    print('over both gates',sum(e['formal_ready'] for e in gate.values()),'of',len(gate))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('study')
    args=p.parse_args()
    require(args.study.replace('-','').isalnum(),'study')
    run(args.study)
