# KernAdapt 原作机制与本届赛题融合审计报告

**2026 年 12 月 18 日 · 基线 `cd8fd1f`**　本文核对该版本之前的证据。后续实测见[协同调度结果](README.md)。

本届锁层有能力在 H 取消后正确撤销捐赠。剩下的问题是普通 X 仍在等 A，恢复 EXT 的 L 仍会和后台任务竞争 CPU。最有鉴别力的验证是跟踪**同一次持有期间** H 的撤销、X 的有效等待、L 的真实加片和 X 的首次运行。四项各自成立，仍不足以证明它们发生在同一个请求里。

## 起点和资料链

- LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。 [版本比较记录](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/remote.json)核对协同研究的起点 `cd8fd1f21c1cbea006d4436ff505e80a8b135623`。
- [原作仓库](https://gitcode.com/qq_51183872/KernAdapt)保留孙健康／OSKernel 的历史署名。Git 对象 `c69ae749f5a18ce993204f8be65c1d57e7a2da86` 是开发基线的祖先。按此对象导出源码、原讲稿、问答、演示和论文。PPTX 共 57 页，正文为 57 张 PNG，按每页关系提取，与同页 PDF 渲染结果和讲稿对读。[每页 PNG 指纹及缩略图灰度平均绝对差](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/slides.tsv)只作版本核查。[历史归档](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/e6fcd4d8bcdf806cb21860bc37bb0a7fc5a8fcda/docs/archive/upstream/presentation)中的演示主件、讲稿和问答与[原作对应目录](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/c69ae749f5a18ce993204f8be65c1d57e7a2da86/presentation) 字节未变。
- [原作逐文件摘要](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/original.sha256.gz)、[原作到起点改动](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/original-all.tsv.gz)、[源码子集](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/original-src.tsv)、[保护的树对象](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/base.txt)可逐层核对。起点相对原作 src 下 9 个文件修改、5 个新增，没有删除。主体差异集中在 PI 适配器、观测与加载器、owner-progress 负载和工具兼容。agent 与 skills 没有本届锁输入。FlowCausal 两处历史小改与此轮无关。用 `git diff --name-status cd8fd1f HEAD` 单独检查本轮。
- 赛题关注优先级继承、沿链传递、撤销恢复和宏控制，协同消融为本队研究选择。[题面对照](../../../evidence/proj63/2026-12-16-latency/acceptance/topic.md)及 [PriChain 归档核验](../PriChain对照与指标核验.md)已交叉检查。PriChain `74f8f597` 使用 Linux 4.19.325 的独立锁，原生与候选中线程和睡眠安排不同，26.85% 不能用作同负载 P99 目标。沿用固定参与者、相同负载和逐次计时。不移植第三方锁或演示。

## 从原作到本届的技术对应

以下简称 B 为 `src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c`，L 为同目录 `scx_lockcoop.c`，路径和函数以对应版本为准。

| 原作机制 | 原始代码入口 | 当前接入状态 | 已有证据 | 尚缺能力 | 本轮扩展方案 | 验收指标 |
|---|---|---|---|---|---|---|
| 逐锁身份 | `include/scx/lock_observe.bpf.h` 的 lock_key，B 的 lock_owners、waiters、add_waiter、remove_waiter_value | c69 同步族区分作用域，新增普通 mutex、rwsem 和显式线程锁 PI 适配 | E1 附录 A2/A3 及 12-07 压力记录 | 地址重用、同 TID 新代、旧关系和真实阻塞易混 | 公开对象与 backend 单独取证，匹配两端 birth，给测试实例明确生命周期 | 改错任一身份或依赖已撤销时不能产生动作 |
| LockBoost | B 的 contended_tasks、choose_boost_kind、boost_owner_on_run、lockcoop_tick | lc_mutex_begin 仅普通请求进入 add_waiter，interruptible 单独观察，lc_skip_slice 保护 RT | 普通 EXT 正控 537 次，另批 1039 次 | FIFO 捐赠结束和剩余等待没有在一条链上核对 | 真实 X 阻塞后检查原三级预算，在 EXT 资格恢复后仅使用原有限加片 | 真实 slice 差为正、预算可核，零跨锁和 RT 误加 |
| 时间片与公平 | B 的 refill_budget、boost_budget_allowed、boost_longcs_blocked、mark_owner_unlock、lockcoop_stopping | task/lock/cgroup 令牌按时间补充，默认参数依赖 profile，有限增量随运行消耗 | phase3b 报告同时记录数据库与 victim | 配置切换可能改基础记账，入队捷径可能另给时间 | 固定记账与压力维护，区分申请、拒绝、扣账、实写，报告 M 完成量 | 所有模式上限固定，长临界区停发，记录最大停顿 |
| LockNest | B 的 refresh_anchor、anchor_fresh、maturity_admitted、lockcoop_select_cpu、dispatch_default | 锁持有和释放记录 CPU，已接入 cpus_ptr、队列限制、冷却和可选 idle-prev | 用户锁 16/16 direct，16 次掩码回退 | 绑核 FIFO 无回调，用户锁无法证明同一内核锁 | 给 EXT X 多 CPU，记录失效、选核、DSQ、sched_switch、获锁 | 直接选择与首跑关联，零越界，过期回退，不推断物理缓存 |
| 资源域 | L 的 evidence scope allow map，B 的 evidence_allowed、CPU mask 测试 | 证据准入和作业亲和性分别执行 | phase3c 仅限服务 cgroup 时 TPS 约 5362→1306 | 全局系统探针可污染夹具计数 | 限定实验对象和参与者，独立核验宿主 vCPU 线程与客体任务掩码 | 环境同构，非实验对象不进动作账 |
| 实际依赖与服务 | `src/flowcausal/src/bpf/scx_flowcausal_v2.bpf.c` 的 flow_v2_wait_event、flow_v2_wait_switch、flow_v2_stopping | 工作流独立，过滤 WNOHANG，实际睡眠确认，计入原会话 | E3，4 CPU 八工作流平均改善 7.32%，整批耗时增加 2.65% | 进入锁 API 和真实等待不同 | 只借鉴实际阻塞与按消耗记账，锁层仍独立决策 | 分开报告请求、在队、离核运行状态与其他任务代价 |
| 负载和策略 | `src/agent/profile_builder.py`、`state_ledger.py`、`src/skills/scheduler_skill_cards.json` | 原入口主要针对 MariaDB/RocksDB 和系统状态 | E2、原作 tests/kernadapt 汇总 | 没有剩余普通等待、登记读者与动作成本 | 增加锁负载统计和经验证候选，按批次决策 | 只用先验与观测，留出负载不参与调参 |
| 检查、评价和恢复 | `runtime_guard.py` 的 evaluate_policy_context，`scx_executor.py` 的状态与执行清单，`critic.py`、`provenance.py` | 原执行器默认面向本机 | 原作 600 次决策中 147 次执行、114 次正效用、2 次违反至少一项约束 | 本轮不能在宿主加载调度器 | 用受限客体执行入口，保留策略检查、清单和结果图 | 失败拒绝、退化恢复、卸载与重测均留痕 |

## 原作材料怎样约束实验

1. [原讲稿](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/c69ae749f5a18ce993204f8be65c1d57e7a2da86/presentation/逐页讲稿.md)第 9–11、15 页和 [问答](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/c69ae749f5a18ce993204f8be65c1d57e7a2da86/presentation/答辩问答.md)把锁释放前的推进、释放后的放置、共存工作三件事分开。E1 图 10 对应 2–16 个后台任务下相对仅放置的增量，不能移用到本届。E1 补充附录 A4 的 28,020 个 owner-delay 样本只有 524 次扩展，零工作样本的自适应控制为零。原作 `tests/lockcoop/records/eurosys_lockboost_phase3b_experiment_report.md` 还记录混合负载下数据库 P99 增加约 9.7%。不能只统计有动作的窗口。
2. 第 37–42 页对应证据等级、清理与机制消融。E1 附录列出起始阈值 4、范围 2–16，100 ms 令牌周期，20/40/40%，锚点 2 s。具体执行值要看 L 的参数与 profile。原表 `mariadb_resource_anchor_arm_ablation_runs10_cases.csv` 在 256 线程下 full/none 为 4790.548/1782.098 ≈ 2.69，CV 0.044134，分母并非 first 的 2601.745。phase3a4 记录弱唤醒源变核会引起反复重置，成熟度仍为可选。`docs/benchmarks.md` 中跨批的 5.30× 与重放同批 140 条的 4.8215× 分开。
3. 第 19–24 页与 E3 将等待确认和资源上限绑定。第 26–29、52–56 页与 E2 把决策、风险拒绝、执行恢复分层。147 次中零严重退化仍有单侧 90% 上界 1.55%。本轮不据此声称零风险，也不叠加三个模块的成绩。[原作说明书](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/docs/upstream/%E4%BD%9C%E5%93%81%E8%AF%B4%E6%98%8E%E4%B9%A6.pdf) 第五、六章、[原作设计](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/docs/upstream/%E5%BC%80%E5%8F%91%E8%AE%BE%E8%AE%A1%E6%96%87%E6%A1%A3.pdf) 的接口与状态、`docs/{architecture,benchmarks,integration}.md` 和源文件交叉核对，原作次级试验记录与论文批次各自保留。

## 历史证据复核

从完整仓库执行 `bash tests/proj63/kernadapt-cooperation/history.sh`。[重放输出](../../../evidence/proj63/2026-12-18-kernadapt-cooperation/freeze/history.txt)含按预期拒绝的坏串口。下表日期均为 2026 年 12 月，目录均在 `evidence/proj63` 下。以下是归档复算，未将其计为新冷启动。

| 目录末段 | 可以复用 | 不能外推 |
|---|---|---|
| 07-pressure-final | 12 次启动、32 FIFO 等待、537 次同锁加片，按注册时刻追溯独立来源 | joint 11/12，不能拼接两批。未覆盖新 F |
| 07-kernel-nest-boundary | separate 组 32 个内核交接，宏开 16 个真实 120→19→120 | H 为 FIFO 且绑核，交接区间无该选核回调 |
| 07-nest-placement | 32 个用户锁请求，直放与掩码拒绝各半，sched_switch 核对 | pthread 与内核 mutex 的对象不同 |
| 07-phase3-four-mode | 16 次启动、128 个反转，诊断正控 30/243 个关联动作，ready 单列 1039 | TCG 中观测整体开销很大，调度器与探针同时变动 |
| 07-phase4-kernel | 128 个场景、80 条具名等待，反转受益主要来自 PI | 每臂 4 次启动，无可靠 P99，多等待与双锁链未同向改善 |
| 07-phase4-search | 28 次启动、140 个窗口及 8 次敏感性试验，三个参数方案均未入选 | pthread、3 秒窗口、直方图上界 |
| 08-nest-idle-prev | 8 次合格关移动 2→1，8 次合格开保留 2。早批有编译干扰，后批独立 | 另有真实三类锁旧镜像，未启普通读者自动 PI |
| 09-k-factorial | 42 次正式对照启动，另有 owner 证明与逐操作诊断 | completion helper 的票据服务不代表同锁普通等待 |
| 16-latency | 126 份串口、322,560 条记录复算全部六项，前五 F、最后 L | SCX 关闭，最后一项 L 的 jobs 为 0。原有时延和复现入口保持原样 |
| `tests/cooperation` 和 `evidence/log/cooperation` | 生命周期、旧四模式、读者捐赠、取消与 guard 原型均按原判据重放 | clean C 单线程 TCG、MTTCG panic、运行读者超时和独立 opt-in 原型分别处理，不移入 F |

## 风险和最小改动计划

F 依次应用 P0 五片和 latency16 的 24 片。Linux 6.18 `kernel/locking/rtmutex.c` 中 `trace_contention_begin` 在 `task_blocks_on_rt_mutex` 前，必须再取 `pi_blocked_on` 的 task、lock 和真实 owner，不能把 begin 当成已睡眠。`kernel/sched/core.c:rt_mutex_setprio` 的通知在最终状态改变前，须补采实际类。`select_task_rq` 对单 CPU 和禁迁移的任务可绕开类选核，`kernel/sched/ext.c:select_task_rq_scx` 也无法代替 RT 类。不同可用性分母单列。

B 原 `boost_enabled=false` 影响 `lockcoop_stopping`，`--sensor-only` 同时关掉锚点与压力维护，直接用两者都不能做单因素实验。原 `dispatch_runnable_owner_soon` 的调用在私有 futex 处理分支，不应宣称普通 mutex 触发。拟在同 ELF 增加默认不启用的实验开关，K1–K5 固定基础调度、公共探针和同一记账，分别允许真实 slice 与放置，限制急迫入队、vtime、kick、dispatch 和 helper。K5 保留安全检查和独立诊断，切断从 PI 等待表到压力与锚点的增量更新。对 F 不存在的原生 `__mutex_lock_slowpath` 不能假装已挂载原版探针。

测试仅增加独立客体夹具、配置和采集器，不改变公共锁。先检查完整加载、三类锁、无动作和卸载，再做单锁、递归、取消保留其他捐赠、独立负例和预检。正式批次前另行冻结参数与判据。双读者先量窗口，无法安全核对时停在纯观测。控制面只管一次性客体。

原项目、Linux 与本届实现各自保留原署名与许可，见[贡献说明](../../ATTRIBUTION-PROJ63.md)。协同调度的模块职责和工具参与范围见[团队确认页](../../AI辅助开发说明.md)。
