#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""All registered workloads, including unsuccessful comparisons. Data never pooled."""
import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median
from summary_data import DATA,LABELS,METRICS,load_csv,check

ROOT='../../../../evidence/proj63/2026-12-18-kernadapt-cooperation'
POLICY=('residual','handoff','short','clients','long-read','fifo-read','idle-read')
SEGMENTS=('initial','resumed')
BLOCKS={None:range(1,13),'initial':range(1,10),'resumed':range(10,13)}
ENDPOINTS={
 'wait':'请求至获锁','owner':'L 工作段','to_switch':'L 工作结束至 X 首跑',
 'handoff':'L 工作结束至 X 获锁','remaining':'放行 L 至 X 获锁','hot':'X 持有 A 读取热数据',
 'M_launch':'M 开始响应','M_finish':'M 工作完成','ordinary_wait':'普通等待',
 'owner_hold':'普通持有工作','after_H_wait':'紧随 H 的普通请求完整等待',
 'L_wait':'L 等待','X_wait':'X 等待','Y_wait':'Y 等待','H_wait':'H 等待',
 'window_ns':'双读者可观察时段','observed_gap':'干预时段内的离核下界','overlap':'双读者工作区间交叠',
 'tail':'末读段结束至 W 获锁','post':'末读解锁返回至 W 获锁'}
for j in (0,1):
    for k,t in [('compute','任务 CPU'),('work_wall','放行至结束'),('gap','计算进展间隔'),
                ('off','最长离核')]:
        ENDPOINTS[f'R{j}_'+k]=f'R{j} '+t
    ENDPOINTS[f'M{j}_finish']=f'M{j} 工作完成'


def fmt(v,scale=1,d=3):
    if v in ('',None):
        return '—'
    if scale==1 and float(v).is_integer():
        return f'{int(float(v)):,}'
    rounded=f'{float(v)/scale:,.{d}f}'.rstrip('0').rstrip('.')
    if rounded in ('0','-0') and float(v)!=0:
        return '≈0'
    return rounded


def duration(v):
    return fmt(v,1e6,5)


def table(lines,titles,rows):
    records=list(rows)
    if not records:
        return
    n=len(titles)
    lines.extend(['|'+'|'.join(titles)+'|','|---|'+'---:|'*(n-1)])
    for row in records:
        check(len(row)==n,'incomplete table row')
        lines.append('|'+'|'.join(str(q) for q in row)+'|')
    lines.append('')


