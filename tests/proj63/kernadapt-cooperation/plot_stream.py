#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Show every formal stream boot in block order with no latency estimates."""
from __future__ import annotations

import argparse
from math import isclose
from pathlib import Path
from statistics import median

from summary_data import DATA, HERE, check, load_csv

OUTPUT = HERE.parents[2] / 'docs/proj63/kernadapt-cooperation/stream.svg'
# Fixed plotting ranges for the archived comparison, never used for admission.
AXES = {
    ('periodic', 'ordinary_rate'): (0, 250, 50),
    ('periodic', 'M_rate'): (300, 800, 100),
    ('hot', 'ordinary_rate'): (700, 800, 20),
    ('hot', 'same_pct'): (0, 40, 10),
}
LABELS = ['默认 PI', '仅观测', '仅加片', '仅放置', '加片与放置', '关闭增量依据']
PANELS = [
    ('periodic', '周期请求　H 每 22 ms，后台 M 持续计算', [
        ('ordinary_rate', '(a)　普通请求完成数 / 秒', '#215d92'),
        ('M_rate', '(b)　后台工作单元 / 秒', '#624790'),
    ]),
    ('hot', '热数据交接　H 每 9 ms，无后台 M', [
        ('ordinary_rate', '(c)　普通请求完成数 / 秒', '#215d92'),
        ('same_pct', '(d)　相邻请求同核率（%）', '#a6500b'),
    ]),
]


def observations(folder: Path) -> dict[tuple[str, str, str], list[float]]:
    def subset(name):
        return [r for r in load_csv(folder / (name + '.csv')) if r['scene'] in ('hot', 'periodic')]

    original = [r for r in subset('boots') if r['phase'] == 'blocks']
    check(len(original) == len({r['serial'] for r in original}) == 144, 'missing stream boot')
    refs = {(r['scene'], r['arm'], r['metric']): r for r in subset('arms')}
    values = {}
    for scene, _, metrics in PANELS:
        for index in range(6):
            arm = f'K{index}'
            boots = sorted([r for r in original if (r['scene'], r['arm']) == (scene, arm)],
                           key=lambda r: int(r['block']))
            check([int(r['block']) for r in boots] == list(range(1, 13)), 'unexpected block order')
            for metric, _, _ in metrics:
                key = scene, arm, 'm.' + metric
                sample = []
                for row in boots:
                    if metric == 'same_pct':
                        attempts = int(row['m.requests'])
                        count = int(row['m.same_handoff'])
                        check(0 <= count < attempts and attempts > 1, 'impossible adjacency count')
                        expected = 100 * count / (attempts - 1)
                    else:
                        roles = 'LXY' if metric == 'ordinary_rate' else 'M'
                        expected = sum(int(row[f'm.{role}_done']) for role in roles) / 30
                    check(isclose(expected, float(row[key[2]]), rel_tol=1e-12), 'counter drift')
                    sample.append(expected)
                ref = refs[key]
                check(ref['n'] == '12' and all(isclose(f(sample), float(ref[k]), rel_tol=1e-12)
                      for f, k in [(min, 'min'), (max, 'max'), (median, 'median')]),
                      'different stream statistics')
                values[key] = sample
    return values


def render(folder: Path) -> str:
    values = observations(folder)
    rows = ['<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="950" '
            'viewBox="0 0 1160 950" role="img" aria-labelledby="title desc">',
            '  <title id="title">持续竞争中每个正式区组的完成速率和交接位置</title>',
            '  <desc id="desc">每幅图六行。每行从上至下为十二次冷启动，每个点来自一次三十秒窗口，'
            '各行右侧是中位数。上排有后台，比较普通请求与后台。下排无后台，比较普通请求与同核率。'
            '不同横轴独立标度，不能据同核率推断缓存命中。</desc>',
            '  <style>',
            "    text {font:19px 'Noto Sans CJK SC','Microsoft YaHei','PingFang SC',sans-serif;"
            " fill:#192430}",
            '    .head {font-weight:600;font-size:21px}',
            '    .middle {font-weight:600;text-anchor:middle}',
            "    .num {font:19px 'DejaVu Sans',Arial,sans-serif;text-anchor:end}",
            '    .tick {font-size:17px;text-anchor:middle;fill:#414c57}',
            '    .legend {font-size:18px;text-anchor:middle}',
            '  </style>',
            '  <rect width="1160" height="950" fill="white"/>']
    add = rows.append
    for n, (scene, title, metrics) in enumerate(PANELS):
        y = 66 + n * 452
        add(f'  <g id="{scene}">')
        add(f'    <text class="head" x="14" y="{y-37}">{title}</text>')
        add(f'    <text class="middle" x="84" y="{y-12}">配置</text>')
        for k, label in enumerate(LABELS):
            top = y + k * 58
            add(f'    <path d="M14 {top}H1144" stroke="#cbd2da"/>')
            add(f'    <text x="15" y="{top+35}">K{k}　{label}</text>')
        add(f'    <path d="M14 {y+348}H1144" stroke="#cbd2da"/>')
        for j, (metric, subtitle, ink) in enumerate(metrics):
            x = 196 + 490 * j
            samples = [values[scene, 'K' + str(k), 'm.' + metric] for k in range(6)]
            lower, upper, step = AXES[scene, metric]
            scale = 355 / (upper - lower)
            add(f'    <text class="middle" x="{x+177}" y="{y-12}">{subtitle}</text>')
            add(f'    <text class="tick" x="{x+413}" y="{y-12}">中位数</text>')
            for t in range(lower, upper + 1, step):
                grid = x + (t - lower) * scale
                add(f'    <path d="M{grid:g} {y}v348" stroke="#c3cfda" stroke-dasharray="3 4"/>')
                add(f'    <text class="tick" x="{grid:g}" y="{y+371}">{t}</text>')
            for k, sample in enumerate(samples):
                top = y + k * 58
                center = median(sample)
                add(f'    <g id="{scene}-K{k}-{metric}" fill="{ink}">')
                for b, val in enumerate(sample, 1):
                    check(lower <= val <= upper, 'point outside axis range')
                    px = x + (val - lower) * scale
                    py = top + 29 + (b - 6.5) * 4.6
                    add(f'      <circle cx="{px:.3f}" cy="{py:.1f}" r="2.15">'
                        f'<title>{scene} · K{k} · {b:02d} · {metric} = {val:.4f}</title></circle>')
                add(f'      <text class="num" x="{x+454}" y="{top+35}">{center:.2f}</text>')
                add('    </g>')
        add('  </g>')
    add('  <path d="M14 904H1144" stroke="#a6b3bf"/>')
    add('  <text class="legend" x="580" y="934">每行 12 点，从上到下按区组 1–12 排列。'
        '每点为一次冷启动的 30 秒窗口。横轴范围不同，(b)、(c) 不从零开始。</text>')
    add('</svg>')
    return '\n'.join(rows) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, default=DATA / 'report')
    parser.add_argument('--write', type=Path, help='save to a new file instead of checking the committed SVG')
    args = parser.parse_args()
    result = render(args.folder)
    if args.write:
        with args.write.open('x', encoding='utf-8') as fp:
            fp.write(result)
    else:
        check(OUTPUT.read_text(encoding='utf-8') == result, 'stream plot drift')
    print('144 formal stream boots, 288 points and 24 medians checked against counters')
