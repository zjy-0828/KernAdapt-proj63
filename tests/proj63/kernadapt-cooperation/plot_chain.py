#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regenerate the chain figure from all six arms, twelve boots and three clocks."""
import argparse
from pathlib import Path
from statistics import median
from summary_data import DATA,HERE,check,load_csv

OUT=HERE.parents[2]/'docs/proj63/kernadapt-cooperation/chain-p50.svg'
COLUMNS=[('owner','(a)　持锁者 L 工作段','#e0edf9','#275f91'),
         ('wait','(b)　等待者 X 请求至获锁','#ffefc4','#995310'),
         ('M_finish','(c)　后台 M 放行至完成','#ece6f6','#5e4786')]
ROWS=['默认 PI','仅观测','仅加片','仅放置','加片与放置','关闭增量依据']


def render(folder):
    timing=[r for r in load_csv(folder/'times.csv') if r['scene']=='chain' and r['phase']=='blocks']
    references={(r['arm'],r['metric']):r for r in load_csv(folder/'arms.csv') if r['scene']=='chain'}
    lines=['<svg xmlns="http://www.w3.org/2000/svg" width="1140" height="442" viewBox="0 0 1140 442"'
           ' role="img" aria-labelledby="title desc">',
           '  <title id="title">双锁链中的三段时间，单位毫秒</title>',
           '  <desc id="desc">六个配置在相同横轴上对照。条长为 12 次正式启动各自 P50 的中位数，'
           '误差线仅给最小和最大值。K2 与 K4 缩短了持锁者工作段，仅 K2 同时缩短等待者的请求。'
           'K0 的后台最早完成。</desc>',
           '  <style>',
           "    text {font: 18px 'Noto Sans CJK SC','Microsoft YaHei','PingFang SC',sans-serif;"
           " fill:#1f2834;text-anchor:middle}",
           '    .heading {font-size:20px;font-weight:600}',
           "    .num {font:18px 'DejaVu Sans','Arial',sans-serif;text-anchor:end}",
           '    .tick {font-size:16px;fill:#394b5c}',
           '    .start {text-anchor:start}',
           '  </style>','  <rect width="1140" height="442" fill="white"/>',
           '  <text class="heading" x="88" y="30">配置</text>']
    for i,name in enumerate(ROWS):
        y=71+i*46
        lines.extend([f'  <text x="28" y="{y+6}" font-weight="600">K{i}</text>',
                      f'  <text class="start" x="53" y="{y+6}">{name}</text>'])
    for j,(metric,title,fill,stroke) in enumerate(COLUMNS):
        x=190+j*319
        lines.extend([f'  <g id="{metric}">',f'    <text class="heading" x="{x+148}" y="30">{title}</text>'])
        for tick in range(0,31,5):
            pos=x+tick*7.6
            lines.extend([f'    <path d="M{pos:g} 47V326" stroke="#d2d9e0" stroke-dasharray="4 4"/>',
                          f'    <text class="tick" x="{pos:g}" y="348">{tick}</text>'])
        lines.append(f'    <path d="M{x} 47V326h228" fill="none" stroke="#252c36" stroke-width="1.5"/>')
        for i in range(6):
            k='K'+str(i)
            sample=[r for r in timing if r['arm']==k and r['endpoint']==metric]
            check(sorted(int(r['block']) for r in sample)==list(range(1,13)) and
                  all(r['n']=='1024' and r['precise']=='True' for r in sample),'wrong block or precision')
            values=[int(r['p50']) for r in sample]
            ref=references[k,'t.'+metric+'.p50']
            check(ref['qualified']=='1' and [min(values),median(values),max(values)]==
                  [float(ref[h]) for h in ('min','median','max')],'reference table mismatch')
            y=71+i*46
            low,mid,high=[t/1e6 for t in (min(values),median(values),max(values))]
            check(0<=low<=mid<=high<=30,'value outside figure')
            lo,hi=x+low*7.6,x+high*7.6
            lines.extend([f'    <rect x="{x}" y="{y-11}" width="{mid*7.6:.4f}" height="22"'
                          f' stroke="{stroke}" stroke-width="1.4" fill="{fill}"/>',
                          f'    <path d="M{lo:.4f} {y}H{hi:.4f}M{lo:.4f} {y-6}v12M{hi:.4f} {y-6}v12"'
                          ' stroke="#141c23" stroke-width="1.5"/>',
                          f'    <text class="num" x="{x+291}" y="{y+6}">{mid:.2f}</text>'])
        lines.append('  </g>')
    lines.extend(['  <path d="M18 371H1122" stroke="#a3afb9"/>',
                  '  <text x="570" y="412">时间（ms）　条长与数字为 12 次启动各自 P50 的中位数，'
                  '黑线标出最小值与最大值。三段时间有重叠。</text>','</svg>',''])
    return '\n'.join(lines)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder',type=Path,default=DATA/'report')
    parser.add_argument('--out',type=Path,help='write a new file instead of checking the archived SVG')
    args=parser.parse_args()
    text=render(args.folder)
    if args.out:
        with args.out.open('x',encoding='utf-8',newline='\n') as f:
            f.write(text)
    else:
        check(OUT.read_bytes()==text.encode('utf-8'),'chain figure drift')
    print('Chain figure: 216 qualified per-boot P50 values, 18 medians and ranges')