class Scene:
    def __init__(self,name,segment,records):
        self.segment=segment
        blocks=BLOCKS[segment]
        self.n=len(blocks)
        self.name=name
        self.control=name in POLICY
        self.reader=name.startswith(('r8-','r9-')) or name.endswith('-read')
        self.stream=name in ('periodic','hot','clients')
        self.arms=(list('ABC') if self.control else list('FOCL') if self.reader else
                   ['K'+str(j) for j in range(6)])
        self.moves=['A/B','A/C','B/C'] if self.control else (
            ['F/O','O/C','F/C','F/L','L/C'] if self.reader else
            ['K0/K1','K1/K2','K1/K3','K2/K4','K3/K4','K5/K4','K0/K4','K0/K2','K0/K3','K1/K5'])
        def indexed(key,label,identity):
            rows=records[key]
            items={(r[label],r[identity]):r for r in rows}
            check(len(items)==len(rows),'duplicate '+key+' row')
            return items
        self.cells=indexed('arms','arm','metric')
        self.effects=indexed('pairs','pair','metric')
        self.gates=indexed('gates','arm','endpoint')
        changes=defaultdict(dict)
        for r in records['differences']:
            key,block=r['pair'],int(r['block'])
            check(key in self.moves and block in blocks and block not in changes[key],
                  'misplaced or repeated migration contrast')
            changes[key][block]=int(float(r['raw_delta']))
        check(all(len(changes[k])==self.n for k in self.moves),'missing raw migration contrasts')
        self.migrations={key:list(changes[key].values()) for key in self.moves}
        if self.control:
            self.choices=records['tallies']
            self.cycles=[r for r in records['cycles'] if r['phase']=='blocks']
            check(sorted(r['arm'] for r in self.choices)==self.arms and
                  all(int(r['n'])==self.n for r in self.choices),'wrong strategy counts')
            check(sorted(int(r['block']) for r in self.cycles)==list(blocks),'wrong five-boot cycles')
        self.valid=sum(int(x['qualified']) for x in self.gates.values())
        check(all(int(x['n'])==self.n for x in self.cells.values()) and
              {a for a,k in self.cells}==set(self.arms),'missing formal record')
        check({a for a,k in self.effects}==set(self.moves),'missing contrast')
        check(all(e in ENDPOINTS for a,e in self.gates),'new endpoint')
        check(set(self.gates)=={(a,key.split('.')[1]) for a,key in self.cells if key.startswith('t.')},
              'timing gates and endpoints do not match')
        self.lines=[]
        if segment:
            check(self.control and all(r['qualified']=='0' for r in self.gates.values()) and all(
                row['qualified']=='0' for series in (self.cells,self.effects)
                for (_,key),row in series.items() if key.startswith('t.')),
                'split timings must remain descriptive')
            local=sum(int(r['local_pass']) for r in self.gates.values())
            if segment=='initial':
                criteria=(f'每臂 2 次预检、9 次正式启动。{len(self.gates)} 项中 {local} 项通过本段的预检稳定性'
                          '与读钟检查，仍缺同一宿主启动周期内的完整 12 个正式区组。')
            else:
                check(local==0 and all(not q['drift_pct'] for q in self.gates.values()),
                      'cannot reuse earlier screens after a restart')
                criteria='每臂 3 次正式启动。本段没有预检，漂移留空，只核对本段读钟精度。'
            self.lines.extend([criteria+'所有时延仅供描述。',''])
        else:
            self.lines.extend([f'每臂 2 次预检、12 次独立正式启动，共 {len(self.arms)*14} 次目标测量。'
                f'时延配置与端点组合共 {len(self.gates)} 项，{self.valid} 项合格。'
                '预检仅用于判定资格。若有任何一侧计时未过门槛，整项对照只作描述。',''])
        self.lines.extend([('A、B、C 分别为默认、静态增强、自适应。选择可在不同组改变，下面按策略比较。'
                      if self.control else
                      'F 为默认 PI，O 挂载仅观测，C 为有界读者服务，L 为原 FIFO50 服务。'
                      if self.reader else
                      'K0 默认 PI，K1 仅观测，K2 只加片，K3 只放置，K4 双开，K5 保留双开并关闭 PI 新增关联。'),''])

    def v(self,arm,metric,stat='median',scale=1):
        return fmt(self.cells.get((arm,metric),{}).get(stat),scale)

    def metrics(self,title,rows,stat='median'):
        self.lines.extend(['### '+title,''])
        table(self.lines,['字段',*self.arms],
              ([label,*[self.v(a,k,stat,scale) for a in self.arms]] for label,k,scale in rows
               if any((a,k) in self.cells for a in self.arms)))

    def pairs(self):
        self.lines.extend(['## 正式配对','',
            '百分比均按每组的左臂为基准，时延和成本下降为正，速率上升为正。同核率用百分点差，'
            '只描述位置。括号内为可计算配对的最小值与最大值。'
            f'基准非正时不计算相对量，表中列为缺项。有效配对少于 {self.n} 时在变化值旁标明数量。',''])
        if self.stream:
            measures=['m.ordinary_rate','m.throughput','m.same_pct','m.M_rate','m.M_max_gap',
                      't.ordinary_wait.p50','t.ordinary_wait.p99','t.H_wait.p99']
        elif self.reader:
            measures=['t.wait.p50','t.wait.p95','t.wait.p99','t.R1_work_wall.p50',
                      't.M0_finish.p50','t.M1_finish.p50','m.M0_max_gap','m.M1_max_gap']
        else:
            measures=['t.wait.p50','t.wait.p95','t.wait.p99','t.owner.p50','t.M_finish.p50','m.same_pct']
        measures.extend(['m.cpu','m.switches','m.migrations'])
        for m in measures:
            def build():
                for p in self.moves:
                    q=self.effects.get((p,m))
                    if q is None:
                        continue
                    u=' 百分点' if q['unit']=='pp' else '%'
                    meter=METRICS[m][2]
                    change='—' if not int(q['n']) else (fmt(q['median'],1,2)+u+
                           ' （'+fmt(q['min'],1,2)+'，'+fmt(q['max'],1,2)+'）')
                    if 0<int(q['n'])<self.n:
                        change+=f" 〔{q['n']}/{self.n}〕"
                    counts=' / '.join(q[k] for k in ('improved','equal','worse','undefined'))
                    yield [p.replace('/',' → '),fmt(q['benchmark'],meter),fmt(q['treatment'],meter),
                      change,counts,{'0':'仅描述' if self.segment else '未过','1':'合格','':'不适用'}[q['qualified']]]
            rows=list(build())
            if not rows or all(float(q['min'])==float(q['max'])==0
                               for (a,k),q in self.cells.items() if k==m):
                continue
            label,unit,_=METRICS[m]
            self.lines.extend(['### '+label+'（'+unit+'）',''])
            title='增 / 平 / 减 / 缺' if m=='m.same_pct' else '改善 / 平 / 退化 / 缺'
            table(self.lines,['基准 → 干预','基准中位','干预中位','变化中位（最小，最大）',title,'计时'],rows)

            if m=='m.migrations':
                self.lines.extend(['迁移次数常有零基准。为避免误读少数非零基准的百分比，'
                    f'下表另列全部 {self.n} 对的实际次数差（干预减基准）。正数表示迁移增加。',''])
                table(self.lines,['基准 → 干预','差值中位','最小','最大','减少 / 平 / 增加'],(
                    [p.replace('/',' → '),fmt(median(v)),fmt(min(v)),fmt(max(v)),
                     f"{sum(x<0 for x in v)} / {v.count(0)} / {sum(x>0 for x in v)}"]
                    for p,v in self.migrations.items()))

    def timing(self):
        legend=('本段没有预检。读钟失败数只计 3 次正式启动。' if self.segment=='resumed' else
                f'漂移用两次预检的 P50 差值除以较小值，读钟失败数含预检，共 {self.n+2} 次。')
        self.lines.extend(['## 所有计时端点','',
            f'单位 ms。分位值先在每次启动按最近秩计算，表列各臂 {self.n} 次分位值的中位数。'
            '最小、最大是全部正式请求的极值。'+legend+'≈0 表示数值非零，按表中精度显示为零。',''])
        def results():
            for end,label in ENDPOINTS.items():
                for arm in self.arms:
                    q=self.gates.get((arm,end))
                    if not q:
                        continue
                    def t(k,field='median'):
                        return duration(self.cells[arm,f't.{end}.{k}'][field])
                    yield [label,arm,t('minimum','min'),t('p50'),t('p95'),t('p99'),t('maximum','max'),
                           fmt(q['drift_pct'],1,2),q['failed_clock'],
                           '仅描述' if self.segment else '合格' if q['qualified']=='1' else '未过']
        table(self.lines,['端点','臂','最小','P50','P95','P99','最大','漂移 %','读钟失败','资格'],results())
        if self.reader:
            self.lines.extend(['写者可能先于某次公开读解锁调用返回，所以末读解锁返回至 W 获锁可为负。'
                '交叠时长和可观察窗口不定义越小越好。后台计时从共同放行开始。'
                '最长无进展间隔取放行至首个计算检查点以及后续相邻检查点之间的最大间隔，'
                '两次记录之间最多执行 32,768 次迭代。各自的工作完成时间另作时延检验。',''])
        if self.stream:
            self.lines.extend(['等待按 30 秒内发起的请求筛选。完成数按窗口内已释放统计。'
                '紧随 H 的等待从该普通请求最初发起计，可能早于 H 的获锁。'
                '同核率按本窗口内发起的请求排序，比较前一持有者工作结束前的 CPU 与下一位获锁时的 CPU。',''])

    def resources(self):
        self.lines.extend(['## 工作、进展与资源','',
            f'表中给出该配置 {self.n} 次正式启动的中位数。分任务表另列全部启动的最长间隔。CPU 按任务的调度运行时间计，'
            '包含最后一次排空。工作量固定的夹具用任务检查点间隔，持续流用完成之间的间隔，'
            '含观察窗口两端。间隔列为各次启动内最大值的中位数，末列另取全部启动的最大值。'
            '缺少观测的字段以 — 标示。',''])
        if self.stream:
            roles='L X Y H M'
            self.metrics('窗口内完成、竞争与交接',[
                ('所有已释放请求 / 秒','m.throughput',1),('普通已释放请求 / 秒','m.ordinary_rate',1),
                ('发起请求','m.requests',1),('实际睡眠请求','m.blocked',1),
                ('H 周期跳过','m.H_skipped',1),('窗口内开始但未完成','m.backlog',1),
                ('收尾排空','m.drained',1),('H 前普通交接','m.before_H',1),('H 后普通交接','m.after_H',1),
                ('同 vCPU 交接 %','m.same_pct',1),('实际 PI 提升','m.pi_up',1),('撤销','m.pi_down',1)])
        elif self.reader:
            roles='R0 R1 W M0 M1'
            self.metrics('读者工作与干扰机会',[
                ('每次启动请求数','m.requests',1),('R0 迭代','m.R0_iters',1),('R1 迭代','m.R1_iters',1),
                ('M0 + M1 迭代','m.M_iters',1),('两位读者','m.dual',1),('有效 EXT 同伴','m.eligible',1),
                ('同伴有后台入队','m.contended',1),('窗口 ≥2 ms','m.eligible_ms',1),
                ('窗口内离核 ≥0.1 ms','m.delayed',1),('写获锁早于末解锁返回','m.negative_post',1)])
        else:
            roles='L X H M'
            self.metrics('工作和依赖',[
                ('测量轮次','m.samples',1),('L 迭代','m.L_iters',1),('X 热读取','m.X_hot_reads',1),
                ('M 迭代','m.M_iters',1),('PI 提升','m.pi_up',1),('撤销','m.pi_down',1),
                ('M 在 L 结束前已开始','m.preempted',1),('X 同核首跑','m.first_same',1),
                ('X 同核获锁','m.got_same',1),('同核获锁 %','m.same_pct',1)])
        def work():
            for role in roles.split():
                for a in self.arms:
                    def val(key,scale=1,stat='median'):
                        return self.v(a,'m.'+role+'_'+key,stat,scale)
                    n=val('done')
                    if n=='—' and role in ('H','X','W'):
                        n=self.v(a,'m.requests')
                    if self.name=='handoff' and role=='H':
                        continue
                    if n=='0' and val('cpu',1e9) in ('0','—'):
                        continue
                    # Reader checkpoint gaps also have per-request distributions.
                    gaps=(f't.{role}_gap.maximum' if role in ('R0','R1')
                          else f'm.{role}_max_gap')
                    yield [role,a,n,val('cpu',1e9),val('switches'),val('migrations'),
                           self.v(a,gaps,'median',1e6),self.v(a,gaps,'max',1e6)]
        table(self.lines,['任务','臂','完成数','CPU 秒','切换','迁移','最大无进展间隔 ms','全组最长 ms'],work())
        if not self.stream:
            self.lines.extend([('固定工作中 W 按成功获锁数计。' if self.reader else
                 '固定工作中 X 按成功获锁数计。' if self.name=='handoff' else
                 '固定工作中 X 按成功获锁数计，H 按可中断请求正常取消并返回数计。')+
                '工作量相同无法单独证明持续公平性。',''])
        self.metrics('每次正式启动的资源中位数',[
            ('所有参与者 CPU 秒','m.cpu',1e9),('所有切换','m.switches',1),('所有迁移','m.migrations',1),
            ('服务线程 CPU 毫秒，含预热','m.helper_cpu',1e6),('服务线程启用 ms','m.service_start',1e6),
            ('服务线程退出 ms','m.service_stop',1e6),('调度器加载 ms','boot.attach_ns',1e6),
            ('调度器卸载 ms','boot.detach_ns',1e6),('整次执行宿主单调钟秒','boot.wall_ns',1e9),
            ('宿主所记七个线程 CPU 秒','boot.host_cpu_ns',1e9)])
        self.lines.extend(['宿主单调钟与客户时钟的差异另有[独立检查](../replay.md)，'
                           '二者不能相除推导 CPU 占用率。',''])

    def actions(self):
        self.lines.extend(['## 实际动作和拒绝','',
            f'以下为 {self.n} 次正式启动的累计计数，包含每次启动的预热和排空。'
            '拒绝和写入按动作计，同一轮可以有多次检查。额度为可用时间片，不能当成 CPU 消耗。'
            '未加载探针的配置不报告探针内部计数。控制策略层只对实际开销字段把无挂载、无动作记为零。',''])
        groups=[
            ('原候选','original'),('PI 补足','bridge'),('重新关联','rebind'),('缺少来源','no_source'),
            ('候选核验不符','bad_edge'),('实时资格不符','reject'),('关闭加片','off'),
            ('尝试加片','offer'),('实际写片','write'),('预算拒绝','deny'),('任务预算拒绝','deny_task'),
            ('锁预算拒绝','deny_lock'),('组预算拒绝','deny_group'),('无容量','no_cap'),
            ('写前取消','cancel'),('暂写后恢复','restore'),('撤回后见 RT 队首','retry_rt'),
            ('计划放置','nest_plan'),('提交 DSQ','nest_dsq'),('掩码拒绝','nest_mask'),
            ('锚过期','nest_stale'),('放置拒绝','nest_reject'),('基础记账','charge'),('未配对','missed'),
            ('重复','duplicate'),('证明错误','proof_err'),('事件丢失','lost')]
        if self.reader:
            groups=[('登记受理','peer_armed'),('登记条件不足','peer_ineligible'),('机会','peer_candidates'),
                    ('仅观测','peer_passive'),('实写','peer_grants'),('预算拒绝','peer_denies'),
                    ('任务预算拒绝','deny_task'),('锁预算拒绝','deny_lock'),('组预算拒绝','deny_group'),
                    ('无本地竞争','peer_no_load'),('无效','peer_invalid'),('事件丢失','peer_lost')]
        info=[(label,'a.'+k,1) for label,k in groups]
        info.extend([(label,'a.'+k,1e6) for label,k in (
            [('第二读者授权 ms','peer_ns')] if self.reader else
            [('写片额度 ms','total_ns'),('扣账 ms','debited_ns'),('撤回暂写 ms','restored_ns')])])
        if self.reader:
            info.extend([('L 实际派工','m.jobs',1),('L 被调度次数','m.helper_runs',1),
                         ('L 实际 CPU 毫秒','m.helper_cpu',1e6)])
        elif not self.control:
            info.extend([(label,'a.'+k,1) for label,k in [('紧急入队','urgent'),('vtime 提前','vtime'),
                         ('额外 kick','kick'),('优先派发','dispatch'),('原 helper','helper')]])
        self.metrics('累计动作',info,'sum')
        if self.control:
            self.lines.extend(['A 和 B 为静态对照，第五次启动只确认自适应臂 C 的实际配置。'
                               '默认表示初选 K0，退回表示评估增强后恢复 K0。',''])
            if self.reader:
                self.lines.extend(['臂名 C 表示自适应策略。配置名 C 表示给第二名读者加片，L 表示 FIFO50 辅助服务。',''])
            def distribution(row,prefix):
                counts={key[len(prefix):]:int(v) for key,v in row.items() if key.startswith(prefix)}
                check(sum(counts.values())==self.n,'wrong '+prefix+' count')
                return '、'.join(f'{k} × {v}' for k,v in counts.items() if v)
            def choices():
                for q in self.choices:
                    yield [q['arm'],distribution(q,'selected_'),q['service'],q['unused_service'],q['jobs'],
                           q['result_default'],q['result_keep'],q['result_rollback'],q['regression']]
            table(self.lines,['臂','初选配置','启用 L','零派工 L','派工','默认','建议保留','建议退回','退化触发'],choices())
            active,=[q for q in self.choices if q['arm']=='C']
            self.lines.extend([f"自适应臂 C 的 {self.n} 次独立确认中，实际应用了 {distribution(active,'actual_')}。",''])
            self.lines.extend(['以 A 为基准，按相同阈值检查 B 与 C。C 若选择默认，重复默认时的波动也可能超限。'
                         '每组每臂有多项超限也只计一次。计时警告为本次结算的分辨率检查，可与超限重合。',''])
            table(self.lines,['臂','增强超限','重复默认超限','合计','计时警告'],(
                  [q['arm'],q['regression'],q['natural_exceeds'],q['threshold_exceeded'],q['clock_warning']]
                  for q in self.choices if q['arm']!='A'))
            self.lines.extend([f'各类用时均为 {self.n} 个正式区组的累计数，单位为秒。决策与守卫用时包含三份计划的选择与授权。',''])
            def cost():
                for q in self.choices:
                    yield [q['arm'],*[fmt(q[k],1e9,5) for k in (
                        'profile_ns','decode_ns','decision_and_guard_ns','wall_ns','charged_ns','confirmation_ns')]]
            table(self.lines,['臂','前置观察 s','解码 s','决策与守卫 s','目标 s','合计不含确认 s','确认 s'],cost())
            self.lines.extend(['这些用时来自宿主单调钟。合计只包含表列四项，尚有写账、比较和复验。'
                       '静态策略的回退只是同口径评价，不代表另有确认启动。',''])
            check(int(active['confirmation_ns'])==sum(int(q['confirmation_ns']) for q in self.cycles) and
                  all(q['confirmation_ns']=='' for q in self.choices if q['arm']!='C'),
                  'actual confirmation cost must only appear for C')
            def total(k):
                return fmt(sum(int(q[k]) for q in self.cycles),1e9,3)
            self.lines.extend([f'这 {self.n} 组从观察启动到写入确认记录共 {total("whole_ns")} 秒。'
                f'每组五个客体，执行累计 {total("guests_ns")} 秒，客体以外累计 {total("outside_guests_ns")} 秒。'
                f'全流程含 A 与 B，详见[逐组记录]({ROOT}/control-report/cycles.csv)。',''])

    def render(self):
        self.pairs()
        self.resources()
        self.actions()
        self.timing()
        return self.lines


