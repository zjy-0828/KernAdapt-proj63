#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the holdout tables only from the continuous, reproducible CSVs."""
from collections import Counter
import csv
from pathlib import Path
from statistics import median

LABELS = {'residual':'双锁链', 'handoff':'普通交接', 'short':'短临界区',
          'clients':'持续竞争', 'long-read':'长读段', 'fifo-read':'FIFO 干扰', 'idle-read':'读者无后台'}
PAIRS = ('A/C', 'B/C', 'A/B')
ARMS = 'ABC'


def read(folder, name):
    with (folder / (name + '.csv')).open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def index(rows, *keys):
    table = {tuple(row[k] for k in keys): row for row in rows}
    if len(table) != len(rows):
        raise ValueError('duplicate table key')
    return table


def render(results: Path):
    source = results / 'tables'
    a = index(read(source, 'arms'), 'scene', 'arm', 'metric')
    pairs = index(read(source, 'pairs'), 'scene', 'pair', 'metric')
    tallies = index(read(source, 'tallies'), 'scene', 'arm')
    gates = read(source, 'gates')
    cycles = [q for q in read(source, 'cycles') if q['phase'] == 'blocks']
    choices = [q for q in read(source, 'decisions') if q['phase'] == 'blocks' and q['arm'] == 'C']
    signals = read(source, 'signals')
    counts = Counter()
    for q in signals:
        counts[q['phase'], q['arm']] += int(q['requests'])
    link = '../../../evidence/proj63/2026-12-20-control/results/tables'
    rows = ['# 控制面连续重测数据表', '',
            f'[结论与限制](continuous.md) · [分臂统计]({link}/arms.csv) · [全部配对]({link}/pairs.csv) · '
            f'[逐组差值]({link}/differences.csv) · [时钟判定]({link}/gates.csv)', '',
            'A 为默认 PI，B 为固定增强，C 为自适应。每个负载取 12 个正式区组。'
            '时间值是每次启动内统计量的跨区组中位数。每组先按左侧基准算改善率，再取中位数。'
            '正值表示改善，负值表示退化。各臂中位数之比通常与配对结果不同。', '',
            '**† 仅供描述。** 带 † 的数值未通过该臂的完整计时检验，带 † 的对照至少有一臂未通过。'
            '计数、速率和同核率另列，不使用等待时间的资格。', '']

    def heading(title, fields):
        rows.extend(['## ' + title, '', '|' + '|'.join(fields) + '|',
                     '|---|' + '---:|' * (len(fields) - 1)])

    def line(*values):
        rows.append('|' + '|'.join(map(str, values)) + '|')

    def value(q, scale):
        return f"{float(q['median']) / scale:,.3f}" + ('†' if q['qualified'] == '0' else '')

    def change(q):
        if not q['median']:
            return '—'
        unit = ' pp' if q['unit'] == 'pp' else '%'
        return f"{float(q['median']):+.2f}{unit}" + ('†' if q['qualified'] == '0' else '')

    def effects(name, text, metric, scale=1e6):
        group = [pairs[name, p, metric] for p in PAIRS]
        line(text, *(value(a[name, k, metric], scale) for k in ARMS),
             *(change(p) for p in group), f"{group[0]['improved']}/{group[0]['n']}")

    heading('请求与判定范围', ['用途', '画像', 'A', 'B', 'C', '确认', '合计'])
    for phase, label in [('screen','预检'), ('blocks','正式区组')]:
        n = [counts[phase,k] for k in ('observe', 'A', 'B', 'C', 'confirm')]
        line(label, *(f'{x:,}' for x in [*n, sum(n)]))
    valid = sum(int(q['qualified']) for q in gates)
    core = [q for q in gates if q['endpoint'] == 'wait']
    failures = Counter((q['stable'], q['precise']) for q in gates)
    rows.extend(['', f"合计 {sum(counts.values()):,} 条测量请求。预热、故障演练不计入请求数。"
                 "固定工作量按预热后的请求计，持续竞争按客体 30 秒内发起的请求计。"
                 "性能对照只用正式区组中的 A、B、C。", '',
                 f"计时序列通过 {valid}/{len(gates)}，其中 6 种固定工作量的等待序列通过 "
                 f"{sum(int(q['qualified']) for q in core)}/{len(core)}。"
                 f"仅预检不稳定 {failures['0','1']} 条，仅读钟精度不足 {failures['1','0']} 条，"
                 f"两项都未通过 {failures['0','0']} 条。", ''])

    columns = ['A', 'B', 'C', 'C 对 A', 'C 对 B', 'B 对 A', 'C 优于 A']
    heading('等待时延（毫秒）', ['负载与分位', *columns])
    waits = [(n, 'wait', title) for n,title in LABELS.items() if n != 'clients']
    waits += [('clients', 'ordinary_wait', '持续竞争 · 普通'), ('clients', 'H_wait', '持续竞争 · 高优先级')]
    for name, endpoint, label in waits:
        for stat in ('p50', 'p95', 'p99', 'maximum'):
            effects(name, label + ' ' + ('最大值' if stat == 'maximum' else stat.upper()),
                    't.' + endpoint + '.' + stat)
    rows.extend(['', '“最大值”取各次启动最大值的中位数。全程最坏值见分臂统计中各端点 maximum 行的 max 列。'
                 '最后一列为配对方向计数，资格限制与 C 对 A 列一致。', ''])

    heading('后台完成时间、进展与放置', ['指标', *columns])
    for name in ('residual', 'short', 'long-read', 'fifo-read'):
        for task in (('M',) if name in ('residual','short') else ('M0','M1')):
            effects(name, f'{LABELS[name]} {task} 完成 P50（ms）', f't.{task}_finish.p50')
            effects(name, f'{LABELS[name]} {task} 最长间隔（ms）', f'm.{task}_max_gap')
    for metric, text in [('ordinary_rate','普通'), ('H_rate','高优先级'), ('M_rate','后台 M')]:
        effects('clients', '持续竞争 · ' + text + '（次/s）', 'm.' + metric, 1)
    effects('clients', '持续竞争 · M 最长间隔（ms）', 'm.M_max_gap')
    effects('handoff', '普通交接 · 同核率（%）', 'm.same_pct', 1)
    rows.extend(['', '最长间隔取每次启动的最大进展间隔，再取中位数。同核率变化用百分点（pp）。'
                 '无后台负载没有后台完成时间。', ''])

    heading('选择、回退和实际动作', ['负载','C 初选','默认','保留','回退','C 确认','B / C 服务启动',
                              'B / C 零派工启动','B / C 派工'])
    def distribution(items):
        return '、'.join(f'{k}×{v}' for k,v in sorted(Counter(items).items()))
    for name, label in LABELS.items():
        selection = [r for r in choices if r['scene'] == name]
        row = tallies[name, 'C']
        def counts_bc(key):
            return ' / '.join(f"{int(tallies[name,k][key]):,}" for k in 'BC')
        line(label, distribution(r['chosen'] for r in selection), row['result_default'], row['result_keep'],
             row['result_rollback'], distribution(r['applied_next'] for r in selection),
             counts_bc('service'), counts_bc('unused_service'), counts_bc('jobs'))
    rows.extend(['', f'[封存选择和实际动作]({link}/decisions.csv) · [各策略累计值]({link}/tallies.csv) · '
                 f'[含预检的全部启动]({link}/signals.csv)', '',
                 '服务启动和派工只计目标臂。C 的确认在新客体中执行，回退不能挽回已经花掉的时间。', ''])

    heading('每组成本（秒）', ['负载','A 执行','B 执行','C 执行','画像','解码与决策','C 含前置','确认','整组'])
    for name, label in LABELS.items():
        sample = [q for q in cycles if q['scene'] == name]
        def seconds(values):
            return f'{median([int(x) for x in values]) / 1e9:.4f}'
        def phase(key):
            return seconds(r[key] for r in sample)
        costs = [seconds(d['wall'] for d in signals if d['scene']==name and d['arm']==k
                         and d['phase']=='blocks') for k in ARMS]
        c = [q for q in choices if q['scene'] == name]
        line(label, *costs, seconds(q['profile_ns'] for q in c),
             seconds(int(q['decode_ns'])+int(q['decision_and_guard_ns']) for q in c),
             seconds(sum(int(q[k]) for k in ('profile_ns','decode_ns','decision_and_guard_ns','wall_ns'))
                     for q in c), phase('confirmation_ns'), phase('whole_ns'))
    rows.extend(['', f'[逐组时间]({link}/cycles.csv)按宿主单调时钟记录。每列独立取中位数。'
                 '执行包括冷启动和卸载。C 含前置按组加上画像、解码、三份清单的决策与守卫时间，'
                 '单列的确认不计入目标臂。整组包含三臂、观察、确认和启动外开销。'
                 '这些值描述批量验证成本，不能外推线上每请求耗时。', ''])
    return '\n'.join(rows)
