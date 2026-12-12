# KernAdapt-proj63 · Linux 锁优先级传递

**版本状态：私有候选版。本地构建、功能回归与离线复验已通过；Docker 重建尚未实测。不是正式参赛提交。**

本项目在 KernAdapt 上增量实现并验证 Linux 锁的优先级继承（PI）：高优先级线程被锁阻塞时，让持锁者临时继承其优先级；交锁或取消等待后，再逐级恢复。参赛增量、原作模块与各自的证据分开列示。

**本轮结果（2026-12-12）**：在 x86-64 Linux 6.18 上从独立源码副本生成新配置、内核和 initramfs，以 QEMU TCG 冷启动一次。普通 mutex 与 rwsem 的两个传递方向，以及高优先级等待者取消后的恢复，**3/3 通过**。这次运行不测性能，也不是新的开关四组矩阵。

| 证据 | 实际观测 | 不能外推到 |
|---|---|---|
| Mixed 11 联合功能 | `mutex_rwsem`、`rwsem_mutex`、`cancel` 逐项通过；联合配置开两种 PI；串口保存了动作、快照和关机记录。 | 同轮宏关闭、正式评测架构或 LockCoop 在线验证 |
| 显式线程态读写锁 | 独立的同源 B/C 开关对照各过 2/2；C 两个已登记读者按序获捐并恢复（120→19→120），第三名未获捐，写者仍须等它退出。 | 原生非 RT `rwlock_t` 的透明读者 PI、硬中断/BH 的任务级捐赠 |
| 256 KiB 暖文件读取（历史性能对照） | 固定拓扑，原生 PI 与 V4-U 配对六组。正例高优先级线程等锁 P99 六组均下降，配对比值的中位数 **0.169203×（下降 83.08%）**；每组先各取 P99，不跨启动合并。 | 本次 Mixed 11 的性能、SQLite、16 KiB 或全局优于原生 PI。负例中较慢后台角色工作率为原生的 0.7554×，BG1 最大进展间隔从约 2.4–3.4 ms 延长至约 21.1 ms。 |

**16 KiB 补测：** 已试跑，但候选组中途切换计时源，未形成有效配对；不报告当前对照的 P99 或 CPU 增益。

**评审入口：** [中文评审速查与证据索引](docs/proj63/JUDGE_QUICKSTART.zh.md) · [Mixed 11 复核与复建](docs/proj63/MIXED11_REPRODUCE.md) · [本轮七份原始记录](evidence/proj63/2026-12-12-mixed11/) · [历史阶段验收](docs/proj63/路线C第二至四阶段验收与演示.md) · [本届增量与原作归属](ATTRIBUTION-PROJ63.md)。以下回放无需 QEMU 或 Docker，不会重新启动或计时：

```bash
make replay-proj63-mixed11
```

参赛视频（百度网盘）：待上传。下文所列原作视频不是本届参赛视频。

[续接入口](NEXT_SESSION.md) · [研发进度](PROJECT_PROGRESS.md) · [优化待办](OPTIMIZATION_BACKLOG.md) · [长期路线](PROJECT_ROADMAP.md)

<p align="center">
  <img src="docs/images/kernadapt-overview.svg" alt="KernAdapt：连接应用依赖、资源决策与 Linux 调度" width="100%">
</p>

<p align="center">
  <strong>中文</strong> · <a href="README.en.md">English</a><br>
  <a href="docs/README.md">文档</a> · <a href="docs/构建与运行.md">开始使用</a> · <a href="docs/benchmarks.md">实验数据</a> · <a href="presentation/">技术演示</a> · <a href="CONTRIBUTING.md">参与贡献</a>
</p>

# KernAdapt

**面向混合负载的自适应 Linux 内核资源管控。**

共享一台机器时，应用获得更多 CPU 时间，并不一定更快完成工作。数据库可能在等待持锁线程释放锁，代码工具可能在等待某个子进程返回；这些依赖决定了此刻让谁运行更有价值。