def batches(folder):
    # Use the same segment key in every table. The cross-segment tallies contain
    # event totals only and cannot supply per-segment elapsed times.
    records=defaultdict(lambda:defaultdict(list))
    for row in load_csv(folder/'gates.csv'):
        records[row['scene'],row.get('segment')]['gates'].append(row)
    names={n for n,segment in records}
    check(names and names<=set(LABELS),'unknown batch')
    parts={k for n,k in records}
    check(parts=={None} or (parts==set(SEGMENTS) and names<=set(POLICY)),'invalid segment set')
    files=['arms','pairs','differences']
    if names.intersection(POLICY):
        files+=['cycles','tallies']
    for field in files:
        file='segment-tallies' if field=='tallies' and None not in parts else field
        for row in load_csv(folder/(file+'.csv')):
            if field=='differences' and row['metric']!='m.migrations':
                continue
            key=row['scene'],row.get('segment')
            check(key in records,'missing gate or wrong segment for '+field)
            records[key][field].append(row)
    segments=(None,) if None in parts else SEGMENTS
    for n in names:
        check(all((n,k) in records for k in segments),'incomplete segment pair')
        yield n,[Scene(n,k,records[n,k]) for k in segments]


def generate(out,folders):
    out.mkdir(parents=True,exist_ok=False)
    studies={}
    for folder in folders:
        for name,scenes in batches(folder):
            check(name not in studies,'duplicate dataset')
            studies[name]=scenes
    pages=[]
    for name,title in LABELS.items():
        if name not in studies:
            continue
        scenes=studies[name]
        tag='control-report' if name in POLICY else 'report'
        boot='held' if name in POLICY else 'formal/'+name
        lines=[f'# {title}   ·   `{name}`','',
            f'[总目录](README.md)　[原始归档]({ROOT}/{boot}/index.json)　[逐次启动]({ROOT}/{tag}/boots.csv)　'
            f'[逐对原值]({ROOT}/{tag}/differences.csv)　[各项资格]({ROOT}/{tag}/gates.csv)','']
        if len(scenes)==2:
            lines.extend(['[重启前 9 组](#initial)　[重启后 3 组](#resumed)　'
                          f'[分段策略与开销]({ROOT}/{tag}/segment-tallies.csv)','',
                          '本页按两次宿主启动分别列出各臂统计与同组配对。'
                          '预检只属于前段，时延、吞吐及成本不跨段合并。',''])
        for scene in scenes:
            link=name+'.md'
            purpose='留出' if scene.control else '消融'
            if scene.segment:
                before=scene.segment=='initial'
                purpose='留出 · 前段' if before else '留出 · 续段'
                link+='#'+scene.segment
                label='重启前 · 第 1–9 组' if before else '重启后 · 第 10–12 组'
                lines.extend([f'<a id="{scene.segment}"></a>','',f'## {label}',''])
                lines.extend('#'+line if line.startswith('##') else line for line in scene.render())
            else:
                lines.extend(scene.render())
            pages.append([f'[{title}]({link})',purpose,'、'.join(scene.arms),len(scene.arms)*scene.n,
                          scene.valid,len(scene.gates)-scene.valid])
        (out/(name+'.md')).write_text('\n'.join(lines).rstrip()+'\n')
    intro=['# 全部正式对照与计时资格','',
           '按负载单列，包含全部不利对照。点开可核对逐臂分位数、极值、资源、动作与成对增减。'
           '计时项按配置和端点去重，含很短的诊断分段，不能用合格比例代替正确率。'
           '正式启动数不含预检、画像、确认和加载失败注入。','']
    if any(len(s)==2 for s in studies.values()):
        intro.extend(['留出实验按宿主重启前后分列。前段每臂 9 次正式启动，续段 3 次。'
                      '两段均未满足单一启动周期的完整计时条件，所有留出时延仅供描述。',''])
    table(intro,['实验','用途','配置','正式启动','计时合格项','未合格项'],pages)
    intro.extend(['[统计方法](../replay.md)　[原始证据]('+ROOT+'/)　'
                  '[生成程序](../../../../tests/proj63/kernadapt-cooperation/review_tables.py)',''])
    (out/'README.md').write_text('\n'.join(intro))
    print(len(studies),'workload pages,',len(pages),'independent tables,',
          sum(int(q[3]) for q in pages),'formal target boots')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('folders',type=Path,nargs='*')
    a=p.parse_args()
    generate(a.out,a.folders or [DATA/'report',DATA/'control-report'])
