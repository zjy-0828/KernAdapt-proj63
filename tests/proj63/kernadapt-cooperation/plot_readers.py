#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Plot the writer and both neighbours. Keep unstable series and flag them."""
import argparse
from collections import defaultdict
from math import ceil
from pathlib import Path
from statistics import median
from summary_data import DATA, HERE, check, load_csv

OUT = HERE.parents[2] / 'docs/proj63/kernadapt-cooperation/reader-p50.svg'
SETS = (('r8-ext', 'rwsem', '普通后台'), ('r9-ext', '线程态 rwlock', '普通后台'),
        ('r8-fifo', 'rwsem', 'FIFO40 后台'), ('r9-fifo', '线程态 rwlock', 'FIFO40 后台'))
COLS = (('wait', '(a)　写者 W 等待', '#155e96'),
        ('M0_finish', '(b)　后台 M0 完成', '#684b8d'),
        ('M1_finish', '(c)　后台 M1 完成', '#9b5013'))


def summarize(folder, scenes):
    raw = defaultdict(list)
    for r in load_csv(folder / 'times.csv'):
        if r['scene'] in scenes:
            raw[r['scene'], r['arm'], r['endpoint']].append(r)
    lookup = {(r['scene'], r['arm'], r['metric']): r for r in load_csv(folder / 'arms.csv')}
    values = {}
    for scene in scenes:
        for arm in 'FOCL':
            for key, _, _ in COLS:
                items = raw[scene, arm, key]
                checks = sorted(int(r['p50']) for r in items if r['phase'] == 'screen')
                trials = sorted((int(r['block']), int(r['p50'])) for r in items if r['phase'] == 'blocks')
                check(len(items) == 14 and len(checks) == 2 and
                      [i for i, _ in trials] == list(range(1, 13)) and
                      all(r['n'] == '1024' for r in items), 'unbalanced reader panel')
                valid = checks[0] > 0 and 100*checks[1] <= 105*checks[0] and all(
                    int(r['minimum']) // 100 > int(r['G']) for r in items)
                times = [x for _, x in trials]
                ref = lookup[scene, arm, 't.' + key + '.p50']
                check([min(times), median(times), max(times)] ==
                      [float(ref[k]) for k in ('min', 'median', 'max')] and
                      ref['qualified'] == str(int(valid)), 'reader figure disagrees with report')
                values[scene, arm, key] = (times, valid)
    return values


def render(folder, groups=SETS):
    values = summarize(folder, [g[0] for g in groups])
    height = 54 + 159*len(groups) + 86
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1140" height="{height}"'
           f' viewBox="0 0 1140 {height}" role="img" aria-labelledby="title desc">',
           '  <title id="title">两名读者分别受干扰时，写者和后台的 P50</title>',
           '  <desc id="desc">依次对照默认锁、仅观测、读者协同和独立辅助服务。每行显示各次启动的中位等待或'
           '完成时间，单位毫秒。同行三列使用同一刻度。带星号的计时仅供描述。</desc>',
           '  <style>',
           "    text {font:18px 'Noto Sans CJK SC','Microsoft YaHei','PingFang SC',sans-serif;"
           "fill:#1f2834;text-anchor:middle}",
           '    .heading {font-size:21px;font-weight:600}',
           "    .num {font:18px 'DejaVu Sans',Arial,sans-serif;text-anchor:end}",
           '    .tick {font-size:15px;fill:#435161}',
           '    .arm {font-weight:600}',
           '  </style>', f'  <rect width="1140" height="{height}" fill="white"/>',
           '  <text class="heading" x="96" y="30">负载与配置</text>']
    for j, (_, title, _) in enumerate(COLS):
        svg.append(f'  <text class="heading" x="{334+316*j}" y="30">{title}</text>')
    for i, (scene, lock, bg) in enumerate(groups):
        band = 48 + i*159
        peak = max(max(t) for (n, _, _), (t, _) in values.items() if n.split('-')[1] == scene.split('-')[1])
        step = ceil(peak/4e6)
        scale = 54/(step*1e6)
        svg.extend([f'  <g id="{scene}">',
                    f'    <path d="M16 {band-6}H1124" stroke="#9aa6b1"/>',
                    f'    <text x="79" y="{band+51}" class="arm">{lock}</text>',
                    f'    <text x="79" y="{band+79}">{bg}</text>'])
        for k, arm in enumerate('FOCL'):
            svg.append(f'    <text class="arm" x="166" y="{band+23+30*k}">{arm}</text>')
        for j, (key, _, color) in enumerate(COLS):
            x = 196 + j*316
            for tick in range(5):
                xx = x + tick*54
                svg.extend([f'    <path d="M{xx} {band+1}v121" stroke="#cad1d9" stroke-dasharray="3 3"/>',
                            f'    <text class="tick" x="{xx}" y="{band+144}">{tick*step}</text>'])
            svg.append(f'    <path d="M{x} {band+1}v121h216" fill="none" stroke="#3a4755"/>')
            for k, arm in enumerate('FOCL'):
                times, valid = values[scene, arm, key]
                mid = median(times)
                y = band+17+k*30
                points = [x+t*scale for t in times]
                svg.append(f'    <g id="{scene}-{arm}-{key}">')
                for seq, xx in enumerate(points):
                    svg.append(f'      <circle cx="{xx:.3f}" cy="{y+(seq-5.5)*1.7:.2f}" r="1.65"'
                               f' fill="{color}" fill-opacity=".52"/>')
                svg.extend([f'      <path d="M{min(points):.3f} {y}H{max(points):.3f}" stroke="{color}"/>',
                            f'      <path d="M{x+mid*scale:.3f} {y-6}l6 6-6 6-6-6z" fill="{color}"'
                            ' stroke="white" stroke-width="1"/>',
                            f'      <text class="num" x="{x+279}" y="{y+6}">{mid/1e6:.2f}</text>'])
                if not valid:
                    svg.append(f'      <text x="{x+286}" y="{y+3}">*</text>')
                svg.append('    </g>')
        svg.append('  </g>')
    svg.extend([f'  <path d="M16 {height-83}H1124" stroke="#9aa6b1"/>',
                f'  <text x="570" y="{height-52}">F　默认 PI　　　O　仅观测　　　C　读者协同　　　'
                'L　独立 FIFO50 服务</text>',
                f'  <text x="570" y="{height-18}">单位 ms　　散点为 12 次启动各自的 P50，'
                '菱形与数字为其中位数。* 表示计时未通过完整检验。</text>', '</svg>', ''])
    return '\n'.join(svg)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, default=DATA/'report')
    parser.add_argument('--out', type=Path, help='create a new SVG instead of checking the archive')
    args = parser.parse_args()
    text = render(args.folder)
    if args.out:
        with args.out.open('x', encoding='utf-8', newline='\n') as f:
            f.write(text)
    else:
        check(OUT.read_bytes() == text.encode('utf-8'), 'reader figure drift')
    print('Reader figure: 576 formal P50 points, 48 medians and qualification marks checked')
