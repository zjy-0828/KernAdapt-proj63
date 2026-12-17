"""Recompute paired results from binary dumps and compare independent replay."""
import argparse
from pathlib import Path
import json
import math
from stats import analyze, METRICS
import verify_version

def emit(root, dest):
    info=verify_version.analyze(root)
    if 'screen' in info:
        raise ValueError('need the balanced run')
    boots,levels,changes=analyze(root,dest,['GI','GA','AI'])
    for r in boots:
        x=info['boots'][r['boot']]['ns'][f"{r['id']}/{r['loops']}"]
        if not (all(x[k]==r[k] for k in METRICS) and x['clock_ok']==r['resolved']):
            raise ValueError('inconsistent boot')
    for r in changes:
        x=info['reduction_pct'][r['base']+'_to_'+r['test']][f"{r['id']}/{r['loops']}"][r['metric']]
        if not (math.isclose(x['median'],r['median_pct'],abs_tol=1e-12) and
                x['improved']==r['improved'] and x['values']==list(map(float,r['each_pct'].split()))):
            raise ValueError('inconsistent pairs')
    (dest/'independent.json').write_text(json.dumps(info,indent=2)+'\n')
    failed={k:b['F'] for k,b in info['boots'].items() if any(not s['clock_ok'] for s in b['ns'].values())}
    arms={(r['id'],r['loops'],r['arm']):r for r in levels}
    pairs={(r['id'],r['loops'],r['metric']):r for r in changes if r['base']=='G' and r['test']=='I'}
    header=['# 同实现重复性验证（G、A、I 共用 PI 镜像）','',
            'G 为 2b35893，A 为 ab926dd，I 为 1ffef4f。每个标签代表同一归一化 PI 镜像的一次独立启动。两档按固定循环次数区分。每档每锁每次启动保留 1,024 次争用，预热另存。','',
            'P50、P95、P99 为 12 次启动各自最近秩分位数的中位数。最大值来自全部实测请求。单位为微秒。降幅先在同区组内按 100 × (G − I) / G 计算，再取 12 个降幅的中位数。负数表示变慢。','',
            '| 锁与循环次数 | 版本 | P50 | P95 | P99 | 最大值 | 通过读钟检验的启动次数 |',
            '|---|---|---:|---:|---:|---:|---:|']
    lines=[]
    for i,n in sorted({(r['id'],r['loops']) for r in levels}):
        for arm in 'GAI':
            v=arms[i,n,arm]
            header.append(f"| {v['name']} {n:,} | {arm} | "+' | '.join(f'{v[k]/1000:.3f}' for k in METRICS)+f" | {v['resolution_pass']}/12 |")
        for metric in ('p50','p95','p99','max'):
            v=pairs[i,n,metric]
            lines.append(f"| {v['name']} {n:,} | {metric} | {v['median_pct']:+.3f}% | {v['improved']}/12 | {v['iqr_pct']:.3f} | {v['worst_pct']:+.3f}% | {v['ratio_of_medians_pct']:+.3f}% |")
    header+=['','| 锁与循环次数 | 指标 | 配对降幅 | 改善 | 四分位距（百分点） | 最坏降幅 | 两组中位数直接计算 |','|---|---|---:|---:|---:|---:|---:|']+lines
    header+=['','最大值降幅按各次启动的最大值配对。四分位距取排序后上下半组各自的中位数之差。所有对照均保留，未替换启动记录或剔除极值。','',
             '每次启动取六核测试前后各 512 次连续读钟差的全局最大值 F，要求每次实测等待 D 满足 D // 100 > F。']
    if failed:
        header+=['以下启动出现未达标数据，整批仅作描述。括号内为 F，单位纳秒。','', '、'.join(f'{k}（{v}）' for k,v in failed.items())]
    else:
        header+=['本批所有等待均达到分辨门槛。']
    header+=['','两套程序从二进制原始值独立计算各次启动的分位数和全部配对降幅，逐项一致。三版共用镜像，任何非零变化均描述同一实现的重复波动，不能解释为代码收益或损失。','',
             '[每次启动统计](boots.csv) · [逐区组降幅](paired.csv) · [逐次时间戳](timestamps.csv.gz) · [独立复算](independent.json)']
    (dest/'version.md').write_text('\n'.join(header)+'\n')
    print('independent agreement:',len(boots),'boot strata,',len(changes),'contrasts; floor exceptions',failed)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('dest',type=Path)
    a=p.parse_args()
    emit(a.root,a.dest)