KernAdapt 将应用依赖、服务目标和资源配置联系起来：控制面比较配置、管理执行与恢复；基于 `sched_ext` 的调度机制在内核中处理逐任务调度。可以从离线控制流程入手，也可以单独研究和使用 LockCoop、FlowCausal。

## 2026 西北赛区 proj63 开发副本

本地实验分支在 WSL 的 x86_64 Linux 6.18 客体内复验了普通 mutex 单锁与双锁多跳 PI、普通 rwsem 写持有者 PI，以及显式迁移的线程态读写锁 PI。已实测普通 mutex 与 rwsem 两个方向的跨锁传递和逐级恢复，以及有界读者组中向两名活跃读者逐个传递和取消后的恢复。推进清单提供各轮实测、代码入口、复跑命令、原始证据和适用范围。 [推进清单](docs/proj63/后续任务与项目推进清单.md) · [第一阶段基线](docs/proj63/普通mutex第一阶段复验.md) · [赛题初始对照](docs/proj63/赛题对照与评估.md)

线程态读写锁的 PI 写路径已有优化补丁。现有 WSL 镜像可重跑同一负载下的旧版和新版，并从原始串口核对吞吐、p99 与优先级恢复。[优化结果与本地复现](docs/proj63/线程态rwlock写路径优化与复验.md)

### 原有系统与本次新增

