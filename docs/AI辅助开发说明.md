# KernAdapt-PI 团队分工与 AI 使用说明

新疆大学 -xju- 队 · proj63「Linux 锁优先级传递」

**项目负责人、队长　周璟逸**　　**队员　李睿林、程杨旭辉**

## 团队分工

<a id="模块分工确认"></a>

2026 年 12 月 23 日，周璟逸汇总三名队员对下列 24 项模块分工和成果归属的确认。各项职责及证据见[模块核签表](#模块核签表)。

| 队员署名 | 模块 | 技术职责 | 确认状态 |
| --- | --- | --- | --- |
| 周璟逸 | 01–08 | 负责总体架构与系统集成，衔接内核优先级传递和 LockCoop，集成跨锁依赖与撤销恢复用例，负责版本管理、竞赛演示和社区投稿。 | 已确认 |
| 李睿林 | 09–16 | 参与 KernAdapt 共同开发，负责三类锁内核实现复核，审查共享读者登记、保护锁、优先级传递与撤销恢复，核对同锁身份和调度动作。 | 已确认 |
| 程杨旭辉 | 17–24 | 负责 QEMU/KVM 与 Docker 环境复现、调度事件观测、性能评测和数据分析，核对等待时延、写者公平性、策略回退及后台任务开销。 | 已确认 |

## 第四阶段核心机制研发与实验验证

项目负责人周璟逸参与多读者优先级继承、公平准入、有界优先级交接及撤销恢复等核心机制的研发，制定技术路线，设计实验方案并组织实施。周璟逸统筹七轮独立研发、性能分析和回归验证，负责候选方案选型、关键技术决策、实验结论审查、系统集成及最终交付验收。

AI 辅助开发内核补丁、编写测试程序、构建内核、执行实验、分析日志、复算数据及整理技术文档。新增的 32 次串行冷启动按原判定记录，实验条件与失败样本见[专项报告](proj63/第四阶段专项研发报告.md)和[补充实验复核](../evidence/proj63/2026-12-26-stage4/supplement/README.md)。

[RC1 人工终审](proj63/stage4-hold.md#人工终审)仅覆盖当时的候选版本。

## 最终验收与交付确认

**项目负责人及最终验收人　周璟逸**

本人确认以 Q 作为正式参赛版本，保留原有 RC1 可选扩展，独立交付第四阶段公平性增强补丁、配套测试、专项研发报告及实验验证材料。新增扩展默认关闭，两份 Linux 修正单独选用。第四阶段正式性能验收状态保留 **HOLD**。

**验收确认人　周璟逸**　　**确认日期　2026 年 12 月 26 日**

## AI 辅助开发

- **GPT-6.3 Astra、GPT-6.2 Astra** 参与方案设计，直接编写或修改内核补丁、BPF、加载器、测试夹具及控制面代码，协助排查热锁故障、编排隔离客体实验和编写回归脚本。早期 [completion 扩展](../evidence/proj63/2026-12-09-completion-next/README.md)的实验性开发与自动审查由 AI 完成。
- **DeepSeek-V4.1-Flash、Gemini Hydrogen** 分别审阅项目材料，交叉核对技术结论和证据，协助修订报告、答辩稿及演示材料。模型审阅不计入实机实验或人工验收。

团队负责确定同锁判断条件、读者登记边界、实验分组与结论取舍。性能数据来自[客体记录](复核入口与证据范围.md)。连续控制在运行时按固定规则决策，不调用模型服务。LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。详见[原作与本届增量说明](原作与本届增量说明.md)。

## 模块核签表

### 周璟逸 · 依赖传递与系统集成

| 任务 | 代码与材料 | 技术责任及复核依据 |
| --- | --- | --- |
| 01　普通 mutex 接入 | [PI 接口](../kernel/patches/proj63/ordinary-mutex-pi.patch) · [慢路径](../kernel/patches/proj63/ordinary-mutex-typed-slowpath.patch) | 对照 `proj63_mutex_lock_slowpath` 与释放路径，区分默认配置和 PI 配置。核对[双锁传递与逐级恢复](../evidence/proj63/2026-12-15-p0/facts/history/README.md)。 |
| 02　rwsem 写锁接入 | [普通写锁补丁](../kernel/patches/proj63/ordinary-rwsem-pi.patch) | 跟踪 `rwsem_note_writer` 和 `rwsem_pi_write_lock` 的写持有者身份。与李睿林负责的读者登记路径分开核对。[锁接口说明](../kernel/locking/rwsem/README.md) |
| 03　线程态 rwlock 接口 | [线程态接入](../kernel/patches/proj63/thread-rwlock-pi.patch) · [观测接口](../kernel/patches/proj63/thread-rwlock-observe.patch) | 区分允许睡眠的显式接口与原生自旋接口。核对 [UDF 调用点](proj63/stage3/udf.md)，不把 IRQ、BH 和原子上下文纳入迁移范围。 |
| 04　跨锁链与撤销次序 | [联合夹具](../tests/proj63/stage3/joint.c) · [早期跨锁验证](../evidence/log/mixed/docker-11/container-boot/snapshots.csv) | 对照 `edge`、`run_joint` 和两条取消链。说明高优等待退出后为何保留 59，交接后如何恢复 89。[Q 联合调试](proj63/stage3/final.md#功能与工程复核) |
| 05　内核版本与补丁顺序 | [容器配方](../envr/docker/mixed11/Dockerfile) · [构建入口](../kernel/patches/stage3/qplain.sh) | 对齐 `2f27f501` 的 Mixed 11 和[后期 Q 构建路线](../kernel/patches/stage3/Q.md)。区分基础补丁、Q 增量和诊断镜像。 |
| 06　批次决策与执行边界 | [lock_batch.py](../src/agent/lock_batch.py) · [架构图](img/architecture/proj63.svg) | 按 `select`、`decision`、`preflight` 核对画像、策略清单和执行前条件，明确控制器只改变下一次启动的策略。[连续控制](proj63/kernadapt-cooperation/continuous.md) |
| 07　集成与竞赛展示 | [本届技术报告](KernAdapt-PI-技术报告.md) · [演示稿](演示/KernAdapt-PI-答辩PPT.pptx) | 统一三层架构、模块名称、受测版本及数据基线。区分原生锁六项、FIFO 调度实验和 Q 压力窗口。[组件来源](原作与本届增量说明.md) |
| 08　版本发布与社区沟通 | [社区投稿](社区投稿.md) · [署名说明](NOTICE.md) | 核对版本身份、变更范围和发布入口。Jingyi Zhou 署名提交的独立 futex 自测试已有公开邮件归档。投稿范围与锁层主线状态分列。 |

### 李睿林 · 锁层复核与调度协同

| 任务 | 代码与材料 | 技术责任及复核依据 |
| --- | --- | --- |
| 09　读者登记与退出 | [读者 PI](../kernel/patches/proj63/rwsem-reader-pi.patch) · [快速路径](../kernel/patches/proj63/rwsem-reader-fast.patch) | 复核 `proj63_reader_acquired` 和 `proj63_reader_releasing` 的登记、嵌套深度及释放次序。区分[登记读者与匿名读者](proj63/kernadapt-cooperation/readers.md)。 |
| 10　读者排空与写者进展 | [写者推进](../kernel/patches/proj63/rwsem-writer-progress.patch) · [Q 补丁](../kernel/patches/stage3/first4.patch) | 对照历史读者准入与 Q 冷提示预约。核对双槽写排他、等待取消和预约老化。4 ms 是触发期限。[算法与采用条件](proj63/stage3/final.md#算法与采用条件) |
| 11　三类锁事件映射 | [mutex](../src/lockcoop/src/sched_ext/include/scx/lockcoop_mutex_pi.bpf.h) · [rwsem](../src/lockcoop/src/sched_ext/include/scx/lockcoop_rwsem_pi.bpf.h) · [线程态 rwlock](../src/lockcoop/src/sched_ext/include/scx/lockcoop_thread_rwlock.bpf.h) | 复核加锁、阻塞、交接及解锁的事件匹配，区分内核 PI 与 eBPF 观测的作用。[观测依据](proj63/kernadapt-cooperation/qualification.md) |
| 12　同锁身份与资格 | [同锁检查](../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka.bpf.h) · [读者检查](../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka_reader.bpf.h) | 核对 `ka_live`、`ka_allow`、`ka_guard_live`，排除过期提示和已交接关系。对照[暂写后校验与恢复](proj63/kernadapt-cooperation/same-lock.md#热锁预检与修订)。 |
| 13　调度回调与共享队列 | [调度器主体](../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c) | 从 `SCX_OPS_DEFINE` 追踪初始化、选核、入队、派发、运行与停止回调，核对 `scx_bpf_create_dsq` 创建的共享队列。[机制分层](proj63/kernadapt-cooperation/architecture.md) |
| 14　LockBoost 加片上限 | [有界加片对照](../src/lockcoop/src/sched_ext/scx_lockboost.bpf.c) · [独立策略](../src/lockcoop/src/sched_ext/scx_lockboost5.bpf.c) | 区分独立实现与本次同对象消融。核对 `bounded_boost_grant_ns` 与时间片上限，对照 K0、K1、K2，解释后台任务的完成代价。[双锁链](proj63/kernadapt-cooperation/chain.md) |
| 15　LockNest 选核 | [单独选核对照](../src/lockcoop/src/sched_ext/scx_locknest.bpf.c) · [放置校验](../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka.bpf.h) | 跟踪 `ka_placement_valid`、`ka_place` 和 `lockcoop_select_cpu`。区分选核、首次实际运行和最终获锁三个时点。[交接时间轴](proj63/kernadapt-cooperation/qualification.md) |
| 16　加载与用户态同步 | [加载器](../src/lockcoop/src/sched_ext/scx_lockcoop.c) · [参数校验](../src/lockcoop/src/sched_ext/include/scx/lockcoop_ka_loader.h) · [同步接口](../src/lockcoop/src/sched_ext/lockcoop_user_sync.c) | 区分 `ka_configure` 配置、锁事件输出与用户态注解。核查加载参数及观测接口，说明哪些能力用于本届内核实验。[使用范围](proj63/kernadapt-cooperation/architecture.md) |

### 程杨旭辉 · 实验复现与数据分析

| 任务 | 代码与材料 | 技术责任及复核依据 |
| --- | --- | --- |
| 17　实验环境与版本 | [Mixed 11 手册](proj63/MIXED11_REPRODUCE.md) · [环境配置](环境配置与复现.md) | 核对 QEMU、Docker、内核配置、虚拟 CPU 放置与镜像身份。将早期 ARM64、RISC-V 兼容记录与后期 x86-64 实验分开。[平台与版本](复核入口与证据范围.md#已测平台与版本) |
| 18　功能矩阵与长稳记录 | [配置矩阵](../evidence/proj63/2026-12-20-final/matrix.json) · [运行区间](../evidence/proj63/2026-12-20-final/intervals.json) | 核对 12 种可达配置和 4 种调试状态，以及 153,063 轮联合验证。分别统计阻塞、取消与显式等待次数。[功能记录](proj63/stage3/final.md#功能与工程复核) |
| 19　原生锁等待分位数 | [六项复算](../tests/proj63/latency16/review/from_git.py) | 以 `replay` 和 `check_pair` 核对每次冷启动的 256 次预热、1,024 次争用和 12 对降幅中位数。[原表](原生锁时延原表.md) |
| 20　调度事件与消融 | [协同重放](../tests/proj63/judge/coop.py) · [调度事件](proj63/kernadapt-cooperation/qualification.md) | 分开检查同锁身份、时间片实际写入、目标 CPU 与首跑位置。按八组实验的预检和正式数据核对收益及后台代价。[分组表](proj63/kernadapt-cooperation/tables/README.md) |
| 21　连续控制与回退 | [控制面复核](../tests/proj63/kernadapt-cooperation/continuous/verify.py) · [策略记录](../evidence/proj63/2026-12-20-control/results/tables/decisions.csv) | 核对 14 个预检与 84 个正式区组，分清默认 PI、固定增强和自适应策略。检查 FIFO 的 44.35% 配对降幅和长读段 12 组回退。[计时资格](proj63/kernadapt-cooperation/continuous-tables.md) |
| 22　低优写者服务与排空 | [原件校验](../tests/proj63/stage3-final/verify_q.py) · [逐窗导出](../scripts/export_q_windows.py) | 分别核对 39/128、0/128 两组零服务窗口，107 个截止未决窗口和 7.524 ms 最长完整等待。[逐窗数据](data/q-windows.csv) |
| 23　性能代价与统计方向 | [发布复核](../scripts/review_release.py) · [反例测试](../tests/regression/test_review_release.py) | 统一等待、吞吐、后台完成和整体完成的比较方向。核对缺失配对、重复窗口及方向错误能否被拒绝。[四项对照](复核入口与证据范围.md#性能代价与使用范围) |
| 24　归档、来源与复现入口 | [实验索引](README.md#按需获取实验材料) · [检出规则](../envr/review.sparse) · [来源清单](第三方来源与许可证.md#随包二进制与来源核对) | 区分 111 批证据中的历史批次、完整归档与轻量复核范围。核对包名、版本、对象摘要和上游声明，保留实验版本标识。 |
