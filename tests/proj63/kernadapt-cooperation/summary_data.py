# SPDX-License-Identifier: MIT
"""Shared display units only. Statistical directions remain in stats.py."""
import csv
from pathlib import Path
from hashlib import sha256

HERE=Path(__file__).resolve().parent
DATA=HERE.parents[2]/'evidence/proj63/2026-12-18-kernadapt-cooperation'
LABELS={
    'chain':'撤销后的双锁链','quiet':'安静单锁交接','periodic':'周期性高优先级请求','hot':'共享热数据',
    'r8-ext':'rwsem · 普通后台','r9-ext':'线程态 rwlock · 普通后台',
    'r8-fifo':'rwsem · FIFO 后台','r9-fifo':'线程态 rwlock · FIFO 后台',
    'residual':'新负载 · 双锁链','handoff':'新负载 · 仅普通交接','short':'新负载 · 短临界区',
    'clients':'新负载 · 持续客户','long-read':'新负载 · 长读段','fifo-read':'新负载 · FIFO 干扰',
    'idle-read':'新负载 · 安静读者'}
METRICS={
    't.wait.p50':('请求等待 P50','ms',1e6),'t.wait.p95':('请求等待 P95','ms',1e6),
    't.wait.p99':('请求等待 P99','ms',1e6),'t.wait.maximum':('单次启动最慢等待','ms',1e6),
    't.owner.p50':('L 工作段 P50','ms',1e6),'t.M_finish.p50':('M 完成 P50','ms',1e6),
    'm.ordinary_rate':('普通请求完成速率','次/s',1),'m.throughput':('全部请求完成速率','次/s',1),
    'm.same_pct':('同 vCPU 交接率','%',1),
    't.ordinary_wait.p50':('普通等待 P50','ms',1e6),'t.ordinary_wait.p99':('普通等待 P99','ms',1e6),
    't.H_wait.p99':('H 等待 P99','ms',1e6),'m.M_rate':('M 完成速率','份/s',1),
    'm.M0_max_gap':('M0 最长无进展间隔','ms',1e6),'m.M1_max_gap':('M1 最长无进展间隔','ms',1e6),
    'm.M_max_gap':('后台最长无进展间隔','ms',1e6),
    't.R0_work_wall.p50':('R0 工作段 P50','ms',1e6),'t.R1_work_wall.p50':('R1 工作段 P50','ms',1e6),
    't.M0_finish.p50':('M0 完成 P50','ms',1e6),'t.M1_finish.p50':('M1 完成 P50','ms',1e6),
    't.tail.p50':('末读段到写者获锁 P50','ms',1e6),
    'm.cpu':('参与线程 CPU 总量','s',1e9),'m.helper_cpu':('辅助线程 CPU','ms',1e6),
    'm.switches':('任务切换','次',1),'m.migrations':('任务迁移','次',1),
    'm.jobs':('实际派工','次',1),'a.write':('持锁者加片写入','次',1),
    'a.nest_dsq':('定向 DSQ 提交','次',1),'a.peer_grants':('附加读者服务','次',1)}


def check(v,name):
    if not v:
        raise ValueError(name)


def load_csv(path):
    with path.open(encoding='utf-8',newline='') as f:
        yield from csv.DictReader(f)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()
