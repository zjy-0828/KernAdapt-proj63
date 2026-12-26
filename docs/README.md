# KernAdapt-PI 资料索引

[项目首页](../README.md)　·　[赛题原文](../evidence/proj63/2026-12-06-route-review/official/live-topic.json)　·　[演示视频与答辩 PPT](演示/README.md)

| 阅读目的 | 推荐材料 | 内容 |
| :--- | :--- | :--- |
| 了解作品 | **[作品文档 · 设计开发报告](proj63/设计开发报告.md)** · [PDF（56 页）](proj63/KernAdapt-PI-设计开发文档.pdf) | 赛题目标、实现原理与实验结论。网页版按 14 章组织，配有七段事件回放。原版 PDF 保留原有编排。 |
| 核对结果 | [评审速查](proj63/JUDGE_QUICKSTART.zh.md) · [Windows 与 WSL](精简版复核.md#windows-与-wsl) | 在参赛版执行 `make review`，按实验查命令、预期结果与证据范围。 |
| 追踪实现 | [技术参考](KernAdapt-PI-技术报告.md) · [源码索引](源码与文档对应关系.md) | 定位三类锁、调度模块、构建配置与各项复算步骤。 |
| 查阅旧版 | [历史实验归档](archive/proj63-Linux锁优先级传递.md) · [工程恢复](精简版复核.md#恢复完整工程) | 追溯各批次的原始构建、测量和历史命令。 |

## 从结论查到实验

三类锁在 x86-64 和 ARM64 Linux 6.18 客体中做功能验证。下表的时延和调度实验使用 x86-64 客体。显式线程态 rwlock 仅用于允许睡眠的调用点。

| 核对问题 | 看哪组记录 | 核对依据 |
| --- | --- | --- |
| 取消后保留谁的优先级 | 早期 Mixed 11 正向取消后，L2 先保留 59，交接后回到 89。Q 联合调试核的两条取消链均为 19→59→89 | [Mixed 11 快照](../evidence/log/mixed/docker-11/container-boot/snapshots.csv) · [Q 夹具](../tests/proj63/stage3/joint.c) · [联合验收](proj63/stage3/final.md#功能与工程复核) |
| UDF 如何接入线程态接口 | 只迁移每个超级块的凭据锁。Q 专项的自旋与双槽后端各 20 次冷启动，去掉诊断探针后另做文件系统检查 | [接入补丁](../tests/proj63/stage3/udf.patch) · [逐次摘要](../evidence/proj63/2026-12-20-final/udf.json) · [判据](proj63/stage3/udf.md#竞争判据) |
| 鲲鹏上两种撤销如何区分 | X 释放 A，仍有等待者时保留 44，两人都退出时恢复至 79。正式、复跑和视频现场三批各 6/6 通过 | [三批证据](../evidence/proj63/arm64-kunpeng/README.md) · [补充片](演示/README.md#鲲鹏-arm64-补充片) |
| 能否提前写入 | 两个登记槽逐个传递优先级，匿名读者仍计数。Q 覆盖 12 种可达配置和 4 种调试状态 | [读者与写排他](proj63/stage3/validation.md) · [配置矩阵](../evidence/proj63/2026-12-20-final/matrix.json) |
| 低优写者是否获服务 | 同期 128 个压力窗口中，R 有 39 个窗口零服务，Q 为 0 个。4 ms 是预约触发期限 | [Q 设计与边界](proj63/stage3/final.md) · [压力原表](../evidence/proj63/2026-12-20-final/Q.md) |
| 锁层等待变化 | 关闭 sched_ext，六项各取 12 对冷启动，与 Linux 6.18 原生锁比较 | [逐项原表](原生锁时延原表.md) · [计时资格](../evidence/proj63/2026-12-16-latency/acceptance/qualified.md) · [请求复算](../tests/proj63/latency16/review/from_git.py) |
| 调度动作何时生效 | 同锁核验后分别记录加片、选核、首跑和获锁 | [事件顺序](proj63/kernadapt-cooperation/qualification.md) · [八组消融](proj63/kernadapt-cooperation/tables/README.md) |
| 自适应策略何时回退 | 独立连续批中，FIFO 干扰下写者等待 P99 相对默认 PI 下降 44.35%。长读段因后台成本回退 | [三臂对照与代价](proj63/kernadapt-cooperation/continuous-tables.md) · [逐组记录](../evidence/proj63/2026-12-20-control/results/tables/) |

## 复现与限制

[代码与脚本](代码与脚本索引.md) · [构建环境](环境配置与复现.md) · [测试判据](测试与验收说明.md) · [性能代价与适用范围](已知问题与适用范围.md) · [英文索引](README.en.md)

Q 的[构建与回退](../kernel/patches/stage3/Q.md)使用独立补丁顺序。原生锁、协同消融、[分段记录](proj63/kernadapt-cooperation/holdout.md)和[连续控制](proj63/kernadapt-cooperation/continuous-replay.md)均使用各批的输入，不作为 Q 复测。

## 发布版本与实验材料

发布附件　[x86-64 正式版 v1.0.0](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-v1.0.0) · [鲲鹏 ARM64 专项](https://github.com/zjy-0828/proj63-KernAdapt-PI/releases/tag/proj63-arm64-20261223)

第四阶段候选（HOLD，默认关闭）　[proj63-v1.1.0-rc1 标签](https://gitlab.eduxiji.net/T2026107559913807/project3328627-428799/-/tags/proj63-v1.1.0-rc1) · [验收记录与限制](proj63/stage4-hold.md)

第四阶段公平性增强（独立选用）　[专项报告](proj63/第四阶段专项研发报告.md) · [PDF](proj63/KernAdapt-PI-第四阶段专项研发报告.pdf) · [增强补丁](../kernel/patches/stage4-enhanced/README.md) · [测试](../tests/proj63/stage4-enhanced/README.md) · [逐项复核](../evidence/proj63/2026-12-26-stage4/README.md) · [关闭验证与补测](../evidence/proj63/2026-12-26-stage4/supplement/README.md)

[按材料选择复核命令](复核入口与证据范围.md) · [已测平台与性能代价](复核入口与证据范围.md#性能代价与使用范围) · [二进制与来源清单](第三方来源与许可证.md#随包二进制与来源核对)

## 按需获取实验材料

以下完整检出和按需检出适用于 GitHub 研究工程。只复核当前 GitLab 参赛版，按[离线复核指南](精简版复核.md)操作即可。

完整检出保留正式版的 111 个证据目录，并新增鲲鹏 ARM64 专项目录，单独存放三批功能记录。从参赛仓库取得源码包后可按[离线说明](复核入口与证据范围.md)复核表格和六项时延。需要 Git 历史的验收请按[恢复指南](精简版复核.md)操作。在 Linux 或 WSL 中运行下列命令可创建轻量工作区。Git 按需下载文件，源码、测试、文档、六项时延原始记录、八组协同实验、连续控制、Q 的验收数据和 ARM64 功能记录均在其中。

```bash
git clone --filter=blob:none --single-branch --no-checkout https://github.com/zjy-0828/proj63-KernAdapt-PI.git KernAdapt-PI
cd KernAdapt-PI
git show HEAD:envr/review.sparse | git sparse-checkout set --no-cone --stdin
git checkout
```

[检出规则](../envr/review.sparse)只跳过部分历史归档。完整检出可重放早期实验、检查全量清单或执行完整导出。轻量 Git 工作区可联网运行 `git sparse-checkout disable` 补齐。ZIP 不带 Git 历史，补档时直接获取完整源码包。

| 材料 | 复核范围 |
| --- | --- |
| [早期 103 批目录账](../evidence/proj63/2026-12-15-p0/facts/archive-103.md) | 按历史提交 `2b35893` 登记，包含 12 月 6 日至 10 日的 102 批记录及 12 月 12 日的 [Mixed 11](proj63/MIXED11_REPRODUCE.md)。各批沿用当时的输入和判据。 |
| [写者进展调试摘要](../evidence/proj63/2026-12-06-rwsem-writer-progress/debug-replay.txt) · [历史复核](../evidence/proj63/2026-12-15-p0/facts/history/README.md) · [KVM 启动索引](../evidence/proj63/2026-12-16-kvm/index.json) | 调试摘要为后续补录。历史复核与启动索引分别记录早期测量及运行环境。 |
| [原生锁对照](../evidence/proj63/2026-12-16-latency/README.md) · [LockCoop](../evidence/proj63/2026-12-18-kernadapt-cooperation/README.md) | 核对锁层时延及八组协同实验。完整检出另含[中止批次](../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md)、[中断现场](../evidence/proj63/2026-12-18-kernadapt-cooperation/wip/README.md)和[分段控制](proj63/kernadapt-cooperation/holdout.md)的原始包。 |
| [连续控制](proj63/kernadapt-cooperation/continuous-replay.md) · [双槽对照 R](../evidence/proj63/2026-12-20-stage3/README.md) · [写者预约 Q](../evidence/proj63/2026-12-20-final/Q.md) | 分别核对策略回退、低优先级写者服务与性能代价。 |

## 成员、工具与来源

[署名与许可](NOTICE.md) · [版本沿革](ATTRIBUTION-PROJ63.md) · [本届软件引用](CITATION.cff) · [原作论文](papers/README.md) · [更新日志](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md)

[内核头文件说明](include/linux/README.md) · [调度模块](scheduler/README.md) · [演示脚本](../scripts/demo/README.md) · [历史日志](../evidence/log/README.md)

LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。

- [团队分工与 AI 使用说明](AI辅助开发说明.md) · [模块核签表](AI辅助开发说明.md#模块核签表) · [职责与对应成果](KernAdapt-PI-技术报告.md#15-分工与协作)
- 三名队员的 24 项职责与成果归属已确认。代码生成、实验执行和文稿编写等环节见[AI 使用声明](AI辅助开发说明.md#ai-辅助开发)。
- [既有工作与本届增量](原作与本届增量说明.md) · [组件来源](ATTRIBUTION-PROJ63.md) · [署名](NOTICE.md) · [软件引用](CITATION.cff) · [适用许可](第三方来源与许可证.md) · [独立 futex 投稿](社区投稿.md)