本分支基于学长的 KernAdapt 提交 `c69ae749`。原作提供 LockCoop 的锁依赖观测、LockBoost 时间片策略、LockNest CPU 放置、FlowCausal 工作流调度、资源控制面及多平台数据库实验。本文下方原有论文、演示与跨架构成绩属于原作；本次新增结果来自 WSL 2 上的 x86_64 Linux 6.18 QEMU 客体。[原项目](https://gitcode.com/qq_51183872/KernAdapt) · [原作与开发版技术复审](docs/proj63/技术路线复审与建议.md)

部分历史联调配置把真实的内核锁等待接入 LockCoop；本轮 Mixed 11 不据此认定 LockCoop 在线。Linux 根据实际等待链提升持有者的有效优先级，在交锁或取消时重新计算并恢复。LockCoop 的加载器和调度程序增加了可选适配器，核对锁、等待者和当前持有者，再决定是否给普通 EXT 任务加片。FlowCausal 仅有一处 Python 实验报告兼容性修正。KernAdapt 现通过仓库统一入口运行这些场景，原控制面自动识别负载并选择 PI 策略仍待实现。

### 赛题完成度与性能瓶颈

proj63 的项目目标包括 mutex、rwsem、rwlock 的优先级继承和内核宏控制，功能说明强调传递与实时性。已完成宏关／开、原生锁路径和调度动作的本地对照。[官方题面留档](evidence/proj63/2026-12-06-route-review/official/live-topic.json)

| 路径 | 已验证 | 当前缺口或代价 |
|---|---|---|
| 普通 mutex | 普通接口下真实捐赠、恢复；内核双锁和跨锁传递。LockCoop 在线时可核对同锁加片，以及持有者改变后放弃旧候选。 | 已补齐 LockCoop 在线的双锁链、取消、同线程重试与剩余捐赠恢复。候选把普通加锁观测移至失败的快获取之后；解锁和可中断调用仍有成本。[冻结验收](evidence/proj63/2026-12-07-phase1-final/README.md) · [候选实测](evidence/proj63/2026-12-08-mutex-fastpath/README.md) |
| 普通 rwsem | 写持有者可继承；选定实例的两个读槽可依次受捐，并在退出或取消后恢复。最终 9 次功能和 18 次计时均全程在线。 | 相对仅开写者 PI，加开读者 PI 后写者 p99 降低 2.62%，无争用读吞吐下降 21.86%。两种 PI 配置的低优先级写者均有 4/6 个饱和混优窗口整窗未获锁。匿名、溢出和同时向全部读者捐赠仍有边界。[rwsem 独立审查](docs/proj63/路线C阶段三-普通rwsem独立审查.md) |
| 线程态读写锁 | 显式接口的写持有者实测有效优先级 120→19→120。历史 IRQ/BH 用例只说明相应上下文下的兼容性，不证明原生 rwlock_t 具有任务级 PI。 | 非 RT 原生自旋接口的透明 PI、匿名读者个体捐赠尚未覆盖。详细观测开启时，双读者下写者 p99 比直接原生高 35.33%。两组同镜像消融显示，开启探针的无争用读写吞吐下降约 96%–99%，故默认按需观测。18 次计时中有一次观测状态更新失败，尚未定位到具体站点。[读写锁性能与消融](evidence/proj63/2026-12-07-route-rwlock/REPORT.md) |
| MariaDB/sysbench | 36 次冷启动、54,098 笔成功事务，完成原生、单开、双开及动作消融。 | 双开对原生吞吐下降 14.06%，事务 p99 上升 16.66%。单独诊断的两秒窗口内未观测到可归于数据库线程的普通 mutex 捐赠。此结果适用于四核 TCG、内存文件系统、八客户端配置。[数据库报告](evidence/proj63/2026-12-07-route-db/REPORT.md) |

### 12 月 8 日协同优化候选

正式五组对照的优化组合只启用普通 mutex 慢路径观测。用 `make replay-proj63-candidate-sql` 可重算[五组应用结果](evidence/proj63/2026-12-08-candidate-sql/README.md)。PI-aware 紧急入队尚无可归因的实际收益，优先保留上次空闲 CPU 的 LockNest 策略在短临界区退化，两者仅保留在实验分支。默认配置保留此前行为。锁竞争微基准、数据库和定向 CPU 放置分别验收；在一类工作量上的收益不自动外推至其他应用。[支持范围与技术依据](docs/proj63/候选协同机制与支持边界.md) · [迁移、吞吐与多锁回归](evidence/proj63/2026-12-08-nest-idle-prev/README.md) · [进度看板](PROJECT_PROGRESS.md)

### 后续开发与复现

1. 在目标机复测普通 mutex 宏关／开、双锁传递、取消和逐级恢复。保留同一锁、实际持有者、有效优先级与每次调度动作的联合判据。
2. 选择确实触发捐赠的应用混合负载，比较原生、仅 PI、仅 LockCoop、双开，记录高优请求 p99、后台吞吐和最低线程进展。以此确定控制面策略选择条件。
3. 优先减少无争用路径上的探针开销，补测 rwsem 多读者和低优先级等待者进展，并把观测器更新失败细分到具体位置。明确线程态与 IRQ/BH 的契约后再扩大 rwlock 覆盖范围。目标硬件及第二架构的新版结果待复测。

从仓库根目录运行以下命令可展示已归档结果。将 `show` 换成 `replay` 可离线核验，换成 `demo` 可在已配置的本地实验环境中运行现场演示。[复现条件与阶段验收](docs/proj63/路线C第二至四阶段验收与演示.md)

```bash
make show-proj63-db
make show-proj63-rwsem
make show-proj63-thread-rwlock
```

最终赛题视频的百度网盘链接待队伍正式上传后登记。仓库保留[原作演示 MP4](videos/KernAdapt-演示视频.mp4)及其讲稿。

## 原 KernAdapt 项目材料（非本届新增）

| 材料 | 内容 | 阅读与下载 |
| --- | --- | --- |
| 项目演示 | 57 页 PPT，含逐页讲稿与项目演示视频 | [PPTX](presentation/答辩演示.pptx) · [PDF](presentation/答辩演示.pdf) · [视频](https://github.com/Lss-lmj/kernadapt-industry-2026/releases/download/oa2026-submission/KernAdapt-industry-demo.mp4) |
| 作品说明书 | 90 页，应用场景、八章技术内容和实验分析 | [PDF](docs/作品说明书.pdf) |
| 开发设计文档 | 14 页，总体设计、模块、流程、接口和系统接入 | [PDF](docs/开发设计文档.pdf) |


## 能解决什么问题

| 你的场景 | 项目提供的机制 | 阅读入口 |
| --- | --- | --- |
| 数据库高并发下，锁等待、线程迁移和尾延迟增加 | **LockCoop**：解锁前有限延长持锁者时间片，唤醒后利用同一把锁的执行历史选择 CPU | [机制与实现](src/lockcoop/) |
| 多个代码工具工作流共享 CPU，关键子进程影响返回时间 | **FlowCausal**：确认实际阻塞依赖，在会话份额内安排短时间片提前运行 | [机制与实现](src/flowcausal/) |
| 混合负载需要按吞吐、延迟和共存任务约束调整配置 | **KernAdapt 控制面**：比较方案、检查作用范围、记录执行效果并恢复配置 | [控制面与接口](src/agent/) |

## 原作控制流程演示（非 Mixed 11 复建）

离线演示只需要 **Python 3.10+**，使用合成输入运行项目中的策略检查和状态记录代码，无需 root、模型 API 或支持 `sched_ext` 的内核。

```bash
git clone https://github.com/zjy-0828/KernAdapt-proj63.git
cd KernAdapt-proj63
python3 demo/run_demo.py --out results/demo
```

完成后终端输出 `DEMO PASS`。打开以下文件查看过程：

| 输出 | 内容 |
| --- | --- |
| `results/demo/summary.json` | 策略决定、权限检查与运行步骤 |
| `results/demo/guard_*.json` | 有效配置、未知调度器等输入的处理结果 |
| `results/demo/runtime/` | SQLite 状态、事件记录和文件索引 |

演示末尾还会汇总仓库中的历史实验数据。**这里展示的是控制流程；性能数字来自归档实验。** [演示说明与输出示例](demo/README.md)

下一步：[构建与运行](docs/构建与运行.md) · [环境与兼容性](docs/compatibility.md) · [常见问题](docs/faq.md)

## 系统如何工作

```mermaid
flowchart LR
    A["应用目标与运行状态"] --> B["比较资源配置"]
    B --> C["检查权限、范围和恢复条件"]
    C --> D["执行配置并记录效果"]
    D --> E["LockCoop · FlowCausal<br/>sched_ext / cgroup"]
    E --> F["吞吐、延迟与共存任务影响"]
    F --> B
```

控制面按配置调整的节奏运行；内核中的 BPF 调度器处理任务唤醒、运行和停止等事件。模型策略通过结构化配置参与决策，逐任务调度不等待模型响应。运行记录保留选择依据、动作和效果，便于分析一次调整为何有效或失效。

[系统架构与代码入口](docs/architecture.md) · [控制面架构图](docs/images/control.png) · [代码与脚本索引](docs/代码与脚本索引.md)

## 原作历史实验结果（非本届 Mixed 11 数据）

以下为技术报告和平台记录中的结果，每项都保留对应平台、基线和数据来源。

| 机制与场景 | 比较对象 | 结果 | 数据 |
| --- | --- | --- | --- |
| LockCoop，ARM64 节点 0，MariaDB 256 线程 | `scx_simple` | 吞吐 **5.30×**，p95 延迟降低 **84.8%** | [平台与批次](docs/benchmarks.md#lockcoop) |
| LockCoop，x86 全机，MariaDB 256 线程 | `scx_simple` | 吞吐 **4.14×**，p95 延迟降低 **82.2%** | [平台与批次](docs/benchmarks.md#lockcoop) |
| LockCoop，RISC-V 全机，MariaDB 256 线程 | `scx_simple` | 吞吐 **2.15×**，p95 延迟降低 **56.6%** | [平台与批次](docs/benchmarks.md#lockcoop) |
| LockCoop，OpenHarmony / RK3568，MariaDB 4–16 客户端 | `scx_simple` | 吞吐 **1.59–2.43×**，平均逐轮 P95 降低 **45.1%–64.0%** | [240 条记录、环境与统计](tests/lockcoop/openharmony-rk3568/) |
| KernAdapt，560 组组合配置预测 | 因子化 GBDT | 平均 regret **0.04357**，降低 **30.95%** | [配置选择](docs/benchmarks.md#kernadapt) |
| KernAdapt，600 次独立决策 | 保持 Linux 原配置 | 执行 **147** 次调整，**114** 次正收益 | [决策与执行](docs/benchmarks.md#kernadapt) |
| FlowCausal，4 CPU、8 个工作流、3 轮 | 原生 Linux | 平均完成时间降低 **7.32%**，全部完成时间增加 **2.65%** | [工作流结果](docs/benchmarks.md#flowcausal) |

吞吐倍数、配置选择的 regret 和工作流完成时间衡量不同问题。论文汇总中的 ARM64、x86 数字含后续机制复测；[结果说明](docs/benchmarks.md)列出具体文件和批次，便于复算和选择对照。

OpenHarmony / DAYU200 使用适配的 **Linux 6.17** 内核，通过内置 **sched_ext** 接入 LockCoop；构建、同步事件采集和运行流程见[DAYU200 适配手册](docs/openharmony-dayu200.md)。性能来自独立工作簿，每点 10 轮；逐轮错误计数和统计方法见[数据说明](tests/lockcoop/openharmony-rk3568/README.md)。

## 按目标阅读

| 目标 | 建议路线 |
| --- | --- |
| 评估能否用于自己的系统 | [场景与环境](docs/compatibility.md) → [构建运行](docs/构建与运行.md) → [集成与测量](docs/integration.md) |
| 理解实现或扩展调度机制 | [架构](docs/architecture.md) → [代码索引](docs/代码与脚本索引.md) → [贡献指南](CONTRIBUTING.md) |
| 研究算法与复现实验 | [技术报告](papers/README.md) → [数据与统计方法](docs/benchmarks.md) → [实验入口](tests/README.md) |
| 做技术交流或演示 | [57 页演示文稿与讲稿](presentation/) · [配音演示视频](videos/) |

## 仓库结构

```text
src/agent/        配置选择、执行管理与持久化运行时
src/lockcoop/     锁观测、BPF 调度器、用户态加载器和微基准
src/flowcausal/   会话登记、BPF 调度器与工具工作流回放
src/analysis/    实验分析脚本
src/skills/      调度策略的适用条件与参数约束
demo/            离线控制流程演示
scripts/         构建与工程检查入口
tests/           逻辑测试、实验配置、逐轮数据和归档记录
docs/            使用说明、架构、作品说明书和开发设计文档
papers/          专题技术报告与补充材料
presentation/    演示文稿、PDF 与讲稿
videos/          配音演示视频
```

## 参与项目

欢迎提交平台运行记录、复现实验、接口改进和文档修订。初次贡献可以从[具体任务与维护方向](ROADMAP.md)开始；性能问题请附基线、配置和逐轮结果，方便其他人复现。

[报告问题](https://github.com/Lss-lmj/kernadapt-industry-2026/issues/new/choose) · [贡献指南](CONTRIBUTING.md) · [维护方式](GOVERNANCE.md) · [版本记录](CHANGELOG.md)

研究中使用本项目时，可使用 [CITATION.cff](CITATION.cff) 引用软件，并记录实际使用的提交版本。技术报告、数据和代码之间的对应关系见[研究资料](papers/README.md)。

## 团队与许可

原 KernAdapt 由 **OSKernel** 团队维护；本仓库是基于原作的 proj63 增量版本。

原创控制面及相应文档使用 [MIT](LICENSE)；内核调度器和同步观测库按各文件的 SPDX 标识保留 GPL、LGPL 等许可。具体范围见[依赖与许可](docs/第三方依赖与工具说明.md)。

[技术文档与演示材料](docs/README.md)
