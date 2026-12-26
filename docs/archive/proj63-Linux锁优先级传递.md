[![KernAdapt-PI · Linux 多类型锁优先级继承与自适应调度协同。2026 年全国大学生计算机系统能力大赛操作系统设计赛西北区域赛，Proj63。新疆大学 -xju- 队，周璟逸、李睿林、程杨旭辉。](../img/design/kernadapt-masthead.jpg)](../img/design/kernadapt-cover.jpg)

# KernAdapt-PI 历史实验归档

[项目首页](../../README.md)　·　[作品文档 · 设计开发报告](../proj63/设计开发报告.md)　·　[技术参考](../KernAdapt-PI-技术报告.md)　·　[评审速查](../proj63/JUDGE_QUICKSTART.zh.md)

本页保留各批次的锁实现、构建命令和测量记录。旧命令中的路径对应当时的工程，按[恢复指南](../精简版复核.md#恢复完整工程)准备原始目录。核对当前默认版本请看[写者预约 Q](../proj63/stage3/final.md)与[配置矩阵](../../evidence/proj63/2026-12-20-final/matrix.json)。

---

**实验范围**　[原生锁六项](../原生锁时延原表.md)衡量锁层等待。[连续控制](../proj63/kernadapt-cooperation/continuous-tables.md)比较三种调度策略。[Q 专项](../../evidence/proj63/2026-12-20-final/Q.md)检查写者进展。三批使用各自的镜像和对照。

在 x86-64 QEMU/KVM 上，指定实例最多登记两名读者，匿名读者仍计数并阻止提前写入。Q 将写者预约的老化期限设为 4 ms。同期 R 对照中，低优写者在 39/128 个压力窗口内未获服务，Q 为 0/128。Q 有 107 个窗口在截止时仍有未决请求，随后全部排空。最长完整等待为 7.524 ms，4 ms 只规定何时触发预约等待。

**跨架构功能验证**　在鲲鹏 ARM64 云服务器上原生编译 Linux 6.18，通过 QEMU TCG 验证三类锁和双 mutex 等待链。X 放开 A 后，仍有线程等 B 时保留 44，两名等待者都撤销后恢复为 79。[补充视频及章节](../演示/README.md#鲲鹏-arm64-补充片) · [三批记录与复核方法](../../evidence/proj63/arm64-kunpeng/README.md)

[资料索引](../README.md) · [评审速查](../proj63/JUDGE_QUICKSTART.zh.md) · [来源与贡献](../ATTRIBUTION-PROJ63.md)

## 1. 目录

| 主题 | 章节 |
| --- | --- |
| 方案 | [02 目标](#sec02) &ensp; [03 背景](#sec03) &ensp; [04 架构](#sec04) &ensp; [05 计划与进展](#sec05) |
| 实现 | [06 mutex](#sec06) &ensp; [07 rwlock](#sec07) &ensp; [08 rwsem](#sec08) |
| 实验 | [09 方法](#sec09) &ensp; [10 配置](#sec10) &ensp; [11 关键创新](#sec11) &ensp; [12 结果](#sec12) |
| 取证与协作 | [13 终端实测与复算](#sec13) &ensp; [14 问题](#sec14) &ensp; [15 分工](#sec15) &ensp; [16 来源](#sec16) |
| 复核 | [17 结论与收获](#sec17) &ensp; [18 文献](#sec18) &ensp; [19 目录与复验](#sec19) |

<a id="sec02"></a>

## 2. 目标描述与完成情况

在 Mixed 11 正向用例中，H 请求互斥锁 A。L1 持有 A，正在等 L2 释放读写信号量 B。H 取消请求后，L1 对 B 的等待仍然有效，L2 继续继承 L1 的优先级。

![H 取消后，L2 从 19 回到 59，交出 B 后恢复到 89](../img/design/fig-3-1.gif)

*图 3-1　[串口第 249–259 行](../../evidence/log/mixed/docker-11/container-boot/01-11.serial.txt#L249-259)记录了这两次恢复。图号与[设计开发报告](../proj63/设计开发报告.md)一致。*

[KernAdapt-PI](../../README.md) 通过内核锁的等待队列和持有关系实现优先级继承（PI）。等待关系跨越多把锁时，内核沿依赖链传递有效优先级。等待者退出或锁发生交接时，内核根据其余有效捐赠逐级恢复优先级。LockCoop 关联锁事件与调度事件，在调度权限和预算范围内执行协同策略。

下文的三锁时延实测使用非 PREEMPT_RT 的 Linux 6.18，客体架构为 x86-64。第 6–10 节保留早期实现与实验输入，第 11 节区分各批次的等待、交接和恢复。第 12–13 节保留原生锁对照和逐请求记录。[早期题面核对](../../evidence/proj63/2026-12-16-latency/acceptance/topic.md)对应当时的镜像。后续的配置覆盖与跨锁取消见 [Q 联合验收](../proj63/stage3/final.md#功能与工程复核)。

### 2.1 题面与验证范围

[西北赛区题目目录](https://os.xtnl.org.cn/#/sList?TYPE=26OS_XB)中，proj63《Linux 锁优先级传递》的记录编号为 `6ad97f754ef9b40dae12ba65`。根据[赛题原文](../../evidence/proj63/2026-12-06-route-review/official/live-topic.json)，项目围绕三类锁的优先级继承、内核宏控制、跨锁传递和实时性开展验证，并提供内核构建、运行及原生对照实验。向社区主线提交补丁为可选项。

| 验证目标 | 实现与实验记录 | 适用范围 |
|---|---|---|
| mutex | 普通互斥锁接入 PI 后端，验证双锁传递、多等待者、取消、重用及[剩余捐赠的保留](../../evidence/proj63/2026-12-16-latency/checks/selected-diag.txt) | 捐赠以实际入队为依据，实验未遍历所有内核调用点 |
| rwsem | 支持写者继承和选定实例的读者继承，验证写降读、读者退出以及[信号与唤醒交叉](../../evidence/proj63/2026-12-16-latency/checks/notify-cancel.txt) | 每个实例最多登记两名读者。其余读者仍计入实际读计数，不保证获得捐赠 |
| rwlock | 显式线程态接口支持写者和登记读者继承，另行验证[原生自旋锁语义](../../evidence/proj63/2026-12-16-latency/checks/README.md) | 仅允许可睡眠的任务显式迁移。该范围能否满足赛题要求由赛区认定 |
| 内核宏与跨锁传递 | 早期五项 PI 开关做全开和全关对照。Q 覆盖 12 种可达配置 × 4 种调试状态，[48/48](../../evidence/proj63/2026-12-20-final/matrix.json) | [联合调试核](../proj63/stage3/final.md#功能与工程复核)记录两条实测跨锁取消链，末端均为 19→59→89。结论限于这两条链 |
| 实时性与进展 | 原生锁对照批的默认配置 F 在 FAIR 6 项和 TIERS 4 项中均于两个观测窗内取得进展。第 12 节保留分布和代价 | 观测窗口有限，不给出硬实时上界或任意负载下的无饥饿保证 |
| 构建与运行 | Linux 6.18 锁层已编译、链接。诊断和计时镜像分别在本机客体启动 | 锁层改动尚未向 Linux 主线投递。团队另行提交的[独立 futex 自测试](../社区投稿.md)已有公开邮件归档 |

各项结论以对应的源码、配置和客体记录为依据。赛区正式验收以当届规定的运行环境和判定条件为准。

### 2.2 关键实验观察

1. **早期 Mixed 11 的正向取消。** [跨锁取消记录](../../evidence/log/mixed/docker-11/container-boot/01-11.serial.txt)显示，H 取消后，L2 的有效优先级由 19 调整为 59。内锁交接后，L2 才恢复到基础值 89。
2. **登记读者与读计数。** [V5 读者实验 C 组](../../evidence/log/rwlock/round-1-C/guest.serial)中，写者先后向两名登记读者捐赠。在三读者用例中，两名登记读者退出后，第三名读者仍持有读权，写者继续等待。
3. **调度动作的时序。** [早期 LockCoop 协同实验 C 组](../../evidence/log/cooperation/current-c-workload.json)中，首次增加的 500,000 ns 运行时间片发生在 PI 生效前。四个有效捐赠窗口内均未观测到重复增加时间片。
4. **捐赠撤销后的交接。** 在[双锁链 K4 第 0 轮](../proj63/kernadapt-cooperation/qualification.md)中，H 取消对 B 的等待后，X 和 L 的有效优先级从 19 恢复到 120。X 仍在等待 A。L 获得 1.8 ms 可用片额。X 被放到 vCPU 1，等后台任务 M 结束才首次运行。

<details>
<summary>查看各项测试的验证范围与限制</summary>

### 2.3 验证索引

T1–T10 为项目自定义索引，便于按技术问题查找证据。赛方未对这些编号赋分。各阶段实验只说明相应构建的行为。

| 项目 | 验证内容与章节 | 结论边界 |
|---|---|---|
| T1 普通 mutex | 第 6 节记录早期双锁传递和取消。Q 另核对 [8 组 ww_mutex 与配套模块](../proj63/stage3/final.md#功能与工程复核) | 仅覆盖所列配置、模块与隔离负例 |
| T2 rwsem | 第 8 节保留取消原型的六项定向试验。Q 另检查预约、取消与清理 | 共享读者受登记槽限制，写者进展按压力窗口报告 |
| T3 rwlock | 第 7 节区分显式线程态接口和原生自旋接口 | 未将原生 `rwlock_t` 透明替换为可睡眠锁，显式迁移的适用范围需由赛区确认 |
| T4 内核配置 | 第 10 节的早期对照为全开与全关。Q 的 [12 × 4 配置矩阵](../../evidence/proj63/2026-12-20-final/matrix.json)通过 48/48 | 只统计可达 PI 组合及所列调试状态 |
| T5 算法 | 第 6 至 8 节和第 11 节说明等待、捐赠、撤销与交接的条件 | 实验覆盖指定并发时序，未穷举内核锁的所有执行路径 |
| T6 重建 | 第 19 节区分回放、同机重建与异机复验步骤 | x86-64 和 ARM64 客体使用不同实验条件，未做两台独立主机的同条件对照 |
| T7 时延对照 | 第 12 节的六项以 Linux 6.18 原生锁为基准。[连续控制](../proj63/kernadapt-cooperation/continuous-tables.md)另以默认 PI 和固定增强为基准 | 两批均未复测 Q。未通过计时检验的结果只作描述 |
| T8 社区投稿 | Jingyi Zhou 署名的[独立 futex 自测试](../社区投稿.md)已公开归档。Patchwork 15111998，系列 1249088 | 投稿对象为自测试。锁层实现尚未向主线投递，未取得合并证明 |
| T9 多跳传递 | 早期 Mixed 11 验证两个正常方向，信号取消限于 mutex → rwsem。Q 的[两条取消链](../../tests/proj63/stage3/joint.c)均记录 19→59→89 | 分别核对各自的夹具、镜像与任务次序，不外推到任意锁组合或链长 |
| T10 实时性 | 第 12 节与[适用范围](../已知问题与适用范围.md)分别列出尾时延、后台完成时间与进展 | 结果按负载解释，Q 的压力时延只用于本机工程筛选 |

</details>

<a id="sec03"></a>

## 3. 背景调研

### 3.1 优先级反转与继承

低优先级任务 L 持有互斥锁。高优先级任务 H 请求该锁后阻塞。中优先级任务 M 与 L 竞争同一 CPU，即使 M 从不访问这把锁，也能通过抢占 L 延长 H 的等待时间。优先级继承使 L 在持锁期间获得 H 的有效优先级。L 解锁后，内核根据仍在等待的任务重新计算其优先级。

实验分别记录任务的基础优先级 `normal_prio` 与有效优先级 `prio`。Linux 内核中，较小的 `prio` 表示较高的调度优先级。例如，实验中 H 的 FIFO 优先级为 80，对应内核值 19。对这些固定优先级任务，持有者的有效值可表示为基础值与各把锁的有效捐赠值中的最小值。不同调度类、截止期和复杂继承链的处理仍遵循 Linux 的调度规则。

### 3.2 Linux rtmutex 的等待与传递机制

每把 rtmutex 按优先级组织等待者。持有任务的 PI 等待树汇集其所持各锁的最高优先级等待者。若该任务也阻塞于另一把锁，内核通过 `pi_blocked_on` 继续查找下一级持有者。等待者退出、优先级变化或所有权交接时，内核更新相关队列和有效捐赠。具体结构见 [Linux rtmutex 设计文档](https://docs.kernel.org/locking/rt-mutex-design.html)。

[往届 PriChain 作品](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)将锁类型、编译配置、测试程序与原始输出逐项对应。KernAdapt 借鉴这种实验组织方式，锁实现复用 Linux 自身的等待排序、优先级调整与链遍历机制，并在普通锁接入、共享读者登记及调度观测方面扩展。项目未引入 PriChain 的锁实现或性能数据。

Linux 6.18 的 `init/Kconfig` 定义了 `RT_MUTEXES`，未定义 `RT_MUTEX_FULL`。`kernel/locking/rtmutex_common.h` 中的 `RT_MUTEX_FULL_CHAINWALK` 是链遍历枚举。代理执行允许持锁者借用等待者的调度上下文，但该版本的 `SCHED_PROXY_EXEC` 依赖 `!PREEMPT_RT`、`!SCHED_CLASS_EXT` 和 `EXPERT`，不能与所用 sched_ext 配置同时启用。

用户态 `FUTEX_PI` 通过 `kernel/futex/pi.c` 中的 `futex_lock_pi` 处理用户地址。应用时延不足以单独证明内核 mutex 的传递行为。往届作品的 [rb_* 接口对照](../proj63/PriChain对照与指标核验.md)也应与普通 mutex、rwsem 及显式线程态接口的实验分别解读。

### 3.3 KernAdapt 的调度协同范围

内核沿锁依赖传播优先级。LockCoop 另核对普通持锁者的时间片和接锁任务的首跑位置。例如，双锁链中 H 取消后，X 对 A 的等待仍然存在。此时按锁对象和任务代际核验这条依赖，再检查实际加片、首跑与获锁的顺序。见[同锁事件](../proj63/kernadapt-cooperation/qualification.md)。

<a id="sec04"></a>

## 4. 方案设计与分析

![KernAdapt-PI 总体架构，左为 Linux 等待链，右为受资格和预算约束的 LockCoop，上为宿主批次控制器](../img/architecture/proj63.svg)

**图 1　锁优先级继承与协同调度的分工。** Linux 管理真实等待关系、锁所有权和优先级。LockCoop 只在普通任务仍有调度资格时介入。宿主上的控制器根据上一批客体观测选择下一批配置。具体的同锁校验、递归撤销、读者协同和执行恢复见[第 11.5 节](#cooperation)及[架构说明](../proj63/kernadapt-cooperation/architecture.md)。

### 4.1 三类锁如何传递优先级

内核必须先确定谁阻塞了当前请求。对于 mutex，持有者只有一名。对于读写锁，如果写者同时被多名读者阻塞，我们既要找出可以接收捐赠的读者，也要判断写者何时能够独占访问。

~~~mermaid
flowchart TB
  Q["高优先级线程请求锁"] --> M["mutex"]
  Q --> S["rwsem"]
  Q --> T["显式线程态 rwlock"]
  M --> O["确定互斥锁持有者"]
  S --> W["确定独占写者或登记读者"]
  T --> W
  O --> P["根据实际等待关系传递优先级"]
  W --> P
  P --> C["持有者若也在等锁，继续沿链传递"]
  C --> E["发生解锁、交接或取消"]
  E --> R["移除失效依赖，按剩余捐赠恢复优先级"]
~~~

| 核心模块 | 争用时的处理 | 解除等待时的处理 |
|---|---|---|
| mutex | 按优先级组织等待者。若持锁者仍被另一把锁阻塞，捐赠继续沿实际依赖链传播 | 交给下一名符合条件的等待者。取消时重算持锁者从其他等待者获得的优先级 |
| rwsem | 写者通过写门接收捐赠。对启用读者继承的实例，用两把独立的内部锁（guard）关联已登记的读者 | 读者退出时分别处理登记状态、物理读计数与唤醒。最后一名读者离开后才允许写者独占 |
| 显式线程态 rwlock | 调用方使用独立类型。读写后端提供阻塞等待与优先级继承，支持调整混合竞争时的准入顺序 | 确认所有读者都已退出，再授予写权。原生自旋接口的抢占及中断语义保持不变 |

以一名写者等待两名读者为例。默认配置 F 先等待一名读者持有的 guard，再处理另一名读者。若两个登记槽都已占用，第三名读者仍可合法取得读权。写者此时不能只检查登记表，还要等实际读计数归零。将“谁可以接收捐赠”与“谁仍持有读权”分开，是共享读者场景的关键。

### 4.2 关键对象与约束

| 对象 | 观测内容 | 判定条件 |
|---|---|---|
| 公开 mutex、rwsem 或线程态 rwlock | 调用方请求的锁对象 | 同一对象使用配对接口，分别记录公开地址和内部 guard 地址 |
| 持有任务与等待任务 | 实际持有者和已入队的等待者 | 结合 TID、任务生命周期、锁地址和等待记录判断。调用入口只能证明发起过请求 |
| 写者准入与实际读计数 | 写者何时具备独占条件 | 取得写门后仍须等待全部读者退出 |
| 读者槽 | 当前能够接受捐赠的读者 | 每个槽关联真实持有任务与 guard。未登记读者仍持有读权 |
| 时间片与 CPU 放置记录 | 调度动作的执行结果 | 分别核对决策、写入与任务实际运行的时刻及身份 |

### 4.3 什么时候停止传递

线程获锁、因信号退出队列或完成交接后，内核重新选择各锁的最高优先级等待者，沿依赖链更新有效优先级。Mixed 11 正向取消时，L2 先保留 L1 的捐赠，内锁交接后才恢复基础值。第 11.2 节给出了逐步快照。

<a id="sec05"></a>

## 5. 开发计划与重要进展

### 5.1 开发计划

开发按依赖关系分三步。先在单把锁上对照 PI 开关，要求持有者得到提升、等待者退出后捐赠可撤销。随后把两把锁串成等待链，加入读者并发和信号取消，逐步核对每次交接后的优先级。最后在相同负载下与 Linux 6.18 配对测试，再逐项开启调度扩展，同时记录前台等待和后台代价。

### 5.2 重要进展

| 阶段 | 主要工作 | 实验与构建依据 |
|---|---|---|
| 普通 mutex | 对照宏开关，验证双锁传递、取消及剩余捐赠 | [历史 20 对实验](../../evidence/proj63/2026-12-06-mutex-chain/)及[冷启动复验](../../evidence/log/mutex/cold-off-on/) |
| 读写锁与跨锁传递 | 实现写者后端、读者登记和线程态读写锁，构造 Mixed 11 双向依赖 | [V5 配置](../../kernel/locking/rwlock/)及[混合锁原始记录](../../evidence/log/mixed/docker-11/) |
| 调度协同 | 适配严格调试内核的加载器，核对有效捐赠期间的时间片变化 | [在线调度实验](../../tests/cooperation/README.md) |
| 性能与边界 | 固定工作量，复算应用实验，核查时钟源与 CPU 亲和性 | [应用实验](../../evidence/log/performance/README.md)及[异常样本](../../evidence/log/negative/README.md) |
| 构建与复现 | 分别提供数据回放、原环境重建与异机复现步骤，核验原件并导出独立目录 | [环境配置与复现](../环境配置与复现.md) |
| 等待时延评估 | 以原生 Linux 6.18 为对照，分档测试同核干扰、双读者、链式传递和混合准入 | [版本选择依据](../../evidence/proj63/2026-12-16-latency/acceptance/freeze.md)及[验收记录](../../evidence/proj63/2026-12-16-latency/README.md) |
| 同锁协同 | 核对真实等待、预算内加片与接锁任务的首次运行位置 | [八组消融](../proj63/kernadapt-cooperation/tables/README.md)与[早期分段决策](../proj63/kernadapt-cooperation/holdout.md) |
| 独立连续控制 | 默认 PI、固定增强和自适应三种策略在同一宿主启动周期内对照，另启动客体确认保留或回退 | [七种负载及成本](../proj63/kernadapt-cooperation/continuous-tables.md) |
| 双槽 R 与预约 Q | R 记录读者登记和 UDF 显式迁移。Q 增加冷提示预约和 4 ms 老化触发条件 | [R 验收](../proj63/stage3/acceptance.md)与 [Q 联合验收](../proj63/stage3/final.md) |

V5、Mixed 11 和信号取消原型各自使用独立构建。相应记录用于验证特定机制，时延评估采用第 10 节列明的构建输入。

第 6 至 10 节保留历史设计及 F/L 构建说明。Q 使用[无探针构建路线](../../kernel/patches/stage3/Q.md)，在原版 Linux 6.18 上依次应用 review.patch 和 first4.patch。请勿叠加历史补丁。

<a id="sec06"></a>

## 6. 普通 mutex 的实现

### 6.1 接入和撤销

[普通 mutex 补丁](../../kernel/patches/proj63/ordinary-mutex-pi.patch)在 `init/Kconfig` 中增加 PI 选项，并调整 `include/linux/mutex_types.h`、`include/linux/mutex.h` 和 `kernel/locking/rtmutex_api.c`。调用方仍使用 `struct mutex`。关闭该选项时沿用原生等待路径，开启时由 rtmutex 后端完成等待者排序、优先级传递和锁交接。

下列流程区分正常交接与等待取消。实际的队列更新和并发保护由内核完成。

~~~text
请求锁
    能取得锁       → 成为真实持有者并返回
    已有持有者     → 建立等待边，更新持有者的有效捐赠
    持有者也在等待 → 向下一把锁传播变化
等待者取消
    撤销该等待边，重新选择剩余等待者
    仅在没有其他有效捐赠时回到基础优先级
持有者解锁
    完成交接，分别检查旧持有者恢复和新持有者取得锁
~~~

### 6.2 两把普通锁的实测

在[双锁实验](../../tests/proj63/mutex-vm/proj63_fixture.c)中，`chain_l2` 持有 B，`chain_l1` 持有 A 并等待 B，`chain_h` 请求 A。控制线程位于 CPU0，三个测量线程位于 CPU1。表中记录内核有效优先级。此实验的 L1 基础值为 79，Mixed 11 跨锁实验的 L1 基础值为 59。

| 检查点 | PI 关，L1 / L2 | PI 开，L1 / L2 |
|---|---:|---:|
| L1 在 B 上阻塞，H 尚未请求 | 79 / 89 | 79 / 79 |
| H 在 A 上阻塞 | 79 / 89 | 19 / 19 |
| 正常交接 B，H 仍等待 A | 79 / 89 | 19 / 89 |
| 另一实验中 H 先取消，L1 仍在等 B | 79 / 89 | 79 / 79 |
| 取消实验继续交接 B | 79 / 89 | 79 / 89 |

[关宏原始记录](../../evidence/proj63/2026-12-06-mutex-chain/01-off.chain.log) · [开宏原始记录](../../evidence/proj63/2026-12-06-mutex-chain/01-on.chain.log) · [逐轮判据](../../tests/proj63/mutex-vm/chain_checks.py)

### 6.3 同线程取消后再次获取

同一线程可以在取消后再次请求同一把锁。为区分两次等待，`chain_retry` 按调用次序核对第一次返回 `-EINTR`、旧等待关系撤销、第二次重新阻塞，以及最终获锁与释放。

四模式功能回归使用历史普通 mutex 镜像和重新编译的加载器。每种模式冷启动一次，每次运行八个场景，合计 [32 个场景](../../evidence/log/cooperation-legacy-matrix/audit.json)。这些记录与 V5 读者实验分别统计。

<a id="sec07"></a>

## 7. 线程态 rwlock 的实现

### 7.1 自旋与可睡眠的边界

非 PREEMPT_RT 内核中的原生 `rwlock_t` 可用于禁止睡眠的路径。KernAdapt 保留原生自旋接口，另为具备任务身份、允许在获取锁时睡眠的调用方提供显式迁移接口。为保持与自旋对照相同的临界区约束，V5 要求持锁期间执行时间有界且不睡眠，禁止递归、嵌套和非持有者释放。接口契约见 V5 补丁中的 `include/linux/proj63_thread_rwlock_reader.h`。

`struct proj63_thread_rwlock` 保留原有读写接口。支持登记读者的 `struct proj63_thread_rwlock_reader` 通过 `proj63_thread_rwlock_reader_init` 初始化，分别使用 `proj63_thread_reader_read_lock` 和 `proj63_thread_reader_write_lock` 获取读权与写权。释放时须使用同一类型、同一对象对应的解锁函数。

### 7.2 V5 的后端与读者继承对照

| 配置 | 后端 | 读者处理 | 用途 |
|---|---|---|---|
| A | 原生 rwlock_t | 不提供任务级读者捐赠 | 自旋语义对照 |
| B | rw_semaphore | 保留进展控制，关闭读者 PI | 相对 A 同时改变后端与进展控制，不能拆开归因 |
| C | 与 B 相同 | 启用两个登记槽 | 检查读者 PI 的增量 |

三组配置均开启 `CONFIG_PROJ63_RWSEM_READER_PI`。其中，`CONFIG_PROJ63_RWLOCK_READER_PI` 在 [A 组](../../kernel/locking/rwlock/A.config)中未生成配置行，在 [B 组](../../kernel/locking/rwlock/B.config)中关闭，在 [C 组](../../kernel/locking/rwlock/C.config)中开启。A 组只用原生读写锁作为自旋对照，内核仍含其他项目补丁。

V5 三组共用源码与测试程序。每组启动两次，每次运行双读者和三读者用例。原有线程态类型的写者竞争及普通 rwsem 回归另对 A、B、C 各启动一次。[重建步骤](../../kernel/locking/rwlock/README.md)与[完整性校验程序](../../tests/rwlock/replay.py)核对内核、配置、测试程序和串口记录。

### 7.3 读者之间的捐赠转移

[V5 首轮 C 组串口](../../evidence/log/rwlock/round-1-C/guest.serial)记录了两名读者和一名写者。线程 90、91 分别占用槽 0、1，写者为线程 92。两个槽的 guard 地址末尾分别为 `c820`、`c888`。下表用线程号标识读者，地址后缀仅用于定位该轮日志。

| 写者正在等待 | 读者 90 | 读者 91 | 写者是否进入 |
|---|---:|---:|---|
| 槽 0 的 guard | 19 | 120 | 否 |
| 槽 1 的 guard | 120，已释放 | 19 | 否 |
| 两名读者均已退出 | 120 | 120 | 成功进入，随后能再次取锁 |

[首轮 B 组串口](../../evidence/log/rwlock/round-1-B/guest.serial)中，对应读者的有效优先级保持为 120。C 组的三读者用例由线程 93、94、95 持读权，线程 96 请求写权。两名登记读者退出后，第三阶段仍记录 `left=1`、`backend_count=1`、`entered=0`。写者一直等到最后一名匿名读者退出。全部读者释放后，记录为 `restored=3`、`reacquire=1`。

软中断对照使用原生 `rwlock_t`，硬中断对照使用 `raw_spinlock_t`。[硬中断实验的失败记录](../../evidence/log/rwlock/historical-negative/)单独归档。这些实验不能证明原生读写锁在任意中断上下文中支持 PI。

<a id="sec08"></a>

## 8. rwsem 的实现

### 8.1 写持有者与读者槽

[写者 PI 补丁](../../kernel/patches/proj63/ordinary-rwsem-pi.patch)为独占写者建立可追踪的持有关系。共享模式下，同一信号量可能同时由多个读者持有。[读者扩展](../../kernel/patches/proj63/rwsem-reader-pi.patch)在实例初始化时绑定专用读者登记表（reader bank）。启用登记的实例仍通过 `down_read`、`up_read` 操作，调用方无须上报 TID。

V5 中，`proj63_reader_acquired` 在取得读权后查找当前任务已有的槽，或尝试占用空槽。每个槽保存任务指针 `task`、深度 `depth` 和一把 `rt_mutex_base` 类型的保护锁（guard）。读者即使未取得槽，其读权仍计入后端读计数。

### 8.2 写者排空与读者退出

1. 写者取得写门并关闭快速读准入。此时仍可能有读者持有读权。
2. 默认路径通过 `proj63_drain_readers` 依次访问各槽的 guard。写者在某把 guard 上阻塞时，内核沿该等待关系向对应读者捐赠优先级。
3. 读者最后一次配对退出时，`proj63_reader_releasing` 清除登记并释放 guard。V5 对可能提前撤销捐赠的慢速释放路径实施抢占保护，缩短 guard 解锁与实际读计数递减之间的调度间隙。
4. 写者完成 guard 检查后，继续核对后端计数。因槽满或登记竞争未分配到槽的读者也必须全部退出，写者才能独占资源。

### 8.3 信号取消与正常获锁对照

在[取消诊断实验](../../evidence/log/cooperation/cancel/diagnostic/FINDINGS.md)中，持锁读者休眠时写者可以取消，读者持续运行时曾出现五秒超时。[v2 等待原型](../../tests/cooperation/cancel/opt-in-killable-guard.patch)只对显式启用的私有读者组和处于 `TASK_KILLABLE` 状态的写者生效。该原型保留 guard 和 PI 等待队列，允许竞争失败的写者离开 CPU。写者被唤醒后先尝试获取锁，再检查致命信号。

[原型在线实验](../../evidence/log/cooperation-cancel-v2/README.md)覆盖两种读者运行状态。四次信号取消均返回 `-EINTR`（−4），写者未进入临界区，读者尚未解锁时等待关系已撤销。两次无信号对照中，写者均获锁并在释放后成功重取。该原型依赖 Linux 6.18 私有接口并改变槽布局，未纳入 V5 默认实现。信号与解锁竞争、同组槽反复复用的覆盖范围仍有限。

<a id="sec09"></a>

## 9. 测试程序与使用方法

### 9.1 一次争用如何产生

[内核夹具](../../tests/proj63/latency16/bench.c)在客体内启动各个角色。CPU0 负责协调，CPU1、2 分别运行低优先级持有者 L0、L1（FIFO10）和相应干扰者 M0、M1（FIFO40）。CPU3 运行高优先级请求者 H（FIFO80），CPU4 运行早到请求者 X（FIFO20）。按场景选择角色，只有启用服务的 L 版本另建 CPU2 FIFO50 线程。L0、L1 是任务名，L 是配置标记。

1. 持有者已取得目标锁且记录持锁时刻。链式场景中 X 先持桥接锁 B，再尝试主锁 A，多等待者场景中 X 先请求同一互斥锁。
2. H 在 [high()](../../tests/proj63/latency16/bench.c#L216-L244) 记录自身 PID、CPU 和实际目标。它用一次带释放语义的写入公布请求时间，同时允许已到场的持有者和干扰者开始工作。各实现使用相同的入口。
3. 夹具在取得锁后立刻再读单调时钟。其后检查排他、释放、角色进展和最后优先级。每个实际执行者都完成相应工作。所有角色结束后进入下一轮。

~~~c
smp_store_release(&r->attempt, ktime_get_ns());
take(k, read, chain);
r->got = ktime_get_ns();
~~~

每条等待为 `got − attempt`，单位 ns。它包含请求、被抢占、真实依赖、交接和重新运行。队列中的锁等待与其他任务消耗的时间不会再从这个区间扣除。[角色阶段分析](../../tests/proj63/latency16/phases.py)只用于解释变化。正式窗口内不逐条打印，客体完成后通过 QMP 提取原始数组，每条 57 个 64 位字段。

### 9.2 如何从一组请求得到 P99

- 每个实现在每个场景与工作档先预热 256 次，再测量 1,024 次争用或 10,000 次无争用。保留全部预热标记。把争用等待升序排列，用第 512、973、1,014 个值作为 P50、P95、P99。
- 预先安排 12 个冷启动区组，四种实现每四组在每个位置各出现一次。每个分位数先在区组内按 `100 × (基准 − 待测) / 基准` 配对，再汇总中位数、改善组数、四分位距和最小降幅。时延列直接取 12 次启动各自分位数的中位数。最大值取全部正式请求的最大值。
- 两次同版预检逆序执行，P50 绝对差除以较小值不能超过 5%。六个 CPU 在测量前后各取 512 对读钟间隔，取 6,144 对的最大值 G。每条正式等待 D 必须满足 `D // 100 > G`。另核对时钟源、位置、工作量和原件。未通过的配对保留原始数值并明确标注。
- 早期实验口径单列。第 12.1 节是补丁开关验证。第 12.2 节旧负载从放行信号前计时，含跨 CPU 通知。旧版只有 128 个正样本时，最近秩 P99 取第 127 项，与这里每次启动采集的 1,024 条样本分开统计。

### 9.3 三种复验方式

| 拥有的输入 | 仓库根目录命令 | 查看内容 |
|---|---|---|
| 仅 Git 仓库，Python 3.10+ | `python3 -B tests/proj63/latency16/review/from_git.py` | 126 份原始串口、322,560 条记录和展示数据的全部 72 个配对指标 |
| 本地工作区，含完整原件 | `bash tests/proj63/latency16/accept.sh` | 复核镜像、原始数组、恢复与进展，重算完整验收数据 |
| 已配置 Linux 6.18 和 KVM 的干净环境 | `JOBS=20 bash tests/proj63/latency16/accept.sh clean-kvm` | 从源码构建，另起预检和原生对照，独占计时资源 |

[完整环境与复现说明](../../evidence/proj63/2026-12-16-latency/reproduce.md)列有机器配置、命令、载入方法、脚本依赖和早期构建入口。核对历史 Mixed 11 时可运行 `make replay-mixed`，再从[原始串口](../../evidence/proj63/2026-12-12-mixed11/01-11.serial.txt)检索 `P63M case=cancel` 的 b2 与 e2。历史 `make verify` 及 `make test-all` 测试使用原有样本和负例。

<a id="sec10"></a>

## 10. 内核宏与构建输入

五项 PI 配置在内核编译时确定锁后端和读者继承能力。测试夹具与 BPF 加载器分别使用独立的构建选项。运行期观测设置不能改变内核锁的实现。

| 开关 | 控制范围 | 编译条件或使用方式 |
|---|---|---|
| `CONFIG_PROJ63_MUTEX_PI` | 普通 mutex 的 PI 后端 | 要求关闭 PREEMPT_RT 和 SCHED_PROXY_EXEC |
| `CONFIG_PROJ63_RWSEM_PI` | 读写信号量的 PI 后端 | 非 PREEMPT_RT |
| `CONFIG_PROJ63_RWSEM_READER_PI` | 选定 rwsem 实例的读者继承 | 依赖 RWSEM_PI，实例初始化时须绑定读者登记表 |
| `CONFIG_PROJ63_RWLOCK_PI` | 显式线程态读写锁的可睡眠后端 | 依赖 RWSEM_PI |
| `CONFIG_PROJ63_RWLOCK_READER_PI` | 显式线程态读写锁的读者继承 | 同时依赖 RWLOCK_PI 和 RWSEM_READER_PI |
| `CONFIG_PROJ63_RWLOCK_READER_VM_TEST` | 客体双读者和三读者测试 | 仅编入测试程序，不决定是否启用继承 |
| `LOCKCOOP_LOCKDEP_PROBES` | 严格调试内核的 BPF 入口 | 仅为加载器构建选项 |

KernAdapt 的构建以原生 Linux 6.18 为起点，先应用[基础补丁清单](../../kernel/patches/p0-1215/patches.sha256)中的五个补丁，再按 [series](../../kernel/patches/latency16/series) 指定的顺序应用 24 个锁层补丁。默认配置 F 和服务配置 L 使用相同的内核锁实现和五项 PI 配置。L 只在实例静止时显式启用辅助服务。实际编译输入见[内核配置](../../evidence/proj63/2026-12-16-latency/checks/selected-core.config)和[构建与回归记录](../../evidence/proj63/2026-12-16-latency/checks/README.md)。

[三组完整配置](../../kernel/configs/README.md) · [镜像及夹具哈希](../../kernel/locking/rwlock/validated-build.json) · [补丁顺序](../../kernel/patches/README.md)

Mixed 11 与 V5 是两套独立的历史构建。Mixed 11 同时启用普通 mutex 和 rwsem 写者 PI，构建输入包括这两类锁的补丁和 Mixed 测试程序。V5 从原生 Linux 6.18 源码开始，只应用一次 [V5 完整补丁](../../kernel/locking/rwlock/linux-6.18-v5.patch)，随后逐文件核对补丁应用后的摘要。若预先叠加单独的 rwsem 或线程态读写锁补丁，将改变这套实验的源码输入。

<a id="sec11"></a>

## 11. 三类锁的关键创新与调度扩展

### 11.1 等待、交接与进展控制

[版本清单](../../tests/proj63/latency16/selection.json)与[补丁应用顺序](../../kernel/patches/latency16/series)固定了原生锁对照批的锁层实现。默认配置 F 依据实际等待关系调整任务优先级。服务配置 L 允许同一实例的两名读者分别通过写者和辅助线程接受捐赠。两种配置均保留写者独占前的读计数检查。

| 竞争情形 | 内核处理 | 验证与限制 |
|---|---|---|
| 远端 mutex 持有者已获捐赠，仍在等待调度 | 对符合条件的队首等待者，在建立 PI 关系后[观察远端持有者](../../kernel/patches/latency16/01-remote-owner.patch)，至多检查 2,048 轮，并检查 32 µs 期限。[链式重排期间](../../kernel/patches/latency16/25-recheck-chain.patch)允许一次额外重试 | 这两个限制只适用于附加观察。端到端耗时还包括中断与调度停顿。锁交接与撤销仍由 rtmutex 完成 |
| 写者或最后一名登记读者解锁时，多个等待条件先后满足 | 写者在符合条件时[复用写门的 wait_lock](../../kernel/patches/latency16/04-reuse-wait-lock.patch)。读者退出时分别检查[读计数归零](../../kernel/patches/latency16/22-count-wakeup.patch)和 [guard 等待关系](../../kernel/patches/latency16/36-defer-guard-wake.patch)，在发布读计数变化后处理待发唤醒 | [信号回归](../../evidence/proj63/2026-12-16-latency/checks/notify-cancel.txt)分别验证待发唤醒期间的取消和正常获锁，两种次序下队列均排空，优先级均恢复 |
| 高优先级请求持续到达，两名低优先级写者排队 | 启用进展控制的动态实例提供[两个预约槽](../../kernel/patches/latency16/30-two-reservations.patch)，写者优先[尝试空槽](../../kernel/patches/latency16/32-vacant-slot.patch)。符合条件的唯一未获授权读者最多让行一次 | 本批的 2 ms 用于判断准入顺序，不保证在该时间内获锁。FAIR 和 TIERS 的进展结论限于指定观测窗 |
| 单个写者同一时刻只能阻塞在一把 guard 上 | F 依次处理登记读者。L 满足派发条件时，由辅助线程等待第二把 guard。写者完成第一把 guard 的等待后，通过汇合锁继续传递优先级 | [服务回归](../../evidence/proj63/2026-12-16-latency/checks/README.md)记录并行阶段两名读者的有效值为 19、49，第二份捐赠来自辅助线程。汇合后两者均为 19，最终均恢复为 89 |

[内核诊断记录](../../evidence/proj63/2026-12-16-latency/checks/selected-diag.txt)中，mutex 和 rwsem 两项取消实验均得到 `120 → 59 → 24 → 59 → 120` 的有效优先级轨迹。持有者先接受两名等待者的捐赠。优先级最高的请求者取消后，另一名等待者仍使持有者保持在 59。该等待关系解除后，持有者恢复至 120。链式用例同时核验桥接任务和末端持有者的优先级，确认捐赠与撤销均沿链传播。

![客体串口实测的原生自旋路径、取消轨迹和链式回归](../../evidence/proj63/2026-12-16-latency/checks/recovery.png)

默认配置 F 的[双窗口进展记录](../../evidence/proj63/2026-12-16-latency/checks/progress-summary.png)列出低优先级和中优先级写者在两个观测窗内的获取次数。测试未启动辅助服务。[回归说明](../../evidence/proj63/2026-12-16-latency/checks/README.md)给出完整串口与记录筛选方法。

### 11.2 早期 Mixed 11 与后期联合调试核

[Mixed 11 测试程序](../../tests/proj63/mixed-vm/fixture.c)的 `run_case` 通过交换内外锁类型验证两个传递方向。正向用例中，L1 持有 mutex，等待 L2 释放 rwsem 写权，H 请求同一把 mutex。逆向用例中，L1 持有 rwsem 写权，等待 L2 释放 mutex，H 请求该 rwsem 的读权。正向取消用例向执行 `mutex_lock_interruptible` 的 H 发送 `SIGUSR1`。

![由 Mixed 11 取消案例的原始快照生成](../img/mechanism/mixed-cancel.svg)

| 记录阶段 | L2 有效值 | L1 有效值 | 持有与等待关系 |
|---|---:|---:|---|
| base | 89 | 59 | L2 已持内锁，L1 已持外锁 |
| middle | 59 | 59 | L1 等待内锁 |
| chain | 19 | 19 | H 等待外锁，两跳都生效 |
| cancelled | 59 | 59 | H 以 -EINTR 退出，L1 仍在等内锁 |
| transfer | 89 | 59 | 内锁已交接给 L1，L2 不再承接这条链 |

[客体快照](../../evidence/log/mixed/docker-11/container-boot/snapshots.csv)和[动作序列](../../evidence/log/mixed/docker-11/container-boot/actions.csv)中，L2、L1、H 的 TID 依次为 42、43、44。第 254 行记录 H 返回 `-EINTR`（−4），第 255 行仍可见 L1 等待内锁，第 259 行内锁所有者变为线程 43。由此可区分 H 的捐赠撤销与 L1 的捐赠撤销。若 H 取消时直接将 L2 恢复为 89，L1 的有效捐赠也会被提前清除。

**后期 Q 联合调试核。** [联合夹具](../../tests/proj63/stage3/joint.c)检查 mutex → rwsem 写和 rwsem 写 → mutex 两条取消链，外锁分别使用 `mutex_lock_killable` 和 `down_write_killable`。末端任务先继承高优任务的 19，取消后保留中间任务的 59，交接后恢复为 89。[同一镜像的长稳记录](../proj63/stage3/final.md#功能与工程复核)为单次启动 1,801.010895 秒、153,063 轮。该轮数属于联合运行总计。上图和表格仍取自早期 Mixed 11。

### 11.3 扩展设计与协同创新

优先级继承解决了谁应当先运行的问题，但不能直接说明持锁者获得了多少时间片、后继线程会在哪个 CPU 上首次运行。我们将这些问题放到独立的调度实验中验证。内核锁的传递、撤销和读写排他不依赖以下模块在线。

| 模块 | 输入与职责 | 与三类锁的关系 |
|---|---|---|
| [LockCoop](../../src/lockcoop/src/sched_ext/include/scx/lock_observe.bpf.h) | 关联公开锁地址、内部对象、持锁者、等待者和调度事件，区分请求、阻塞、捐赠与恢复 | 在严格 lockdep 配置下适配 Linux 6.18 的观测入口，按对象和线程匹配一次捐赠的起止时刻 |
| [LockBoost](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L3937) | 对仍由 sched_ext 调度且满足条件的持锁者，在预算内延长时间片 | 在追加时间片前检查 PI 状态。有效优先级与剩余时间片分开记录，避免把两种变化混为同一事件 |
| [LockNest](../../src/lockcoop/src/sched_ext/scx_lockcoop.bpf.c#L3985) | 记录同一把锁近期的运行位置，在允许的 CPU 集合内为后继线程选择执行位置 | 用独立调度切换记录核对线程首次实际运行的位置。若历史位置不再可用，按照亲和性限制重新选择 |
| [FlowCausal](../../src/flowcausal/src/bpf/scx_flowcausal.bpf.c) | 跟踪进程的实际阻塞、唤醒及退出。在会话预算内优先运行影响当前工具调用返回的任务 | 服务于工作流调度。工作流依赖不能直接推导内核锁的所有权 |
| [资源控制模块](../../src/agent/run_kernadapt_online.py) | 结合应用目标和运行状态选择资源配置，检查权限和作用范围，记录执行结果及恢复条件 | 负责配置与运行管理，内核仍独立决定真实锁请求的等待和交接 |

**调度决策与实际运行分开核对。** 在[独立的 CPU 放置实验](../../evidence/proj63/2026-12-07-nest-placement/README.md)中，同一任务交替请求两把用户态互斥锁。允许使用 CPU1 时，16 次选择与首次实际运行均在 CPU1。禁用 CPU1 后，另外 16 次分别在 CPU2、CPU3 首次运行，各 8 次。实验核对了 LockNest 是否落实 CPU 选择，并未测量内核 mutex 的 PI 加速。

**时间片与优先级分开核对。** 一条捐赠记录只表明有效优先级发生了变化。要判断同一持锁者是否又获得了时间片，还需要核对调度器的实际写入。下一节给出一条可精确到纳秒的观测记录。

### 11.4 有效捐赠期间的时间片核验

本小节引用早期单线程 TCG 的 C 组功能记录。第 11.5 至 11.7 节使用单独构建的六 vCPU KVM 客体，启动、配置和测量数据分开存放。

LockCoop 按公开锁地址、内部 guard 和任务身份关联事件。[协同实验 C 组串口](../../evidence/log/cooperation/current-c-workload.serial)中，第一名读者为线程 181，等待者为线程 183。下列事件对应同一个 `sem` 和同一名持有者。

| 时间戳 ns | 事件 | 判读 |
|---:|---|---|
| 15,488,539,367 | 片额 4,050,938 → 4,550,938 | 实际增加 500,000 ns，此刻 PI 尚未生效 |
| 15,490,187,157 | 持有者 120 → 19 | PI 窗口起点 |
| 15,494,701,037 | 持有者 19 → 120 | 当前捐赠解除 |

该次时间片写入早于 PI 生效。为识别重复提升，[校验程序](../../tests/cooperation/validate-reader-workload.py)按同一对象和同一持有者匹配四个捐赠窗口，若窗口内发生额外加片，则判定检查失败。[定向负例](../../tests/regression/coop_witness.py)覆盖窗口内加片及事件丢失。原始记录中，`donated`、`restored` 各为 4，`lost`、`failed`、`pressure_fault` 均为 0。

协同实验以客体串口中的持有、等待和返回值为依据，按锁地址、读者 guard 和任务身份匹配 BPF 事件。只有确认调度器从启用到主动注销全程在线，并核对事件丢失计数，才能据此判断调度动作是否发生。

一次实验中，QEMU 进程返回 0，客体[串口记录](../../evidence/log/cooperation/original-clean-c.serial)却显示 `Failed to attach skel`。该次运行未成功挂载 BPF 程序，因此未计入在线协同结果。

<a id="cooperation"></a>

### 11.5 捐赠撤销后的普通等待

X 持有 B，在请求 L 所持的 A 时阻塞。H 再请求 B，X 和 L 都实际进入 RT。H 取消后，Linux 撤销由这次高优先级请求带来的提升。此时 X 仍然持有 B，仍需等待 A。L 恢复 EXT 后，核实这条普通依赖就有了意义。

![H 取消后，L 得到额外时间片，X 进入目标 CPU 队列，随后才实际取得 A](../img/architecture/chain.svg)

**图 2　两把真实内核 mutex 的一次交接。** 取六核 KVM 诊断记录 `chain-K4` 第 0 轮，左列为相对微秒数，按事件顺序排版。X、L 的有效优先级依次 120 → 19 → 120。在 188.206 µs，L 的可用时间片增加 1.8 ms。在 987.302 µs，LockNest 按允许集合 {1, 2} 将 X 送到 vCPU 1。后台 M 先运行，X 在 2228.526 µs 首跑，2232.123 µs 才取得 A。[诊断原表与终端输出](../proj63/kernadapt-cooperation/qualification.md)可逐条核查。

**依据从哪里来。** L 通过 `mutex_trylock` 获得 A，原有普通返回探针缺少持锁者候选。PI 适配器在真实切出时核对公开锁、rtmutex、等待节点以及两名任务的身份和代际，之后才更新原作压力表和锚点。交接后只对仍在队首且真实阻塞的普通等待者重新关联。错误身份、过期锚点和越界 CPU 均有独立拒绝测试。参见[同锁设计与热锁修订](../proj63/kernadapt-cooperation/same-lock.md)。

**贡献如何分开。** 无调度器 K0、仅观察 K1、单开 Boost 的 K2、单开 Nest 的 K3、双开 K4、关闭增量依据但保留原候选与两种动作的 K5 分开测量。K1–K5 使用同一个 BPF 对象，保持虚拟时间记账一致。按同一条件核查紧急入队、虚拟时间提前、kick、额外派发与 helper。K0 与 K1 的差异包括普通调度类变化。

**单独加片和双开的区别。** 在[双锁链消融](../proj63/kernadapt-cooperation/chain.md)中，L 还需在 vCPU 1 上完成 2,720 万次递推，后台 M 与它同核。K1 到 K2，L 工作段和 X 完整等待的 P50 分别缩短 19.17% 和 18.95%。改为 K4 后，L 仍然更早结束，但 X 又被放回 M 所在的核。在 12,288 次正式争用中，有 12,113 次 M 在 L 解锁返回后才开始，且在 X 首跑前完成。K4 的 X 等待比 K2 增加 23.29%。把后继送到有近期持锁记录的 CPU 时，需要考虑它面前还有谁在排队。

**适配器的独立作用。** K5 在本次 `trylock` 场景没有原作候选。K4 提供了 15,360 次真实加片和等量的定向下发，计数含预热。K5 → K4 的 L 工作段 P50 缩短 19.25%，但 X 完整等待只缩短 0.02%。把获取方式换成普通 `mutex_lock`，并去掉后台干扰后，K5 仍能凭原作候选选核。[安静交接对照](../proj63/kernadapt-cooperation/quiet.md)中，K1 仅 1 次在锚点首跑并获锁，K3、K5 均为 12,288 次。首次运行位置和获锁位置各由独立事件记录。K3 的等待计时未过全部检验。

**正常获锁的连续竞争。** H 周期性申请并成功获锁，普通客户 L、X、Y 反复交接。对[有后台 M 的 22 ms 周期负载](../proj63/kernadapt-cooperation/stream.md)，K4 相比 K0 的普通吞吐下降 48.25%，M 完成率上升 16.60%，M 的最长无进展间隔仍变长。对无 M 的 64 KiB 热数据负载，普通吞吐提高 1.73%，相邻交接同核率提高 24.86 个百分点，任务迁移中位数从 1 次增至 6,283 次。这些观测限于六个虚拟 CPU。

### 11.6 第二名登记读者的服务条件

![写者实际捐赠给第一名读者，第二名读者仍为 EXT，右侧为同一次实验的时间区间](../img/architecture/readers.svg)

**图 3　一个真实 PI 节点和一次额外服务。** 写者 W 正在等 R0 的 guard。R1 也持有读锁，但仍由 EXT 调度。额外服务要同时核对读者身份、持锁状态、W 的实际等待、同核竞争以及预算。图中 R1 的额外片为 3.5 ms，其有效优先级仍为 120。匿名读者只能通过真实读计数阻止写者提前进入。详细的退出动作、负例、FIFO 干扰及独立对照见[共享读者设计](../proj63/kernadapt-cooperation/readers.md)。

**两侧为普通竞争者。** 每名读者分别与一个普通任务同核，R0 与 R1 执行 2,900 万和 2,726 万次递推。相对仅观测 O，协同 C 使 rwsem 和显式线程态 rwlock 的写者等待 P50 分别缩短 7.72%、7.35%，每项 12 对均缩短。同一批次里，R1 最后完成计算的轮数分别从 12,288 降至 218、从 12,287 降至 244。代价是与 R1 同核的 M1 在每一对中都出现了更长的最大无进展间隔。线程态读写锁的第 9 组还出现写者等待 P99 增长 26.56%。

**两侧改为实时任务。** FIFO40 已在读者所在核上运行，C 不具备通过额外普通时间片干预的条件。两组的 C 实写都为零。原先的辅助服务 L 使用专用 vCPU，在 rwsem 组相对 F 令写者等待 P50 缩短 47.16%，含预热实际派工 15,357 次。线程态 rwlock 组也派工 15,356 次，但第 2 组 L 等待计时未通过读钟门槛。具体的工作量、四臂对照、末读段与后台峰值见[双读者实测](../proj63/kernadapt-cooperation/shared.md)。

### 11.7 按负载选择调度配置

![观察、策略选择、权限校验、三次目标执行、一次独立恢复确认](../img/architecture/control.svg)

**图 4　控制器按批次选择。** 使用原作的画像构造、状态账本、策略卡、RuntimeGuard、执行器、Critic 和依赖图。A、B、C 分别表示默认 PI、固定增强和自适应策略。前置观测结束后先封存三份策略清单再执行目标测量。对照 A 评估 C 的收益、后台进展和资源代价，用全新客体确认保留或恢复。画像、检查和冷启动成本分别记录。参见[候选条件](../proj63/kernadapt-cooperation/policy.md)及[留出方案](../../tests/proj63/kernadapt-cooperation/control-protocol.md)。

**12 月 18 日分段实验。** [七种新负载](../proj63/kernadapt-cooperation/holdout.md)中，14 个区组用于预检，84 个区组参加正式比较。后者有 49 次直接使用默认、25 次保留增强、10 次回退。固定增强和自适应的辅助线程分别启动 36、12 次，其中 14、0 次没有派工。两种策略均在 FIFO 干扰时产生大量实际派工，减少空开次数的价值不能等同于等比例减少 CPU 用量。

**何时回退。** 长读段有 11 次选择读者加片，10 次因第二名读者所在 CPU 上的后台任务完成过慢而回退。每次都重新启动并验证实际配置。第 78 组曾因暂停中断，保留当时的记录。重启后从本组观察重新执行，前段与续段每项各有 9 组和 3 组正式测量。[分段统计](../proj63/kernadapt-cooperation/replay.md#如何复核中断前后的两段记录)只对照各段内的时间和成本，不据此宣称稳定的时延降幅。

**12 月 20 日独立连续批。** 另一个宿主启动周期内完成 14 个预检、84 个正式区组。控制器直接选默认 42 次、保留增强 24 次、回退 18 次。长读段 12 次、双锁链 6 次均在下一次冷启动确认恢复默认。已有延迟计入原组。数据与上文 9＋3 分段记录分别统计，见[连续对照与逐组成本](../proj63/kernadapt-cooperation/continuous-tables.md)。

**第 12–13 节的版本范围。** 下列原生锁六项对照关闭 `CONFIG_SCHED_CLASS_EXT`，使用当批 F/L 镜像。原始图、原表及其术语按测量时版本保留。协同消融、连续控制和写者预约 Q 各有独立的对照。

<a id="sec12"></a>

## 12. 测试结果与分析

### 三类锁与 Linux 6.18 的直接对照

高优先级线程 H 从发起请求到取得锁，一共等了多久？本节用 P99 观察等待时间较长的那部分请求。每次冷启动得到 1,024 条正式样本，按等待时间升序排列后，第 1,014 个值即为该次启动的 P99。每项安排 12 个配对区组，表中用 12 个 P99 的中位数表示等待时延。

| 竞争场景 | 每名持有者的递推次数 | Linux 原生锁 P99（µs） | KernAdapt P99（µs） | 配对降幅 |
|---|---:|---:|---:|---:|
| mutex 经典优先级反转 | 480 万 | 14,677.31 | 4,287.57 | **70.68%** |
| mutex 多等待者竞争 | 480 万 | 8,272.94 | 4,181.07 | **49.54%** |
| mutex 双锁链式传递，持锁者受干扰 | 160 万 | 6,669.21 | 3,306.94 | **50.43%** |
| rwsem 写者等待另一名受干扰的写者 | 480 万 | 14,666.53 | 4,211.04 | **71.49%** |
| rwsem 写者等待两名各自受干扰的读者 | 480 万 | 14,700.49 | 8,315.53 | **43.72%** |
| 线程态 rwlock 读写混合竞争，启用辅助服务 | 160 万 | 3,172.04 | 1,841.32 | **41.87%** |

![Linux 6.18 原生锁和 KernAdapt 的等待 P99 与各区组降幅](../../evidence/proj63/2026-12-16-latency/acceptance/showcase.png)

我们选取六个能反映不同等待关系的场景。前五项采用项目默认配置 F，最后一项采用辅助服务配置 L。六项相对原生锁的对照均通过计时检验，12 个区组均有改善。不同场景的负载、干扰和空闲策略有所区别，结果分别解释，不求平均。[各场景的 P50、P95、P99、最大值及配对降幅](../../evidence/proj63/2026-12-16-latency/acceptance/showcase.md)列有详细统计。

#### mutex 如何缓解优先级反转

[经典反转实验](../../evidence/proj63/2026-12-16-latency/stress/README.md)中，持锁者执行 480 万次递推，与它同核的中优先级线程执行 1,200 万次递推。原生 mutex 下，干扰线程可以先于持锁者运行，高优先级线程只能继续等锁。引入继承后，持锁者可以先完成临界区。高优先级线程等待的 P99 从 14.68 ms 降至 4.29 ms。中优先级线程完成时间的 P99 则增加了 43.86%。

多等待者实验没有中优先级干扰。低优先级请求者 X 比 H 更早申请同一把锁。使用原生 mutex 时，12,288 次均由 X 先取得锁。使用项目 mutex 时，均由 H 先取得锁。H 等待的 P99 降低 49.54%，X 等待的 P99 增加 0.65%。

[链式传递实验](../../evidence/proj63/2026-12-16-latency/extra/README.md)中，X 持有 B 并等待 A，H 等待 B。A 的持有者和 X 分别执行 160 万次递推，另有一名中优先级线程在 A 的持有者所在 CPU 上执行 400 万次递推。H 必须等 X 取得 A、完成工作并释放 B 才能进入临界区。沿两把锁传递优先级后，H 等待的 P99 降低 50.43%。

#### rwsem 为什么要区分写者和共享读者

当写者持锁时，等待者可以直接向这名写者传递优先级。持有者为两名读者时，写者即使已等到第一名读者退出，也可能继续被第二名读者阻塞。

在同一工作量下，写者等待单个受干扰写者的 P99 降低 71.49%，等待两名各自受干扰读者的 P99 降低 43.72%。默认配置的两名读者同时持有读权，但两段实际工作在时间上没有重叠。我们在[独立实验](../../evidence/proj63/2026-12-16-latency/acceptance/service.md)中启用辅助服务，让两个任务分别等待两名读者。该配置下，写者等待的 P99 比默认配置再缩短 48.69%，代价是每个启用实例需要额外的实时线程。

#### 线程态 rwlock 的读写交接

[混合竞争实验](../../evidence/proj63/2026-12-16-latency/backend/README.md)中，一名低优先级写者已经持锁，读者 X 先提出请求，高优先级写者 H 随后到达。持锁者和 X 各执行 160 万次递推，没有额外的中优先级干扰。

原生 `rwlock_t` 的 12,288 次请求均由 X 先获得读权。启用辅助服务的线程态读写锁中，有 12,255 次由 H 先获得写权。H 等待的 P99 降低 41.87%，X 等待的 P99 增加 1.09%，从 H 提出请求到所有任务完成的 P99 增加 13.83%。

[14 次启动记录](../../evidence/proj63/2026-12-16-latency/acceptance/six/six-jobs.csv)均显示辅助服务已启用，实际派发任务数为零。这个结果说明获锁次序发生了变化。它不能单独证明服务派发带来加速，也不能代表默认配置 F 的性能。

### 适用范围与退化场景

- 原生非 RT `rwlock_t` 在持锁期间禁止抢占。项目接口允许线程在请求锁时睡眠，对中断、软中断及其他原子上下文仍保留原生接口。
- 在[双读者同时受干扰的实验](../../evidence/proj63/2026-12-16-latency/readerorder/README.md)中，每名读者执行 320 万次递推，每名干扰者执行 800 万次。原生实现的两个工作区间每次都有交叠，未启用服务的线程态实现中两段工作从未重叠。P99 从 3,032.56 µs 增至 5,687.82 µs，配对增幅为 87.95%。同档 rwsem 在没有干扰时等待两名读者，P99 增加 4.55%。
- 部分长负载实验出现主机供电切换和读钟间隔异常。原记录和补充验证分开统计。[计时检验表](../../evidence/proj63/2026-12-16-latency/acceptance/qualified.md)与[原始数据索引](../../evidence/proj63/2026-12-16-latency/acceptance/sources.md)包含未通过项、短临界区与无竞争实验。

以下三节保留早期的宏开关实验、后端开销与服务依赖实验，用于区分影响等待时间的不同因素。各节独立说明测量条件。

### 12.1 普通 mutex 的 PI 开关对照

[历史 20 对同源冷启动](../../evidence/proj63/2026-12-06-mutex-chain/summary.csv)中，关闭和开启 PI 都调用普通锁接口。两个配置各 20 次启动，40 次启动的 280 个功能场景均有效。下图按相同场景比较 H 的公开请求等待中位数，每行独立刻度。

![普通 mutex 三个场景的宏关和宏开时延](../img/experiment/mutex-wait.svg)

| 场景 | 关闭 PI 中位数 | 开启 PI 中位数 | 关闭 PI 的 P95 | 开启 PI 的 P95 |
|---|---:|---:|---:|---:|
| 优先级反转 | 14.609 ms | 1.403 ms | 19.505 ms | 2.107 ms |
| 多等待者 | 2.062 ms | 1.508 ms | 3.875 ms | 2.318 ms |
| 无竞争对照 | 0.135 ms | 0.148 ms | 0.319 ms | 0.325 ms |

反转场景中，等待时间缩短，符合使低优先级持有者先推进临界区的预期。无竞争用例中等待中位数上升。时间包含夹具路径，不能解释成一条加锁指令的成本。[对应的功能回归](../../evidence/log/mutex/cold-off-on/summary.csv)仅一对、14 个功能场景，不加入以上历史统计。

### 12.2 读写锁的边界与代价

| 历史试验 | 对照结果 | 能支持的结论 |
|---|---|---|
| [rwsem 三臂](../../evidence/proj63/2026-12-07-route-stage3/metrics.csv) | 原生、写者 PI、再开读者 PI 的各臂写等待 P99 中位数依次为 937.820、955.420、934.445 µs | 六区组内读者 PI 相对原生的配对变化为 +1.03%。不能用各臂中位数相除替代配对 |
| [饱和写压](../../evidence/proj63/2026-12-07-route-stage3/README.md) | 写者 PI 和读者 PI 下，最低优先级写者分别有 4/6 个 250 ms 窗口没有获锁。原生为 0/6 | 停压后能获得锁，不代表持续压力下有服务保证。相对仅写者 PI，加入读者 PI 的单读吞吐下降 21.86% |
| [旧版线程态 rwlock](../../evidence/proj63/2026-12-07-route-rwlock/REPORT.md) | 直接自旋、封装自旋、睡眠型后端的 H 等两读者 P99 中位数为 660.405、706.130、881.340 µs | 这批读者没有被捐赠。新 V5 已补充读者功能测试，仍需要同条件计时，不能用旧结果给 V5 定性 |

另一批[旧版独立微负载](../../evidence/proj63/2026-12-06-compat-fair-perf-recheck/paired-performance.csv)有 10 个配对区组，显式线程态 rwlock 写锁的争用 P99 变化中位数为 +37.7%，单线程吞吐变化中位数为 −58.2%。两个指标使用不同负载，不能合并成一个分数，也不代表 V5。

### 12.3 持锁任务依赖普通服务线程时的等待

历史 256 KiB 暖文件试验比较原生 PI 组 E 与应用依赖辅助调度组 U。额外服务依赖由应用协议提供，区别于第 11 节的内核锁链。每组每次启动 128 个正例与 8 个负例，六对交替顺序，合计 1,632 个请求。原始输入、时钟和执行顺序见[预登记计划](../../evidence/log/performance/warm256/raw/plan.json)。

![历史暖文件六对等待时间与代价](../img/experiment/warm256.svg)

| 指标 | U / E 配对中位数 | 解读 |
|---|---:|---|
| H 正例等待 P99 | 0.169203 | 六对均降低，降幅中位数约 83.08% |
| H 正例等待中位数 | 0.996461 | 三对升、三对降，典型请求差异很小 |
| 正例 CPU / 请求 | 0.942873 | 该窗口进程组成本，不能当作 BPF 自身开销 |
| 正例较慢后台线程速率 | 0.983074 | 需要结合逐间隔进度核实 |
| 负例较慢后台线程速率 | 0.755412 | 六对均降低 |
| BG1 原始最大进展间隔字段 | 7.141513 | 区间可能跨过负例窗口边界，不能解读成窗内停顿倍数 |

[逐对结果](../../evidence/log/performance/warm256/paired-comparison.csv)中三次启动动作族计数不相等。该方案在本负载下有尾延迟收益，尚不能主张整体性能优于原生 PI。16 KiB 两批诊断均提前停止，有效配对为零，未计算 P99。历史 MariaDB 双开配置 TPS 下降 14.06%，P99 增加 16.66%。[失败与负面结果](../../evidence/log/negative/README.md)同时保留。

<a id="sec13"></a>

## 13. 从真实终端复核三类锁的等待

下图均为实际运行复算程序的终端截图。客体通过串口记录各个场景的起止位置，所有请求结束后再导出内存中的时间戳。图中 01-N 代表第一区组的原生 Linux，01-F 和 01-L 分别代表同一区组的项目默认配置和服务配置。每次启动的时钟独立，时间戳只能在同一次启动内相减。

每张分项截图先给出首条正式请求（seq=256），再列出这一次启动的完整分布。最后两行给出十二组配对降幅和计时检验结果。

从仓库根目录执行下列命令。只需要 Python 3.10+，无需本地虚拟机或内核源码。六个用例均可按[场景编号](../../evidence/proj63/2026-12-16-latency/acceptance/portable/README.md)展开。

~~~bash
t=tests/proj63/latency16/review
python3 -B "$t/from_git.py" --case 1
python3 -B "$t/from_git.py" --case 12
python3 -B "$t/from_git.py" --case 18
~~~

### 13.1 mutex 经典优先级反转

![mutex 第一区组的请求、单次启动 P99 和 12 个区组的配对降幅](../../evidence/proj63/2026-12-16-latency/acceptance/case-1.png)

01-F 中 H 在 CPU3 请求 `0xffffffff819a1a40`。等待等于 `19,062,273,432 − 19,058,147,920 = 4,125,512 ns`。相同场景 01-N 的首条实测等待为 13,827,143 ns。两个单次请求只用于核对计时边界。01-F 的 1,024 条计时请求中，第 1,014 项为 4,589,150 ns。与 01-N 的 14,235,105 ns 配对，首组 P99 降幅为 67.76%。汇总 12 组得到 **70.68%**。

[同一请求的持有者、校验和与分位数](../../evidence/proj63/2026-12-16-latency/acceptance/six-sample.png) · [多等待者的实测分布](../../evidence/proj63/2026-12-16-latency/acceptance/case-2.png) · [双锁链式传递的实测分布](../../evidence/proj63/2026-12-16-latency/acceptance/case-3.png)

### 13.2 rwsem 写者等待两名读者

![rwsem 双读者双干扰下的单条等待、单次启动分布和跨区组结果](../../evidence/proj63/2026-12-16-latency/acceptance/case-12.png)

01-F 的首条等待为 `138,912,860,800 − 138,904,893,453 = 7,967,347 ns`。同一启动 P99 为 8,479,938 ns。在全部 12 个配对区组中，写者等待的 P99 相对原生降低 **43.72%**。两名读者可以同时持有读权，实际工作区间是否重叠需另行核对。启用服务后的实验单列于[辅助服务对照](../../evidence/proj63/2026-12-16-latency/acceptance/service.md)。

[写等写加干扰的同口径复算](../../evidence/proj63/2026-12-16-latency/acceptance/case-11.png) · [两名读者的工作窗口和末段交接](../../evidence/proj63/2026-12-16-latency/stress/readers-levels.csv)

### 13.3 显式线程态 rwlock 读写混合

![原生 rwlock_t 与 KernAdapt 线程态读写锁的同场复算](../../evidence/proj63/2026-12-16-latency/acceptance/case-18.png)

01-L 的首条等待为 `25,536,427,765 − 25,535,150,407 = 1,277,358 ns`。H 的 PID 为 56，本次启动的 P99 为 1,842,458 ns。12 组中 N→L 降低 **41.87%**。下图在[同一冷启动的原始串口](../../evidence/proj63/2026-12-16-latency/acceptance/portable/serial.jsonl.gz)中检索参数、线程位置、两档采样边界和服务计数。`role=5 pid=56 cpu=3 fifo=80` 与上图 H 一致。`P63JOBS id=18 cpu=2 fifo=50 stopped=1 jobs=0` 表明启用了服务，但这项混合竞争没有派发任务。其他 13 次 L 启动也均为零。

![原始串口的 CPU 放置、PI 配置、场景边界和服务工作次数](../../evidence/proj63/2026-12-16-latency/acceptance/six-serial.png)

[从仓库还原同一份串口](../../evidence/proj63/2026-12-16-latency/acceptance/portable/README.md) · [14 次服务计数](../../evidence/proj63/2026-12-16-latency/acceptance/six/six-jobs.csv) · [读写混合时 H 和 X 的获锁顺序](../../evidence/proj63/2026-12-16-latency/backend/README.md)

### 13.4 复算程序检查了什么

![本地执行 accept.sh six 后，从原始二进制、镜像和串口逐项核对](../../evidence/proj63/2026-12-16-latency/acceptance/six-replay.png)

在保留完整原件的本地工作区，`bash tests/proj63/latency16/accept.sh six` 调用[独立核验程序](../../tests/proj63/latency16/review/six.py)，重新读取启动身份、镜像、工作量、时钟间隔和逐角色时间戳。126 次启动对应 252 个场景与启动组合。[5,454 项结果核对](../../evidence/proj63/2026-12-16-latency/acceptance/verification.txt)差异为 0。这说明复算与留存数据一致。所有对照的原始判定均见[计时检验表](../../evidence/proj63/2026-12-16-latency/acceptance/six/six-timing.csv)。

<a id="sec14"></a>

## 14. 开发中遇到的问题与处理

| 问题 | 定位与处理 | 复核依据 |
|---|---|---|
| 严格调试配置 C 下，BPF 程序挂载返回 `-ENOENT` | 该配置下无法按常规方式附着到 `mutex_lock`。加载器启用专用编译选项，在 `mutex_lock_nested` 上挂载 fentry/fexit，并按 `contention_begin` 的标志识别睡眠等待。运行环境同时挂载 tracefs 并补齐同步库 | [失败串口](../../evidence/log/cooperation/original-clean-c.serial) · [调度器生命周期](../../evidence/log/cooperation/current-c-lifecycle.json) · [负载事件](../../evidence/log/cooperation/current-c-workload.json) |
| 负载已完成，观测记录中没有读者捐赠 | 仅跟踪原有线程态接口会遗漏读者接口内部的 rwsem 事件。观测程序增加后端对象与持有任务的身份匹配 | [零观测样本](../../evidence/log/cooperation/workload-typed-only.serial) · [事件匹配条件](../../tests/cooperation/validate-reader-workload.py) |
| 多线程 TCG 运行期间出现内核 panic | 保留异常现场。该版 C 组成功记录仅覆盖单线程 TCG 上的六个客体 vCPU。后续 KVM 复验使用其他镜像 | [异常串口](../../evidence/log/cooperation/workload-rwsem-mttcg.serial) |
| 写者取消实验出现五秒超时 | 写者已有待决信号，仍在 CPU 上运行，等待关系未解除。现象与持续检查运行中持有者的路径相符，因缺少逐指令采样，尚不能确定具体停留位置。另行构建允许写者睡眠的等待原型进行对照 | [诊断记录](../../evidence/log/cooperation/cancel/diagnostic/FINDINGS.md) · [原型复验范围](../../evidence/log/cooperation-cancel-v2/README.md) |
| 双读者用例只干扰第一侧，第二侧仍获得额外片额 | 原版仅检查本地队列积压，未检查竞争者身份。停止使用该版，增加对登记后台任务代际、亲和性和实际排队状态的校验。另行验证无干扰、单侧与双侧竞争 | [读者检查](../proj63/kernadapt-cooperation/readers.md#拒收及最终竞争证据) |
| 热锁首轮第五次预检出现完整性错误 | 撤回整版。补充定位试验观察到暂写后等待依据失效，无法回推首次错误的唯一原因。改为写前与暂写后核对同一普通队首。失效则取消或恢复原时间片，不退还预算 | [停批记录](../../evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/README.md) · [失效保护](../proj63/kernadapt-cooperation/same-lock.md#热锁预检与修订) · [拒收索引](../proj63/kernadapt-cooperation/failures.md) |
| SQLite 实验将 `BG=2,3` 误判为 `BG=2` | 校验程序改为比较完整的 CPU 集合。按实际放置情况复核八次启动，另发现一组对照的时钟源不一致 | [放置校验](../../tests/proj63/pi-completion/rq-sqlite-audit.py) · [原始批次](../../evidence/log/negative/sqlite-affinity/) |
| 编译器版本不一致，部分日志缺失 | V5 统一使用 GCC 11.4 Ubuntu .4 重编，Mixed 11 固定使用 .3。Phase 3 缺失的三份日志均以摘要与原清单一致的副本恢复 | [混合工具链记录](../../evidence/log/negative/reader-mixed-toolchain/) · [原始摘要清单](../../evidence/proj63/2026-12-07-phase3-four-mode/SHA256SUMS) |

<a id="sec15"></a>

## 15. 分工与协作

| 成员 | 职责 | 可核对的工程成果 |
|---|---|---|
| 周璟逸 | 负责总体架构与系统集成，衔接内核优先级传递和 LockCoop，集成跨锁依赖与撤销恢复用例，负责版本管理、竞赛演示和社区投稿。 | [架构](../img/architecture/proj63.svg) · [容器配方](../../envr/docker/mixed11/) · [跨锁快照](../../evidence/log/mixed/docker-11/container-boot/snapshots.csv) · [答辩 PPT 与演示视频](../演示/README.md) |
| 李睿林 | 参与 KernAdapt 共同开发，负责三类锁内核实现复核，审查共享读者登记、保护锁、优先级传递与撤销恢复，核对同锁身份和调度动作。 | [读者登记](../proj63/kernadapt-cooperation/readers.md) · [联合夹具](../../tests/proj63/stage3/joint.c) · [取消与竞争](../../evidence/proj63/2026-12-20-final/race-summary.json) |
| 程杨旭辉 | 负责 QEMU/KVM 与 Docker 环境复现、调度事件观测、性能评测和数据分析，核对等待时延、写者公平性、策略回退及后台任务开销。 | [复现手册](../proj63/MIXED11_REPRODUCE.md) · [调度事件](../proj63/kernadapt-cooperation/qualification.md) · [时延复算](../../tests/proj63/latency16/review/from_git.py) · [写者进展](../../evidence/proj63/2026-12-20-final/Q.md) |

三名队员已确认各自分工和成果归属，队长周璟逸于 2026 年 12 月 23 日汇总确认。[团队确认页](../AI辅助开发说明.md)列出署名和 AI 使用范围，[模块核签表](../AI辅助开发说明.md#模块核签表)逐项关联 24 项职责与技术证据。提交 `2f27f501` 收录了 Mixed 11 的容器配方、复现手册和[跨锁快照](../../evidence/proj63/2026-12-12-mixed11/snapshots.csv)。[独立 futex 自测试](../社区投稿.md)的公开邮件署名为 Jingyi Zhou。

<a id="sec16"></a>

## 16. 代码来源与贡献说明

[代码与数据来源清单](../ATTRIBUTION-PROJ63.md)记录各模块的版本、署名和许可。内核实现、调度协同和时延实验各有独立的源码与验证记录。

- **既有工作。** LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。[原作基线](https://gitcode.com/qq_51183872/KernAdapt)为 `c69ae749`，参赛工程从 `2f27f501` 派生。FlowCausal 保留原有工作流调度功能。[本届软件引用](../CITATION.cff)同时列出原作和版本沿革，详见[署名说明](../NOTICE.md)。
- **本届增量。** 在 Linux 6.18 的 rtmutex、rwbase 与调度机制上增加普通锁接入、登记读者、跨锁取消、预约与观测。调度侧增加同锁身份核验、动作隔离、批次选择和回退。见[逐阶段来源](../原作与本届增量说明.md)及[第三方组件](../第三方来源与许可证.md)。
- **AI 参与。** 设计、代码实现、实验执行、数据复算和材料编写的参与范围见[团队声明](../AI辅助开发说明.md#ai-辅助开发)。

<a id="sec17"></a>

## 17. 结论与比赛收获

1. **功能。** Linux 6.18 在 mutex、rwsem 和显式线程态 rwlock 上沿等待链传递与撤销优先级。指定实例逐个向最多两名登记读者传递优先级，匿名读者仍阻止提前写入。原生非 RT 自旋路径保持原语义。

2. **验证。** x86-64 QEMU/KVM 上的 [Q 联合验收](../proj63/stage3/final.md#功能与工程复核)覆盖 12 种可达配置 × 4 种调试状态，48/48 通过。两条实测跨锁取消链均记录 19→59→89。Q 的 4 ms 是预约触发期限，专项最长完整等待为 7.524 ms。结论限于所测链路、平台和窗口。

3. **性能。** [原生锁六项](../原生锁时延原表.md)以 Linux 6.18 原生锁为基线，每项 12 对冷启动的等待 P99 均缩短。[独立连续控制](../proj63/kernadapt-cooperation/continuous-tables.md)中，FIFO 干扰下自适应策略的写者等待 P99 相对默认 PI 下降 44.35%，相对固定增强上升 0.43%。长读段的后台 M1 完成 P50 相对默认 PI 增加 142.04%，12 组均在下一次启动回退。两批均未复测 Q。

4. **投稿。** 团队另行提交的 [futex 自测试](../社区投稿.md)已公开归档，署名 Jingyi Zhou。Patchwork 补丁 15111998，系列 1249088。锁层实现尚未向 Linux 主线投递。

### 比赛收获

跨锁取消让我们学会逐条核对仍然有效的等待关系。一次撤销后，持有者可能仍应保留另一名等待者的捐赠。只比较加锁前和解锁后的两个数值，会漏掉中间的错误。我们因此把取消、交接和最后释放分别列为观察点。调度实验也让我们调整了评价方法。前台等待缩短时，同一轮后台任务可能得到更少的运行机会，所以表中同时列出两侧的变化，并保留退化样本。

<a id="sec18"></a>

## 18. 参考资料

1. [2026 年西北赛区功能挑战题目目录](https://os.educg.net/#/sList?TYPE=26OS_XB)，检索 proj63。
2. [KernAdapt-PI 引用信息](../CITATION.cff)及 [KernAdapt 原作](https://gitcode.com/qq_51183872/KernAdapt)。
3. [Linux 6.18 源码包](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.18.tar.xz)与 [rtmutex 设计说明](https://docs.kernel.org/locking/rt-mutex-design.html)。
4. [Linux 锁类型与上下文约束](https://docs.kernel.org/locking/locktypes.html)。
5. [PriChain 参考仓库](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/tree/74f8f597ff8665265832a959b5d7253a46af9684)，参考其[技术文档](https://github.com/oscomp/first-prize-osf2025-linux-rtmutex/blob/74f8f597ff8665265832a959b5d7253a46af9684/proj62-Linux%20%E9%94%81%E4%BC%98%E5%85%88%E7%BA%A7%E4%BC%A0%E9%80%92.md)分锁呈现实测和取证的组织方式。[公开值独立复算与负载差异](../../tests/proj63/latency16/prichain.md)单列。本届时序图和数据图取自本项目实测，系统架构与控制流程依据本项目代码绘制。

<a id="sec19"></a>

## 19. 提交仓库目录与复验入口

| 要查的内容 | 参赛版路径 |
| --- | --- |
| 首页、作品文档、许可与命令 | [README.md](../../README.md)、[作品文档](../proj63/设计开发报告.md)、[docs/LICENSE](../LICENSE)、[Makefile](../../Makefile) |
| 三类锁的实现与补丁 | [kernel/locking/](../../kernel/locking/)、[kernel/patches/](../../kernel/patches/) |
| 策略选择与调度协同 | [src/](../../src/)、[调度模块说明](../scheduler/README.md) |
| 构建环境、演示与复核 | [envr/](../../envr/)、[scripts/](../../scripts/)、[tests/](../../tests/) |
| 实验记录与图示 | [evidence/proj63/](../../evidence/proj63/)、[evidence/log/](../../evidence/log/)、[docs/img/](../img/) |
| 设计、署名与答辩材料 | [docs/](../README.md)、[原作沿革](../NOTICE.md)、[演示资料](../演示/README.md) |

在参赛版根目录运行 `make review`，可离线核对锁功能、逐请求时延、消融表格、控制报告和鲲鹏记录。以下涉及 Git 历史或逐次启动原包的命令，请先按[恢复指南](../精简版复核.md)取得完整研究工程，再切换到该工程根目录。

### 独立复核同锁协同

在完整 Git 检出中执行。`quick` 核验来源、历史时延、资格记录及先导。`all` 另解码完整的串口、请求、对照、异常和恢复记录。持有含完整原始记录的研究版源码压缩包时用 `make verify-coop-data` 解码修订版数据，此模式不检查提交祖先与首轮历史解析器。现场 KVM 从源码重建的要求和入口见[实验手册](../../tests/proj63/kernadapt-cooperation/README.md)。

~~~bash
make verify-coop-quick
make verify-coop
~~~

### 时延专项原始数据与适用范围

仅检出 Git 仓库时，按第 13 节复算六项原生对照。[全部启动分位数](../../evidence/proj63/2026-12-16-latency/acceptance/six/six-boots.csv)和[各区组的四指标配对](../../evidence/proj63/2026-12-16-latency/acceptance/six/six-paired.csv)均可逐项核对。

### 固定工作量下的双读者对照

~~~bash
python3 -B tests/proj63/latency16/review/fixed.py
~~~

[复算数据](../../evidence/proj63/2026-12-16-latency/acceptance/fixed/README.md)包含原生锁、默认配置、辅助服务三组记录。除了统一持锁工作量的对照，还保留了受读钟异常影响的原始测量、独立复验与两项双读者对照。每行先在同一个区组内计算变化，再取 12 组的中位数。星号标明未通过计时检验的对照。

![按固定工作量复核 P99 及未通过计时检验的各项对照](../../evidence/proj63/2026-12-16-latency/acceptance/fixed.png)

| 双读者场景 | 原生锁 P99（µs） | 默认配置 F（µs） | 辅助服务 L（µs） | 辅助服务 L 相对原生 |
|---|---:|---:|---:|---:|
| rwsem，两名读者同时受干扰 | 14,700.49 | 8,315.53 | 4,265.39 | 缩短 71.15% |
| 线程态 rwlock，两名读者同时受干扰 | 4,318.40 | 8,445.33 | 4,554.65 | 延长 5.28% |

每名读者执行 480 万次递推，每名同核干扰者执行 1,200 万次。与默认配置相比，辅助服务使线程态 rwlock 的写者等待 P99 缩短 45.95%，但全部 12 个区组仍慢于原生锁。未启用服务时，F 比原生慢 95.91%。rwsem 的结果取自 [stress](../../evidence/proj63/2026-12-16-latency/stress/README.md)，线程态 rwlock 取自 [accept](../../evidence/proj63/2026-12-16-latency/accept/README.md)。[分布与配对明细](../../evidence/proj63/2026-12-16-latency/acceptance/distribution.md)列出每项的 P50、P95、P99、全局最大值和最差区组。

### 从二进制和原始串口独立复算

在保留本机原件的仓库根目录执行以下两条命令。第一条复算六项展示结果，第二条核对完整验收矩阵、宏关兼容和诊断证据。

~~~bash
bash tests/proj63/latency16/accept.sh six
bash tests/proj63/latency16/accept.sh
~~~

[验收报告](../../evidence/proj63/2026-12-16-latency/README.md) · [逐项对照官方题面](../../evidence/proj63/2026-12-16-latency/acceptance/topic.md) · [分场景资格](../../evidence/proj63/2026-12-16-latency/acceptance/qualified.md) · [所有配对及失败原因](../../evidence/proj63/2026-12-16-latency/acceptance/effects.csv) · [逐次时间戳、日志和淘汰方案](../../evidence/proj63/2026-12-16-latency/acceptance/sources.md)

### 19.1 审查原始实验

以下命令在恢复后的完整研究工程中执行。参赛版可单独运行 `sha256sum --quiet --strict -c evidence/log/SHA256SUMS`。清单中有 14 项通过符号链接指向原始记录，请在 Linux 文件系统中检出仓库。使用 WSL 时可将仓库克隆到主目录（如 `~/KernAdapt-PI`）。Windows 下可直接使用[主片与鲲鹏专项离线复核包](../复核入口与证据范围.md)。

~~~bash
sha256sum --quiet --strict -c log/SHA256SUMS
make replay-mutex replay-rwsem replay-rwlock replay-mixed replay-cooperation
python3 -B tests/performance/replay-warm256.py
bash tests/performance/replay-placement.sh
make test-all
~~~

`make test-all` 含故意破坏记录的负例。检查器须拒绝这些负例，需结合目标退出码及具体报错判断。若发现有效启动被拒绝，应对照内核镜像 SHA、启动 ID 及配置，不得删除失败轮次。

### 19.2 现场实验与独立重建

**候选五补丁复验补记（2026-12-15）。** 测试源基于 Git 提交 `2b35893a962987959c99762af96886c0fe455393` 提供的部分补丁与 Linux 6.18 原版源码，叠加候选差分；不要用基线提交替代候选镜像。已在同一台云端主机以空构建目录生成新镜像，并绑定核对了 2/4/6 vCPU 三份新串口。实际通过 6 个 rwsem、3 个显式线程态读写锁、2 个双槽读者用例；本批未在线开启 LockCoop，未计时。仓内[五补丁入口](../proj63/P0.md)保留了构建工具与来源清单。未附预编译内核，结果仅覆盖原宿主环境。它不能替代评测环境、双主机兼容矩阵或正式比赛构建。

| 版本与证据 | SHA-256 或索引 |
|---|---|
| P0 实测原包的 `SHA256SUMS` | `6966ba6988d88921a106f2bf2264cd02196e39a2f84f2917f02ea81af4b466fb` |
| P0 [当前文件清单](../../kernel/patches/p0-1215/SHA256SUMS)（仅说明页摘要更新） | `43a2a8f7742bdeba18decdb0b6b2bff587f9413b66f9bc68bef2e00f59fde570` |
| 本次启动使用的云端镜像 | `3d26942176f26bd1905b2645a33a847a2e1d33a132b79e0bac975d6a04088f68` |
| 生效配置 | `4ec05c985c44f00b3c52ac8dfcd01ec1273e843da4eddf218e1ea75bb436c1e3` |
| 云端三次启动原始证据目录的清单 | `6a56462803e14285669a1a7e9dd5eb0988b61c968717f16814a69e544e0ec623`；2/4/6 vCPU 串口分别以 `da9abac8`、`418c01bd`、`9eca5f22` 开头 |

[云端三次启动原件](../../evidence/proj63/2026-12-15-p0/guest/evidence/)用 `make replay-p0` 回放。[独立普通 rwsem 对照](../../evidence/proj63/2026-12-15-p0/abba/rwsem-abba-once/evidence/)用 `make replay-rwsem-abba` 检查。两批均未在本地重新开机。`make demo-p0` 仅接受明确指定的构建目录、输出目录与镜像摘要。以下五个旧入口仍各用自己的构建输入。

从[环境配置与复现](../环境配置与复现.md)获得依赖、源码哈希和环境变量。运行 `make demo-mutex`、`make demo-rwsem`、`make demo-rwlock`、`make demo-mixed` 和 `make demo-cooperation`，每轮保存新目录。核对 [V5 内核](../../kernel/locking/rwlock/validated-build.json)与 [Mixed 11 产物](../../evidence/log/mixed/docker-11/artifacts.sha256)时须选对对应清单。

[测试与验收说明](../测试与验收说明.md)列出各批输入和判据。[已知问题与适用范围](../已知问题与适用范围.md)说明平台、负载及计时限制。
