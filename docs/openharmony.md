> 本页记录原作的 OpenHarmony 设计，历史资料署名 OSKernel。参赛实现见 [KernAdapt-PI](../KernAdapt-PI-技术报告.md)。

# OpenHarmony 系统接入设计

[项目首页](../README.md) · [开发设计文档](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/docs/upstream/%E5%BC%80%E5%8F%91%E8%AE%BE%E8%AE%A1%E6%96%87%E6%A1%A3.pdf) · [环境与兼容性](compatibility.md)

KernAdapt 面向混合负载下的系统资源管理：数据库事务需要及时释放锁，工具工作流需要关键子进程完成，后台任务需要持续获得服务。接入设计以采用 Linux 内核的 OpenHarmony 系统为对象，把应用目标、用户态资源决策与内核调度分开组织。

[DAYU200 适配与运行手册](openharmony-dayu200.md)说明 OpenHarmony 6.0.0.1 与 Linux 6.17 的接入，使用内核内置 sched_ext 加载调度器。[RK3568 数据库性能记录](../tests/lockcoop/openharmony-rk3568/)提供 4、8、16 客户端、8 种调度器、每点 10 轮的 240 条记录，以及工作簿、CSV 和统计图。

## 1. 系统位置与职责

| 层次 | 输入和输出 | 对应模块 |
| --- | --- | --- |
| 应用与工具运行器 | 业务目标、会话身份、工具调用边界、吞吐与响应时间 | 应用结果采集、会话登记 |
| 用户态资源管理 | 根据状态比较配置，限制执行范围，记录结果和恢复条件 | `src/agent/` |
| 同步与任务观测 | 锁身份、可信持锁者、实际阻塞、唤醒与退出 | LockCoop 观测库、FlowCausal 登记与事件处理 |
| Linux 调度后端 | 按预算推进持锁者，选择后继 CPU，核算会话服务 | `src/lockcoop/`、`src/flowcausal/` |
| 产品与板级环境 | CPU 拓扑、驱动、运行内核、工具链和访问权限 | 目标产品的构建与启动配置 |

这里的服务边界描述集成方式。仓库内的运行入口是 Python 控制面、HTTP 运行时、C 加载器与 BPF 程序；接口和源码位置见[系统架构](architecture.md)及[代码索引](代码与脚本索引.md)。模型只参与配置决策，单次调度事件不等待模型返回。

## 2. 内核版本与板级组件

DAYU200 方案以 Linux 6.17 为适配内核，迁移 RK3568 板级支持与 OpenHarmony 系统组件；构建入口、配置项、启动流程及 ABI 配合见[具体手册](openharmony-dayu200.md)。这个版本是项目采用的适配内核，不表示 OpenHarmony 官方产品镜像默认使用该版本。

