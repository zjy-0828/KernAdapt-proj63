# #09、#10 和 #15 的调试客体审查

2026-12-20 05:08:49（UTC+8）开始。Codex 辅助离线复核，未代签。以本机 WSL2 Ubuntu-22.04 内 Linux 6.18.0 x86-64 SMP 非 RT、`cancel01` 和 `cancel02` 诊断目录为准。没有启动新客体。历史 C 的 5 秒超时、Guard v2 原型和本轮 F 分列。参见[同题对照](../PriChain对照与指标核验.md)。以下行号对应 `cancel02` 留存源码。

## #09 释放与抢占

`rwsem.c:1531–1569,2645–2657` 在 lockdep 的 rwsem_release 返回后处理已登记的当前任务。匿名读者、非任务上下文或深度尚未归零的读者均不额外关抢占。最后一级先禁抢占、清空槽，再尝试 release cmpxchg。成功时调用方仍负责物理释放。失败进入保守慢路或提前发布分支。只有 helper 返回 true 时，调用方才在物理释放后执行一次 preempt_enable。

- `rtmutex.c:1413–1471` 在原始 wait_lock 内检查等待树。空树走安全解锁，可重试。有等待者时在 PI 锁内撤销捐赠、选择下家，释放 wait_lock 后再冲刷唤醒队列。mark_wakeup_next_waiter 内额外的禁抢占与 rt_mutex_wake_up_q 的恢复配对。没有等待 completion 或显式调度。调度器唤醒与优先级回调可以耗时，不能由此推断时长上界。
- `rwbase_rt.c:150–212,370–389` 的物理计数仅减一次。末读者在门锁的 wait_lock 下重查计数和 sleeping_for_count。已换代或写者仍在排 guard 时可直接返回。写者在同一把锁内发布睡眠状态和检查零值。需要唤醒时另加的一层抢占计数仍由 rt_mutex_wake_up_q 恢复。睡眠调用位于写者等待路径。
- `rwsem.c:1493–1525` 的提前发布分支要求关闭三项锁调试开关，且核对守卫持有者、首个等待者、写门持有者和计数。该分支先执行 __up_read，再唤醒，published 阻止二次减计数。当前配置不覆盖此分支或成功的快解锁。现有探针仅承认 slow 和 deferred，调试关闭后若 cmpxchg 成功，stage 0 会拒绝未标记的快路。复用前需单独标记成功快路。本次没有改动候选。

调试镜像 b9e897a35e43 的最终 .config 开启 PREEMPT、PREEMPT_COUNT、PROVE_LOCKING、LOCKDEP、DEBUG_ATOMIC_SLEEP、DEBUG_RT_MUTEXES、DEBUG_RWSEMS 和 DEBUG_LOCK_ALLOC。每组 20 靴，每靴 10,000 次双写者排队，交替取消首写者或无信号。共 600,000 次慢路，探针内深度一致且返回后恢复，300,000 次取消。每靴按第 9,900 个有序值取 P99。仅保留每靴统计，未计算混合 P99。计时为关抢占后至恢复前的探针内区间，包含部分探针开销。

| vCPU | 各靴 P99 范围 ns | 最大 ns |
|---|---:|---:|
| 2 | 2,776–20,438 | 558,871 |
| 4 | 19,286–60,455 | 471,746 |
| 6 | 17,914–69,191 | 1,611,230 |

## #10 运行读者取消

原 F 的 smoke 运行读者两次响应 1,511,315,398 和 1,971,562,453 ns，均超 100 ms，仍在 5 秒内返回。候选为 35,958 和 28,454 ns。两份诊断镜像同时存在 claim 和 signal 两处差异，未单独证明归因。rwsem.c:1418–1422 局部包含 rtmutex.c，signal.patch 在 TASK_KILLABLE 下清除自旋提示，保留 wait_lock 下先尝试获取再检查信号的顺序，后续正常调度。该改动影响局部所有可杀等待，包括门锁。守卫取消经 rwsem.c:1849–1879 和 rwbase_rt.c:317–327 恢复读偏置并释放写门。w_cpu 只是发送前的 CPU 状态采样，不能据此直接断言自旋时长。

| 4 vCPU 组 | 明细 | 取消 | 授予 | 取消 P99 ns | 最大 ns |
|---|---:|---:|---:|---:|---:|
| 固定顺序 | 800 | 400 | 400 | 156,778 | 190,317 |
| 运行 | 1,000 | 17 | 983 | 240,457 | 240,457 |
| 休眠 | 1,000 | 457 | 543 | 332,086 | 1,232,861 |
| 同槽交替 | 1,000 | 222 | 778 | 138,850 | 216,867 |

固定顺序覆盖两种读者、两个槽、信号与授予先到，各 100 次。随机三组共享 20 靴，每组每靴 50 次，含 5 次无信号和 25 次双写者。合计 3,800 次重取成功。按发送调用前至 API 返回计，1,096 次取消均在 100 ms 内，P99 为 190,958 ns。两份 smoke 和释放批次单列。未重跑 C、诊断 C 和 Guard v2。

## #15 共享路径

| 补丁 | 直接修改或接入方式 |
|---|---|
| ordinary-rwsem-pi | rwsem.h 和 rwsem.c 选用既有 rwbase_rt.c，调用读写、try、降级 |
| rwsem-reader-pi / rwsem-reader-fast | 前者改 rwbase_rt.c，宏接入 drain_reader_owners，后者只改 rwsem.c |
| thread-rwlock-pi / rwlock-opt/writer-gate | 前者封装线程态入口，后者修改 rwbase_rt.c 与 rwsem.c，新增 mode 参数和三个导出，普通路径传 false |
| rwsem-writer-progress | 修改 rwbase_rt.c、rwsem.c 及头文件，接入 grant_deadline、grant_readers、take_empty，需核对与 gate 的版本依赖 |
| thread-rwlock-observe | 通过头文件、Kconfig、Makefile 和独立 C 包装导出四个入口，未直接修改 rwbase |
| 上游 RT 且项目宏关 | 仅为兼容对照，当前没有该组合的结果 |

两份 smoke 各仅 1 次匿名末读者、计数取消、降级和 3 次空门重取。没有刻意延迟到换代的探针。不能替代五组各 20 靴 × 1,000 次的独立验收。

## 离线复核

运行 `python3 -B cancel_check.py ~/ka-stage3-1220`。首个 race 目录直接名为 race。共 83 次启动，核对构建清单、调试配置、身份、QMP、绑核快照、串口顺序、结果、重复与重叠。释放和 progress 仅能核对客体断言及汇总。各靴均见 ACPI 创建 genetlink family 失败的启动消息，未见锁序、睡眠或抢占告警。matrix01 退出 75 未启动，后续 matrix02、release02 退出 0。