内核选择同时取决于板卡驱动、OpenHarmony 内核组件和项目使用的 sched_ext/BPF 接口。OpenHarmony 的[Linux 内核移植说明](https://github.com/openharmony/docs/blob/master/zh-cn/device-dev/porting/porting-linux-kernel.md)将通用内核、芯片平台代码与系统内核组件分开说明；文中的历史示例用于解释移植关系，实际组件以产品分支为准。

[Linux 6.12 sched_ext 文档](https://docs.kernel.org/6.12/scheduler/sched-ext.html)包含调度类、BPF、BTF 及配置项说明。6.12 提供 sched_ext，并不意味着任意较新 sched_ext 程序可以直接用于该版本。仓库归档实验包含 Linux 6.17；函数、结构体、回调和生成头文件按所用内核源码匹配。

| 配置项 | 在接入中的作用 |
| --- | --- |
| 产品分支与板卡型号 | 决定设备树、驱动、启动方式及系统组件 |
| 运行内核与配置 | 决定 sched_ext、BPF、BTF 和观测事件是否可用 |
| 完整内核工具树 | 为加载器和 BPF 程序提供匹配的构建接口 |
| 编译目标与工具链 | 保持用户态程序、观测库和目标 ABI 一致 |
| CPU 与 cgroup 范围 | 确定允许改变的任务集合和可用处理器 |

构建脚本使用专用 Linux 工作树，不负责替换产品镜像或合并板卡驱动。使用入口和依赖见[构建与运行](构建与运行.md)。

## 3. 同步语义与持锁者确认

LockCoop 的锁身份需要区分地址空间、同步对象和生命周期。进程内相同虚拟地址与不同进程中的相同地址不能直接视为同一把锁；共享同步对象则需要按共享关系识别。

OpenHarmony musl 的[普通 mutex 快速路径](https://github.com/openharmony/third_party_musl/blob/master/src/thread/pthread_mutex_lock.c)使用锁状态值。不能把普通 mutex 的锁字解释为 glibc 特定路径中的持锁线程标识。futex 唤醒事件也只能提供唤醒关系，不能单独证明所有权。

设计上按信息条件选择动作：

- 有可信所有权、实际等待和剩余预算时，LockBoost 才能延长相应持锁者的执行时间片。
- 同锁执行历史和目标 CPU 条件满足时，LockNest 选择后继执行位置；该动作独立检查位置是否有效。
- 所有权不明、任务退出、记录过期或预算耗尽时，相应优化不生效，并回到普通调度路径。

[同步观测头文件](../src/lockcoop/src/sched_ext/include/scx/lockcoop_user_sync.h)与[共享 BPF 状态](../src/lockcoop/src/sched_ext/include/scx/lock_observe.bpf.h)给出代码层的事件和状态定义。

## 4. 工具工作流与会话

工具运行器登记会话、cgroup 和工具调用代际。FlowCausal 结合实际阻塞事件识别影响工具返回的进程，维护 fork、唤醒、退出及调用结束后的状态。进程亲缘关系用于恢复来源，实际阻塞用于确认返回依赖。

会话之间按服务约束组织调度，会话内部可以给有效等待对象有限的提前运行机会。实际 CPU 消耗继续计入所属会话；配额、并行宽度和提前运行预算分别限制资源使用。该设计适用于本地 CPU 可见的工具阶段，模型推理和远程服务等待需要单独计时。

[会话登记程序](../src/flowcausal/src/user/flowd_v2.c) · [工具事件入口](../src/flowcausal/src/user/flowevent_v2.c) · [共享状态](../src/flowcausal/src/include/flowcausal_v2.h)

## 5. 控制面、权限与恢复

控制面先形成状态摘要和目标，再比较结构化配置。执行前检查动作参数、角色能力、作用范围与恢复条件；执行记录连接输入、选择、实际动作和观测结果。

普通查询、策略选择与特权加载应具有明确职责。凭据不进入配置样例和仓库；运行时服务的访问范围由部署环境约束。若配置无法应用，或运行结果不符合约束，执行流程记录原因并按对应动作恢复。完整接口见[项目设计文档](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/docs/upstream/%E5%BC%80%E5%8F%91%E8%AE%BE%E8%AE%A1%E6%96%87%E6%A1%A3.pdf)。

sched_ext 自身的退出机制与控制面的恢复动作分开处理：加载器结束、调度器出错或任务长时间无法推进时，sched_ext 可恢复默认调度；控制面仍需恢复自身修改过的资源配置和运行记录。具体内核行为以相应版本的[官方说明](https://docs.kernel.org/6.12/scheduler/sched-ext.html)为准。

## 6. 应用场景与观察指标

| 场景 | 调度关注点 | 同时观察的指标 |
| --- | --- | --- |
| 数据库与后台计算共置 | 持锁者延迟、锁交接、CPU 放置 | 事务吞吐、p95 延迟、后台完成工作量 |
| 多工具工作流并发 | 实际返回依赖、会话 CPU 服务 | 平均完成时间、全部完成时间、会话 CPU 消耗 |
| 多类负载阶段切换 | 配置组合、约束、保持或恢复原配置 | 配置选择质量、效用、约束违反及恢复记录 |

ARM64、x86 和 RISC-V 数字按对应 Linux 实验环境报告。架构名称和目标系统名称分别记录，不能仅凭处理器架构推断 OpenHarmony 上的性能。各批次、基线与计算方式见[实验结果说明](实验结果说明.md)。

### RK3568 数据库性能记录

工作簿记录的环境为润和 HiHope HH-SCDAYU200（RK3568，4 核 Cortex-A55，2 GB 内存），OpenHarmony 6.0.0.1 Release 标准系统；适配说明补充内核为 Linux 6.17，通过内置 sched_ext 加载调度器。负载为 MariaDB / Sysbench `oltp_read_write`，每轮预热 10 s、测量 60 s。

![多平台数据库性能，浅黄色列为 OpenHarmony DAYU200](img/upstream/lockcoop-mariadb-platforms.png)

浅黄色列为 DAYU200 的 4、8、16 客户端结果；其余平台保留各自的 64–256 线程实验。鸿蒙误差线为 10 轮样本标准差，其他平台吞吐误差线为 95% 置信区间，各平台分别比较自己的调度基线。

| 客户端 | LockCoop 平均 TPS | 相对 scx_simple 吞吐倍数 | 平均逐轮 P95 降幅 |
| --- | ---: | ---: | ---: |
| 4 | 95.32 | 1.59 | 45.1% |
| 8 | 79.68 | 2.43 | 64.0% |
| 16 | 60.49 | 2.34 | 61.0% |

每项为 10 轮结果。P95 数值先逐轮取得，再取均值；误差线表示样本标准差。全部 8 种调度器、与原生调度的比较和两项机制的消融结果见[完整数据说明](../tests/lockcoop/openharmony-rk3568/README.md)。

性能工作簿与适配手册共同说明环境及实验流程；具体内核提交、构建标识与原始运行日志尚未随记录提供。每轮忽略错误计数保留在数据文件中。这组结果描述所列数据库负载，不能外推为完整 Agent 的端到端收益。

## 7. 材料对应

- [开发设计文档](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/docs/upstream/%E5%BC%80%E5%8F%91%E8%AE%BE%E8%AE%A1%E6%96%87%E6%A1%A3.pdf)：总体结构、模块、流程、接口、UI 与 OpenHarmony 接入。
- [作品说明书](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/docs/upstream/%E4%BD%9C%E5%93%81%E8%AF%B4%E6%98%8E%E4%B9%A6.pdf)：八章技术论证、机制、算法和实验。
- [原作材料位置](原作与本届增量说明.md)。原作演示第 13、14 页记录开发板和多平台实验，第 34 页介绍同步支持和跨平台适配。
- [部署信息记录表](部署信息记录表.md)：记录实际产品分支、板卡、内核与运行范围。
